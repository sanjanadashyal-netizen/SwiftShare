
import re
import secrets
import time

CODE_LENGTH = 6
SESSION_LIFETIME = 15 * 60


def generate_code():
    return f"{secrets.randbelow(10 ** CODE_LENGTH):0{CODE_LENGTH}d}"


def is_valid_code(code):
    return re.fullmatch(rf"[0-9]{{{CODE_LENGTH}}}", code) is not None


def get_expiry():
    return time.time() + SESSION_LIFETIME


def is_expired(expires_at):
    return time.time() > expires_at
