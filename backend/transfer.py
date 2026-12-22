
import os
import stat
import secrets
from pathlib import Path

STORAGE_DIR = Path(__file__).resolve().parent.parent / "storage" / "uploads"
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
if os.name != "nt":
    STORAGE_DIR.chmod(stat.S_IRWXU)


def create_transfer_path(filename):
    # Never use the supplied filename as a filesystem path.
    safe_name = Path(filename).name
    unique_name = f"{secrets.token_hex(12)}_{safe_name}"
    return STORAGE_DIR / unique_name


def restrict_file_permissions(path):
    if os.name != "nt":
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
