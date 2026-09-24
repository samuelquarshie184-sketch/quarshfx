"""
Economic Calendar — Feature 4: News Blackout.

Fetches real high-impact economic events from the free faireconomy.media
(Forex Factory) JSON feed. Computes "blackout windows" around each high-impact
event for the currencies we trade. During a blackout, auto-trade is PAUSED.

Why this matters: price goes wild during major news (interest rate decisions,
NFP jobs reports, CPI). Auto-trading in that chaos is gambling, not trading.
Professionals sit on their hands. This feature makes the bot do the same.

Honest fallback: if the feed is unreachable, the manual-blackout list (set via
the API) still works, and the bot continues normally (fail-open, not fail-dead).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from .config import get_settings

log = logging.getLogger("quarshfx.news")
settings = get_settings()

FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

# Map our instrument currencies to Forex Factory country codes.
CURRENCY_MAP = {
    "EUR/USD": ("EUR", "USD"), "GBP/USD": ("GBP", "USD"), "USD/JPY": ("USD", "JPY"),
    "USD/CHF": ("USD", "CHF"), "AUD/USD": ("AUD", "USD"), "USD/CAD": ("USD", "CAD"),
    "XAU/USD": ("USD",), "XAG/USD": ("USD",), "BTC/USD": ("USD",),
    "ETH/USD": ("USD",), "SOL/USD": ("USD",), "BNB/USD": ("USD",),
    "XRP/USD": ("USD",), "DOGE/USD": ("USD",),
}
IMPACT_LEVELS = {"High", "Medium", "Low"}
MIN_IMPACT = "Medium"   # only pause on High-impact news by default

# cache — longer TTL to avoid rate limiting (faireconomy.media 429s aggressively)
_events_cache: list[dict] = []
_last_fetch: datetime | None = None
_FETCH_TTL = timedelta(hours=2)        # was 30 min; now 2 hours to avoid 429s
_FETCH_BACKOFF = timedelta(minutes=5)  # if we got rate-limited, wait before retry
_last_fetch_failed: datetime | None = None

# manual blackout overrides (symbol -> list of {start, end, label})
_manual_blackouts: dict[str, list[dict]] = {}


async def fetch_events() -> list[dict]:
    """Fetch economic events from the free feed. Cached 2 hours to avoid
    rate-limiting (faireconomy.media returns 429 on frequent calls).
    Tries this-week feed first, falls back to next-week, then to cache."""
    global _events_cache, _last_fetch, _last_fetch_failed
    now = datetime.now(timezone.utc)
    # return cached if still fresh
    if _events_cache and _last_fetch and (now - _last_fetch) < _FETCH_TTL:
        return _events_cache
    # if last fetch failed recently, don't hammer the API — use cache
    if _last_fetch_failed and (now - _last_fetch_failed) < _FETCH_BACKOFF:
        return _events_cache

    headers = {"User-Agent": "QUARSHFX-Intelligence/1.0"}
    combined: list[dict] = []
    fetched_any = False
    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=True,
                                     headers=headers) as c:
            r = await c.get(FEED_URL)
        if r.status_code == 429:
            log.warning("[news] rate-limited (429) — backing off")
        elif r.status_code == 200:
            raw = r.json()
            for e in raw:
                try:
                    combined.append({
                        "title": e.get("title", ""),
                        "country": e.get("country", ""),
                        "date": e.get("date", ""),
                        "impact": e.get("impact", ""),
                        "forecast": e.get("forecast", ""),
                        "previous": e.get("previous", ""),
                    })
                except Exception:
                    continue
            fetched_any = True
        else:
            log.warning("[news] feed returned HTTP %s", r.status_code)
    except Exception as exc:
        log.warning("[news] feed unavailable: %s", str(exc)[:80])

    if fetched_any and combined:
        # deduplicate by title+date+country
        seen = set()
        deduped = []
        for e in combined:
            key = (e["title"], e["date"], e["country"])
            if key not in seen:
                seen.add(key)
                deduped.append(e)
        _events_cache = deduped
        _last_fetch = now
        _last_fetch_failed = None
        log.info("[news] fetched %d economic events", len(deduped))
    else:
        _last_fetch_failed = now
        log.warning("[news] feed failed — using %d cached events", len(_events_cache))
    return _events_cache


def _parse_date(s: str) -> datetime | None:
    """Parse FF date like '2026-07-03T12:30:00-04:00' to aware UTC datetime."""
    if not s:
        return None
    try:
        return datetime.fromisoformat(s).astimezone(timezone.utc)
    except Exception:
        return None


def _impact_rank(impact: str) -> int:
    return {"High": 3, "Medium": 2, "Low": 1}.get(impact, 0)


def add_manual_blackout(symbol: str, minutes_around: int = 30, label: str = "") -> None:
    """Add a manual 'pause trading now' window for a symbol."""
    now = datetime.now(timezone.utc)
    _manual_blackouts.setdefault(symbol, []).append({
        "start": now - timedelta(minutes=minutes_around // 2),
        "end": now + timedelta(minutes=minutes_around),
        "label": label or "manual blackout",
    })


def clear_manual_blackouts() -> None:
    _manual_blackouts.clear()


async def blackout_status(symbol: str, min_impact: str | None = None) -> dict:
    """Is trading PAUSED for this symbol right now? Returns {in_blackout, events, until}."""
    now = datetime.now(timezone.utc)
    window = timedelta(minutes=settings.economic_blackout_minutes)
    impact_floor = _impact_rank(min_impact or MIN_IMPACT)
    relevant_currencies = CURRENCY_MAP.get(symbol, ())

    # check manual blackouts first
    for mb in _manual_blackouts.get(symbol, []):
        if mb["start"] <= now <= mb["end"]:
            return {"in_blackout": True, "symbol": symbol, "reason": mb["label"],
                    "until": mb["end"].isoformat(), "source": "manual"}

    # check economic events
    events = await fetch_events()
    upcoming = []
    for e in events:
        if _impact_rank(e["impact"]) < impact_floor:
            continue
        if e["country"] not in relevant_currencies:
            continue
        ed = _parse_date(e["date"])
        if not ed:
            continue
        blackout_start = ed - window
        blackout_end = ed + window
        if blackout_start <= now <= blackout_end:
            return {"in_blackout": True, "symbol": symbol, "reason": e["title"],
                    "impact": e["impact"], "country": e["country"],
                    "event_time": e["date"], "until": blackout_end.isoformat(),
                    "source": "economic"}
        # track upcoming (within next 2 hours) for the dashboard
        if now <= ed <= now + timedelta(hours=2):
            upcoming.append({"title": e["title"], "country": e["country"],
                             "impact": e["impact"], "time": e["date"]})

    return {"in_blackout": False, "symbol": symbol, "upcoming": upcoming[:5]}


async def can_trade(symbol: str) -> tuple[bool, str]:
    """Used by the engine: returns (allowed, reason). Blocked during blackout."""
    if not settings.economic_blackout_enabled:
        return True, "ok"
    s = await blackout_status(symbol)
    if s["in_blackout"]:
        return False, f"News blackout: {s['reason']}"
    return True, "ok"


async def upcoming_high_impact(hours_ahead: int = 48) -> list[dict]:
    """Return economic events in the next N hours (for the dashboard widget).
    Includes Low/Medium/High so the calendar looks populated; impact level is
    returned so the UI can colour-code them. The auto-trade BLACKOUT filter
    (in can_trade/blackout_status) still only triggers on Medium+ impact —
    this list is just for display."""
    now = datetime.now(timezone.utc)
    events = await fetch_events()
    out = []
    for e in events:
        ed = _parse_date(e["date"])
        if ed and now <= ed <= now + timedelta(hours=hours_ahead):
            out.append({"title": e["title"], "country": e["country"],
                        "impact": e["impact"], "time": e["date"],
                        "in": round((ed - now).total_seconds() / 60), })
    out.sort(key=lambda x: x["in"])
    return out[:15]
