import asyncio
import hashlib
import logging
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.database import get_connection, initialize_database
from backend.file_validation import is_allowed_extension, matches_file_content
from backend.security import generate_code, get_expiry, is_expired, is_valid_code
from backend.transfer import (
    STORAGE_DIR,
    create_transfer_path,
    restrict_file_permissions,
)


MAX_FILE_SIZE = 2 * 1024 * 1024 * 1024
MAX_MULTIPART_OVERHEAD = 1024 * 1024
EXPIRED_CLEANUP_INTERVAL = 5 * 60
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
RATE_LIMITS = {
    "/api/transfers/create": 10,
    "/api/transfers/lookup": 10,
    "/api/transfers/upload": 10,
    "/api/transfers/download": 10,
}
LOGGER = logging.getLogger(__name__)


def cleanup_expired_transfers():
    now = time.time()
    storage_root = STORAGE_DIR.resolve()

    with get_connection() as conn:
        expired = conn.execute(
            "SELECT code, file_path FROM transfers WHERE expires_at < ?",
            (now,)
        ).fetchall()

        for transfer in expired:
            file_path = transfer["file_path"]
            if file_path:
                try:
                    stored_path = Path(file_path).resolve()
                    stored_path.relative_to(storage_root)
                except (OSError, RuntimeError, ValueError):
                    LOGGER.warning("Skipped expired transfer with an unsafe storage path.")
                    continue

                try:
                    stored_path.unlink(missing_ok=True)
                except OSError:
                    LOGGER.exception("Could not remove an expired transfer file.")
                    continue

            conn.execute(
                "DELETE FROM transfers WHERE code = ?",
                (transfer["code"],)
            )

        conn.execute(
            "DELETE FROM api_rate_limits WHERE window_start < ?",
            (int(now // 60) - 1,)
        )
        conn.commit()


async def _expired_transfer_cleanup_loop():
    while True:
        await asyncio.sleep(EXPIRED_CLEANUP_INTERVAL)
        try:
            await asyncio.to_thread(cleanup_expired_transfers)
        except Exception:
            LOGGER.exception("Expired transfer cleanup failed.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    await asyncio.to_thread(cleanup_expired_transfers)
    cleanup_task = asyncio.create_task(_expired_transfer_cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task


app = FastAPI(
    title="SwiftShare API",
    description="Cross-device file sharing",
    version="1.0.0",
    lifespan=lifespan,
    max_body_size=MAX_FILE_SIZE + MAX_MULTIPART_OVERHEAD,
)


def _is_rate_limited(request: Request, route: str, limit: int):
    client_host = request.client.host if request.client else "unknown"
    client_key = hashlib.sha256(client_host.encode("utf-8")).hexdigest()
    window_start = int(time.time() // 60)

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO api_rate_limits
            (client_key, route, window_start, request_count)
            VALUES (?, ?, ?, 1)
            ON CONFLICT(client_key, route, window_start)
            DO UPDATE SET request_count = request_count + 1
            """,
            (client_key, route, window_start)
        )
        row = conn.execute(
            """
            SELECT request_count FROM api_rate_limits
            WHERE client_key = ? AND route = ? AND window_start = ?
            """,
            (client_key, route, window_start)
        ).fetchone()
        conn.execute(
            "DELETE FROM api_rate_limits WHERE window_start < ?",
            (window_start - 1,)
        )
        conn.commit()

    return row["request_count"] > limit


@app.middleware("http")
async def rate_limit_api_requests(request: Request, call_next):
    limit = RATE_LIMITS.get(request.url.path)
    if limit is not None and _is_rate_limited(request, request.url.path, limit):
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests. Please try again later."},
            headers={"Retry-After": "60"}
        )

    if request.url.path == "/api/transfers/upload":
        token = request.headers.get("X-Transfer-Token", "")
        try:
            transfer = get_valid_transfer(token)
        except HTTPException as error:
            return JSONResponse(
                status_code=error.status_code,
                content={"detail": error.detail}
            )

        if transfer["status"] != "waiting":
            return JSONResponse(
                status_code=409,
                content={"detail": "This transfer is no longer available for upload"}
            )

    return await call_next(request)


def get_valid_transfer(code: str):
    if not is_valid_code(code):
        raise HTTPException(status_code=404, detail="Transfer not found")

    with get_connection() as conn:
        transfer = conn.execute(
            "SELECT * FROM transfers WHERE code = ?",
            (code,)
        ).fetchone()

    if not transfer or is_expired(transfer["expires_at"]):
        raise HTTPException(status_code=404, detail="Transfer not found")

    return transfer


@app.get("/api/health")
def health():
    return {
        "success": True,
        "message": "SwiftShare backend is running"
    }


@app.post("/api/transfers/create")
def create_transfer():
    with get_connection() as conn:
        for _ in range(20):
            code = generate_code()

            try:
                conn.execute(
                    """
                    INSERT INTO transfers
                    (code, status, created_at, expires_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (code, "waiting", time.time(), get_expiry())
                )
                conn.commit()

                return {
                    "success": True,
                    "code": code,
                    "expires_in": 900,
                    "message": "Share token created successfully"
                }

            except sqlite3.IntegrityError:
                continue

    raise HTTPException(
        status_code=500,
        detail="Could not generate a unique sharing token"
    )


@app.get("/api/transfers/lookup")
def get_transfer(
    x_transfer_token: str = Header(..., alias="X-Transfer-Token")
):
    transfer = get_valid_transfer(x_transfer_token)

    return {
        "success": True,
        "code": transfer["code"],
        "status": transfer["status"],
        "filename": transfer["filename"],
        "file_size": transfer["file_size"]
    }


@app.post("/api/transfers/upload")
async def upload_file(
    file: UploadFile = File(...),
    x_transfer_token: str = Header(..., alias="X-Transfer-Token")
):
    transfer = get_valid_transfer(x_transfer_token)

    if transfer["status"] != "waiting":
        raise HTTPException(
            status_code=409,
            detail="This transfer is no longer available for upload"
        )

    if not file.filename:
        raise HTTPException(status_code=400, detail="Filename is required")

    safe_filename = Path(file.filename.replace("\\", "/")).name

    if safe_filename in ("", ".", ".."):
        raise HTTPException(status_code=400, detail="Invalid filename")

    if not is_allowed_extension(safe_filename):
        raise HTTPException(
            status_code=415,
            detail="This file type is not allowed."
        )

    destination = create_transfer_path(safe_filename)
    total_size = 0

    try:
        with destination.open("wb") as output:
            restrict_file_permissions(destination)
            while True:
                chunk = await file.read(1024 * 1024)

                if not chunk:
                    break

                total_size += len(chunk)

                if total_size > MAX_FILE_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail="File exceeds the 2 GB upload limit."
                    )

                output.write(chunk)

        if total_size == 0:
            raise HTTPException(
                status_code=400,
                detail="Empty files are not allowed"
            )

        if not matches_file_content(safe_filename, destination):
            raise HTTPException(
                status_code=415,
                detail="File content does not match its allowed file type."
            )

        with get_connection() as conn:
            result = conn.execute(
                """
                UPDATE transfers
                SET status = ?, filename = ?, file_size = ?, file_path = ?
                WHERE code = ? AND status = 'waiting'
                """,
                (
                    "ready",
                    safe_filename,
                    total_size,
                    str(destination.resolve()),
                    x_transfer_token
                )
            )

            if result.rowcount != 1:
                raise HTTPException(
                    status_code=409,
                    detail="Transfer was already updated"
                )

            conn.commit()

        return {
            "success": True,
            "code": x_transfer_token,
            "filename": safe_filename,
            "file_size": total_size,
            "message": "File uploaded successfully"
        }

    except Exception:
        destination.unlink(missing_ok=True)
        raise

    finally:
        await file.close()


@app.get("/api/transfers/download")
def download_file(
    x_transfer_token: str = Header(..., alias="X-Transfer-Token")
):
    transfer = get_valid_transfer(x_transfer_token)

    if transfer["status"] != "ready":
        raise HTTPException(
            status_code=409,
            detail="No file is available for download"
        )

    file_path = Path(transfer["file_path"])

    if not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Stored file not found"
        )

    return FileResponse(
        path=file_path,
        filename=transfer["filename"],
        media_type="application/octet-stream",
        headers={"X-Content-Type-Options": "nosniff"}
    )


app.mount(
    "/",
    StaticFiles(directory=str(FRONTEND_DIR), html=True),
    name="frontend"
)
