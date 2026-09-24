"""
Forex market session engine.

Computes which global trading sessions (Sydney, Tokyo, London, New York)
are open right now in UTC, plus an overall "markets open" flag. Crypto
is treated as 24/7. Metals follow London/NY overlap hours.

FIXED: Now correctly shows all markets CLOSED on weekends.
"""
from __future__ import annotations

from datetime import datetime, timezone

# Each session expressed in UTC (open_hour, close_hour).
# Sessions that wrap midnight are handled by close < open.
SESSIONS = [
    {"name": "Sydney",   "open": 22, "close": 7,  "region": "Asia/Pacific"},
    {"name": "Tokyo",    "open": 0,  "close": 9,  "region": "Asia"},
    {"name": "London",   "open": 8,  "close": 17, "region": "Europe"},
    {"name": "New York", "open": 13, "close": 22, "region": "Americas"},
]


def _is_open(now_utc_hour: float, sess_open: int, sess_close: int) -> bool:
    """Handle sessions that cross midnight (e.g. Sydney 22:00 -> 07:00)."""
    if sess_open < sess_close:
        return sess_open <= now_utc_hour < sess_close
    # wraps midnight
    return now_utc_hour >= sess_open or now_utc_hour < sess_close


def market_status(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    hour = now.hour + now.minute / 60.0
    
    # Check if it's a weekend (Saturday=5, Sunday=6)
    # Forex is closed weekends. Sydney opens Sunday 22:00 UTC.
    weekday = now.weekday()
    is_weekend = weekday >= 5  # Saturday or Sunday
    is_sunday_late = (weekday == 6 and hour >= 22)  # Sunday after 22:00 UTC = Sydney opens

    active = []
    for s in SESSIONS:
        # On weekends, all sessions are closed (except Sydney on Sunday late)
        if is_weekend and not is_sunday_late:
            open_now = False
        elif is_weekend and is_sunday_late and s["name"] == "Sydney":
            open_now = _is_open(hour, s["open"], s["close"])
        else:
            open_now = _is_open(hour, s["open"], s["close"])
        active.append({
            "name": s["name"],
            "region": s["region"],
            "open_utc": s["open"],
            "close_utc": s["close"],
            "is_open": open_now,
        })

    forex_open = any(s["is_open"] for s in active)
    overlap = sum(1 for s in active if s["is_open"]) >= 2  # London/NY = peak liquidity

    return {
        "server_time_utc": now.isoformat(timespec="seconds"),
        "server_time_local": now.astimezone().strftime("%H:%M:%S"),
        "forex_open": forex_open,
        "peak_liquidity": overlap,
        "sessions": active,
        # Crypto never sleeps
        "crypto_open": True,
        "notes": "Peak liquidity window (London/NY overlap)" if overlap else
                 ("Markets open" if forex_open else "Markets closed (weekend) — Crypto still LIVE 24/7"),
    }
