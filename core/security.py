"""
Lightweight security hardening — no extra dependencies (stdlib only).

Includes:
  - In-memory per-IP rate limiter for sensitive endpoints (auth, payments, api).
  - Security response headers (anti-clickjacking, MIME sniffing, referrer leak).
  - client_ip() that respects Render's X-Forwarded-For proxy header.

HONEST LIMITATION: rate limits are stored in-process memory and are per-worker.
On Render Starter (single uvicorn worker) this is fully effective. If you later
scale to multiple workers, move this to Redis so limits are shared. The logic
below is structured so that swap is trivial (replace RateLimiter internals).
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import Callable

# --------------------------------------------------------------------------- #
#  Rate limiter
# --------------------------------------------------------------------------- #
class RateLimiter:
    """Sliding-window counter. Thread-safe. Key = (ip + endpoint family)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, list[float]] = defaultdict(list)

    def allow(self, key: str, max_count: int, window_sec: int) -> bool:
        now = time.time()
        with self._lock:
            hits = self._hits[key]
            # drop timestamps outside the window
            cutoff = now - window_sec
            hits[:] = [t for t in hits if t > cutoff]
            if len(hits) >= max_count:
                return False
            hits.append(now)
            # opportunistic cleanup so memory doesn't grow unbounded
            if len(self._hits) > 5000:
                stale = [k for k, v in self._hits.items() if not v or v[-1] < cutoff]
                for k in stale:
                    self._hits.pop(k, None)
            return True


rate_limiter = RateLimiter()


def client_ip(request) -> str:
    """Best-effort client IP. Honors X-Forwarded-For set by Render's proxy."""
    xff = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if xff:
        # first entry is the original client
        return xff.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


# --------------------------------------------------------------------------- #
#  Security headers
# --------------------------------------------------------------------------- #
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",                      # prevent clickjacking
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-XSS-Protection": "1; mode=block",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}
