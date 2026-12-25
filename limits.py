"""Usage limits. Every number can be changed with an environment variable."""

import os
import threading
import time
from collections import deque

from fastapi import HTTPException, Request


def setting(name: str, default: int) -> int:
    return int(os.environ.get(name) or default)


MAX_FILE_MB = setting("MAX_FILE_MB", 10)
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024
MAX_CHUNKS_PER_FILE = setting("MAX_CHUNKS_PER_FILE", 1000)
MAX_CHUNKS_PER_PROJECT = setting("MAX_CHUNKS_PER_PROJECT", 20000)
MAX_PROJECTS_PER_USER = setting("MAX_PROJECTS_PER_USER", 20)
CHATS_PER_MINUTE = setting("CHATS_PER_MINUTE", 20)
CHATS_PER_DAY = setting("CHATS_PER_DAY", 500)
UPLOADS_PER_MINUTE = setting("UPLOADS_PER_MINUTE", 10)
UPLOADS_PER_DAY = setting("UPLOADS_PER_DAY", 100)

MINUTE = 60
DAY = 24 * 60 * MINUTE


class RateLimiter:
    """Counts recent requests in memory.

    Counts restart when the server restarts, and each server process counts on
    its own. Move the counts to a shared store before running several servers.
    """

    def __init__(self):
        self._hits: dict[tuple, deque] = {}
        self._lock = threading.Lock()
        self._next_cleanup = 0.0

    def check(self, action: str, who: str, *rules: tuple[int, int]) -> None:
        """Record one request, or answer 429. Each rule is (limit, seconds)."""
        now = time.monotonic()
        longest = max(seconds for _, seconds in rules)
        with self._lock:
            self._clean_up(now)
            hits = self._hits.setdefault((action, who), deque())
            while hits and hits[0] <= now - longest:
                hits.popleft()
            for limit, seconds in rules:
                recent = [hit for hit in hits if hit > now - seconds]
                if len(recent) >= limit:
                    wait = int(recent[-limit] + seconds - now) + 1
                    raise HTTPException(
                        status_code=429,
                        detail=f"Too many requests. Please try again in {describe(wait)}.",
                        headers={"Retry-After": str(wait)},
                    )
            hits.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def _clean_up(self, now: float) -> None:
        if now < self._next_cleanup:
            return
        self._next_cleanup = now + 10 * MINUTE
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] <= now - DAY]:
            del self._hits[key]


def describe(seconds: int) -> str:
    if seconds < 90:
        return f"{seconds} seconds"
    if seconds < 90 * MINUTE:
        return f"{round(seconds / MINUTE)} minutes"
    return f"{round(seconds / (60 * MINUTE))} hours"


rate_limiter = RateLimiter()


def client_ip(request: Request) -> str:
    # Render sits behind Cloudflare, which sets this header itself.
    # X-Forwarded-For is not used because callers can put anything in it.
    return request.headers.get("cf-connecting-ip") or (
        request.client.host if request.client else "unknown"
    )


def limit_chat(user_id: str) -> None:
    rate_limiter.check("chat", user_id, (CHATS_PER_MINUTE, MINUTE), (CHATS_PER_DAY, DAY))


def limit_upload(user_id: str) -> None:
    rate_limiter.check(
        "upload", user_id, (UPLOADS_PER_MINUTE, MINUTE), (UPLOADS_PER_DAY, DAY)
    )


def limit_login(request: Request, email: str) -> None:
    rate_limiter.check("login-ip", client_ip(request), (50, 15 * MINUTE))
    rate_limiter.check("login-email", email.strip().lower(), (10, 15 * MINUTE))


def limit_email(request: Request, email: str) -> None:
    """For requests that send an email: sign up and password reset."""
    rate_limiter.check("email-ip", client_ip(request), (20, 60 * MINUTE))
    rate_limiter.check("email-address", email.strip().lower(), (5, 60 * MINUTE))
