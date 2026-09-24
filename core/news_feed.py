"""
Live News Feed - Professional Market News.

Fetches real-time forex/crypto news from free RSS feeds (Forex Factory,
Investing.com, etc.) and displays them on the dashboard.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from xml.etree import ElementTree

log = logging.getLogger("quarshfx.news_feed")

NEWS_SOURCES = [
    {
        "name": "Forex Factory",
        "url": "https://www.forexfactory.com/rss.php",
        "type": "forex"
    },
    {
        "name": "Investing.com",
        "url": "https://www.investing.com/rss/news_1.rss",
        "type": "markets"
    },
    # --- CRYPTO news ---
    {
        "name": "CoinDesk",
        "url": "https://www.coindesk.com/arc/outboundfeeds/rss/",
        "type": "crypto"
    },
    {
        "name": "Cointelegraph",
        "url": "https://cointelegraph.com/rss",
        "type": "crypto"
    },
    # --- STOCK news ---
    {
        "name": "Yahoo Finance",
        "url": "https://finance.yahoo.com/news/rssindex",
        "type": "stocks"
    },
    {
        "name": "Benzinga",
        "url": "https://www.benzinga.com/feed",
        "type": "stocks"
    },
    {
        "name": "MarketWatch",
        "url": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
        "type": "stocks"
    },
]

_news_cache: list[dict] = []
_last_fetch: float = 0
_FETCH_TTL = 300  # 5 minutes


async def fetch_news() -> list[dict]:
    """Fetch latest market news from free RSS feeds."""
    global _news_cache, _last_fetch
    
    now = time.time()
    if _news_cache and (now - _last_fetch) < _FETCH_TTL:
        return _news_cache
    
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True,
                                     headers={"User-Agent": "QUARSHFX/1.0"}) as client:
            all_news = []
            for source in NEWS_SOURCES:
                try:
                    r = await client.get(source["url"])
                    if r.status_code != 200:
                        continue
                    
                    root = ElementTree.fromstring(r.text)
                    items = root.findall(".//item")[:10]
                    
                    for item in items:
                        title = item.findtext("title", "")
                        link = item.findtext("link", "")
                        pub = item.findtext("pubDate", "")
                        desc = item.findtext("description", "")
                        
                        if title:
                            all_news.append({
                                "title": title[:120],
                                "link": link,
                                "source": source["name"],
                                "type": source["type"],
                                "time": pub,
                                "timestamp": _parse_date(pub)
                            })
                except Exception as exc:
                    log.warning("[news] failed %s: %s", source["name"], str(exc)[:60])
            
            if all_news:
                all_news.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
                _news_cache = all_news[:20]
                _last_fetch = now
                log.info("[news] fetched %d articles", len(_news_cache))
            
            return _news_cache if _news_cache else _get_fallback_news()
    
    except Exception as exc:
        log.warning("[news] feed error: %s", str(exc)[:80])
        return _news_cache if _news_cache else _get_fallback_news()


def _parse_date(date_str: str) -> float:
    """Parse RSS date to timestamp."""
    try:
        # Try standard RSS format: "Mon, 01 Jan 2024 12:00:00 GMT"
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(date_str)
        return dt.timestamp()
    except:
        return 0


def _get_fallback_news() -> list[dict]:
    """Return placeholder if all feeds fail."""
    return [{
        "title": "Markets are calm. No major news right now.",
        "link": "",
        "source": "QUARSHFX",
        "type": "info",
        "time": "now",
        "timestamp": time.time()
    }]


async def fetch_economic_calendar() -> list[dict]:
    """Fetch upcoming economic events from Forex Factory feed."""
    from .economic_calendar import fetch_events, upcoming_high_impact
    events = await fetch_events()
    upcoming = await upcoming_high_impact(12)
    
    calendar = []
    for e in upcoming:
        calendar.append({
            "title": e["title"],
            "country": e["country"],
            "impact": e["impact"],
            "time": e["time"],
            "in_minutes": e["in"],
            "forecast": e.get("forecast", ""),
        })
    
    return calendar
