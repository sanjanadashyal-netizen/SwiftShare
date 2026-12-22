
import re
import secrets
import time

TOKEN_LENGTH = 32
SESSION_LIFETIME = 15 * 60


def generate_code():
    return secrets.token_hex(TOKEN_LENGTH // 2)


def is_valid_code(code):
    return re.fullmatch(r"[a-f0-9]{32}", code) is not None


def get_expiry():
    return time.time() + SESSION_LIFETIME


def is_expired(expires_at):
    return time.time() > expires_at
