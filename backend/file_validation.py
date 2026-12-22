import codecs
from pathlib import Path
import zipfile


ALLOWED_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".pdf", ".txt", ".docx", ".xlsx", ".pptx",
    ".mp3", ".wav", ".mp4", ".webm",
    ".zip", ".7z", ".tar", ".gz",
}


def is_allowed_extension(filename):
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def matches_file_content(filename, path):
    extension = Path(filename).suffix.lower()

    with path.open("rb") as file:
        header = file.read(65536)

    if extension == ".png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if extension in {".jpg", ".jpeg"}:
        return header.startswith(b"\xff\xd8\xff")
    if extension == ".gif":
        return header.startswith((b"GIF87a", b"GIF89a"))
    if extension == ".webp":
        return header.startswith(b"RIFF") and header[8:12] == b"WEBP"
    if extension == ".pdf":
        return header.startswith(b"%PDF-")
    if extension == ".txt":
        return b"\x00" not in header and _is_utf8(header)
    if extension in {".docx", ".xlsx", ".pptx"}:
        expected_member = {
            ".docx": "word/document.xml",
            ".xlsx": "xl/workbook.xml",
            ".pptx": "ppt/presentation.xml",
        }[extension]
        try:
            with zipfile.ZipFile(path) as archive:
                return expected_member in archive.namelist()
        except (OSError, zipfile.BadZipFile):
            return False
    if extension == ".mp3":
        return header.startswith(b"ID3") or (
            len(header) > 1 and header[0] == 0xFF and header[1] & 0xE0 == 0xE0
        )
    if extension == ".wav":
        return header.startswith(b"RIFF") and header[8:12] == b"WAVE"
    if extension == ".mp4":
        return header[4:8] == b"ftyp"
    if extension == ".webm":
        return header.startswith(b"\x1a\x45\xdf\xa3")
    if extension == ".zip":
        return zipfile.is_zipfile(path)
    if extension == ".7z":
        return header.startswith(b"7z\xbc\xaf\x27\x1c")
    if extension == ".tar":
        return header[257:262] == b"ustar"
    if extension == ".gz":
        return header.startswith(b"\x1f\x8b")
    return False


def _is_utf8(data):
    try:
        codecs.getincrementaldecoder("utf-8")().decode(data, final=False)
    except UnicodeDecodeError:
        return False
    return True
