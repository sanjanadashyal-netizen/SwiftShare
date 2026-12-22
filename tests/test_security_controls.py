import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import backend.database as database
import backend.main as main
import backend.transfer as transfer


class SecurityControlsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        root = Path(self.temp_dir.name)
        self.upload_dir = root / "uploads"
        self.upload_dir.mkdir()

        self.db_path_patch = patch.object(database, "DB_PATH", root / "test.db")
        self.storage_patch = patch.object(transfer, "STORAGE_DIR", self.upload_dir)
        self.main_storage_patch = patch.object(main, "STORAGE_DIR", self.upload_dir)
        self.db_path_patch.start()
        self.storage_patch.start()
        self.main_storage_patch.start()
        self.addCleanup(self.db_path_patch.stop)
        self.addCleanup(self.storage_patch.stop)
        self.addCleanup(self.main_storage_patch.stop)

        main.app.middleware_stack = None
        main.initialize_database()
        self.client = TestClient(main.app)

    def create_transfer(self):
        response = self.client.post("/api/transfers/create")
        self.assertEqual(response.status_code, 200)
        return response.json()["code"]

    def test_created_codes_are_six_digits_and_legacy_tokens_are_rejected(self):
        code = self.create_transfer()
        self.assertRegex(code, re.compile(r"^[0-9]{6}$"))

        for invalid_code in ("12345", "1234567", "abc123", "a" * 32):
            with self.subTest(code=invalid_code):
                response = self.client.get(
                    "/api/transfers/lookup",
                    headers={"X-Transfer-Token": invalid_code}
                )
                self.assertEqual(response.status_code, 404)

    def test_generated_codes_preserve_leading_zeroes(self):
        with patch.object(main, "generate_code", return_value="000042"):
            code = self.create_transfer()

        self.assertEqual(code, "000042")
        response = self.client.get(
            "/api/transfers/lookup",
            headers={"X-Transfer-Token": code}
        )
        self.assertEqual(response.status_code, 200)

    def test_allowlisted_upload_uses_token_header_and_downloads_as_attachment(self):
        token = self.create_transfer()
        response = self.client.post(
            "/api/transfers/upload",
            headers={"X-Transfer-Token": token},
            files={"file": ("sample.png", b"\x89PNG\r\n\x1a\n", "image/png")}
        )
        self.assertEqual(response.status_code, 200)

        download = self.client.get(
            "/api/transfers/download",
            headers={"X-Transfer-Token": token}
        )
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.content, b"\x89PNG\r\n\x1a\n")
        self.assertEqual(
            download.headers["x-content-type-options"],
            "nosniff"
        )
        self.assertNotIn(token, download.request.url.path)

    def test_rejects_disallowed_and_mismatched_file_types(self):
        token = self.create_transfer()
        disallowed = self.client.post(
            "/api/transfers/upload",
            headers={"X-Transfer-Token": token},
            files={"file": ("malware.exe", b"MZ", "application/octet-stream")}
        )
        self.assertEqual(disallowed.status_code, 415)

        mismatched = self.client.post(
            "/api/transfers/upload",
            headers={"X-Transfer-Token": token},
            files={"file": ("document.pdf", b"MZ", "application/pdf")}
        )
        self.assertEqual(mismatched.status_code, 415)
        self.assertEqual(list(self.upload_dir.iterdir()), [])

    def test_rejects_invalid_upload_token_before_parsing_body(self):
        response = self.client.post(
            "/api/transfers/upload",
            headers={"X-Transfer-Token": "not-a-code"},
            content=b"not a multipart body"
        )
        self.assertEqual(response.status_code, 404)

    def test_enforces_upload_size_and_removes_rejected_file(self):
        token = self.create_transfer()
        with patch.object(main, "MAX_FILE_SIZE", 7):
            response = self.client.post(
                "/api/transfers/upload",
                headers={"X-Transfer-Token": token},
                files={"file": ("sample.png", b"\x89PNG\r\n\x1a\n", "image/png")}
            )

        self.assertEqual(response.status_code, 413)
        self.assertEqual(list(self.upload_dir.iterdir()), [])

    def test_rate_limits_transfer_creation(self):
        responses = [
            self.client.post("/api/transfers/create")
            for _ in range(main.RATE_LIMITS["/api/transfers/create"] + 1)
        ]
        self.assertTrue(all(response.status_code == 200 for response in responses[:-1]))
        self.assertEqual(responses[-1].status_code, 429)

    def test_expired_transfer_cleanup_deletes_file_and_record(self):
        token = self.create_transfer()
        stored_file = self.upload_dir / "expired.png"
        stored_file.write_bytes(b"\x89PNG\r\n\x1a\n")

        with database.get_connection() as conn:
            conn.execute(
                """
                UPDATE transfers
                SET status = 'ready', expires_at = ?, file_path = ?
                WHERE code = ?
                """,
                (time.time() - 1, str(stored_file), token)
            )
            conn.commit()

        main.cleanup_expired_transfers()

        self.assertFalse(stored_file.exists())
        with database.get_connection() as conn:
            row = conn.execute(
                "SELECT code FROM transfers WHERE code = ?",
                (token,)
            ).fetchone()
        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main()
