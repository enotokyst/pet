"""Password hashing compatible with the formats used by recent Werkzeug versions.

New passwords are stored as scrypt hashes. Existing v4 Werkzeug scrypt/PBKDF2 hashes
remain verifiable, so migrating the database does not invalidate user passwords.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets


def generate_password_hash(password: str) -> str:
    salt = secrets.token_hex(8)
    n, r, p = 32768, 8, 1
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=n,
        r=r,
        p=p,
        maxmem=128 * 1024 * 1024,
    ).hex()
    return f"scrypt:{n}:{r}:{p}${salt}${digest}"


def check_password_hash(stored: str, password: str) -> bool:
    try:
        method, salt, expected = stored.split("$", 2)
        if method.startswith("scrypt:"):
            _, n, r, p = method.split(":", 3)
            actual = hashlib.scrypt(
                password.encode("utf-8"),
                salt=salt.encode("utf-8"),
                n=int(n),
                r=int(r),
                p=int(p),
                maxmem=128 * 1024 * 1024,
            ).hex()
        elif method.startswith("pbkdf2:"):
            parts = method.split(":")
            hash_name = parts[1] if len(parts) > 1 else "sha256"
            iterations = int(parts[2]) if len(parts) > 2 else 600000
            actual = hashlib.pbkdf2_hmac(
                hash_name,
                password.encode("utf-8"),
                salt.encode("utf-8"),
                iterations,
            ).hex()
        else:
            return False
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False
