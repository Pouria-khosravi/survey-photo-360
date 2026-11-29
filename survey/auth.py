"""Passwords and sessions.

* Passwords: PBKDF2-HMAC-SHA256, 600 000 iterations, 16-byte random salt per user, compared in
  constant time. Standard library only, so there is nothing native to build on Windows.
* Sessions: the cookie holds a random 256-bit token; the database stores only its SHA-256.
  Someone who reads the database cannot reuse a session, and logging out, resetting a password
  or deleting a user is a DELETE on the sessions table, effective on the next request.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

ITERATIONS = 600_000
SESSION_DAYS = 14


def hash_password(password: str, *, iterations: int = ITERATIONS) -> str:
    if len(password) < 8:
        raise ValueError("Passwords need at least 8 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    calc = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(calc.hex(), digest)


def new_session_token() -> tuple[str, str]:
    """(token for the cookie, hash for the database)."""
    token = secrets.token_urlsafe(32)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def session_expiry(now: float | None = None) -> int:
    return int((now or time.time()) + SESSION_DAYS * 86400)


class LoginThrottle:
    """Slows down password guessing: after 5 failures for a name, each try waits longer."""

    def __init__(self):
        self.failures: dict[str, tuple[int, float]] = {}

    def wait_seconds(self, key: str) -> float:
        count, last = self.failures.get(key, (0, 0.0))
        if count < 5:
            return 0.0
        delay = min(300.0, 2 ** (count - 5))
        return max(0.0, last + delay - time.time())

    def failed(self, key: str):
        count, _ = self.failures.get(key, (0, 0.0))
        self.failures[key] = (count + 1, time.time())

    def succeeded(self, key: str):
        self.failures.pop(key, None)
