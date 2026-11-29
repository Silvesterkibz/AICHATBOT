"""
rate_limit.py - simple counters that stop visitors sending too many requests.

Example: allow("ticket-ip:abc", limit=3, window_minutes=60)
  -> True the first 3 times within an hour, then False until the hour is over.

We never store raw IP addresses or emails here, only a hash of them (privacy).
"""

import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import Request

from app import config
from app.database import get_connection


def hashed(value: str) -> str:
    """A short one-way hash, so the counter key does not contain personal data."""
    return hashlib.sha256(value.lower().encode()).hexdigest()[:32]


def client_ip(request: Request) -> str:
    """The visitor's IP address."""
    if config.TRUST_CLOUDFLARE and request.headers.get("cf-connecting-ip"):
        return request.headers["cf-connecting-ip"]
    return request.client.host if request.client else "unknown"


def allow(key: str, limit: int, window_minutes: int) -> bool:
    """Count one use of `key`. Return False if the limit was already reached."""
    current_time = datetime.now(timezone.utc)
    now_text = current_time.isoformat(timespec="seconds")
    with get_connection() as connection:
        # Forget counters whose time window has finished.
        connection.execute("DELETE FROM rate_limits WHERE expires_at <= ?", (now_text,))

        row = connection.execute("SELECT count FROM rate_limits WHERE key = ?", (key,)).fetchone()
        if row is None:
            expires = (current_time + timedelta(minutes=window_minutes)).isoformat(timespec="seconds")
            connection.execute(
                "INSERT INTO rate_limits (key, count, expires_at) VALUES (?, 1, ?)", (key, expires)
            )
            return True
        if row["count"] >= limit:
            return False
        connection.execute("UPDATE rate_limits SET count = count + 1 WHERE key = ?", (key,))
        return True
