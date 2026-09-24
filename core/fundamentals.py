"""
Fundamental & sentiment analysis — directional bias from NON-technical sources.

Blended into signal strength by build_signal() so predictions finally combine
TECHNICAL + FUNDAMENTAL input (previously the bot was 100% technical).

Sources (all free / public):
  - Crypto Fear & Greed Index  (alternative.me)            → crypto sentiment
  - Binance Open Interest + Long/Short ratio (fapi)        → crypto positioning/flow
  - Forex interest-rate differentials (central-bank map)   → forex fundamental bias
  - Metals: inverse USD strength

Design: an async refresh() populates a module cache (TTL ~10 min, called from the
scan loop). build_signal() reads the cache synchronously via bias().
"""
from __future__ import annotations

import logging
import time

import httpx

log = logging.getLogger("quarshfx.fund")

FNG_URL = "https://api.alternative.me/fng/?limit=1"
FAPI = "https://fapi.binance.com"

# Our crypto symbol -> Binance futures symbol (for OI / long-short positioning)
CRYPTO_FAPI = {
    "BTC/USD": "BTCUSDT", "ETH/USD": "ETHUSDT", "SOL/USD": "SOLUSDT",
    "BNB/USD": "BNBUSDT", "XRP/USD": "XRPUSDT", "DOGE/USD": "DOGEUSDT",
}

_cache: dict = {"fng": None, "oi": {}, "ls": {}, "ts": 0.0}
_TTL = 600  # refresh at most every 10 minutes


async def refresh() -> None:
    """Refresh the fundamentals cache. Self-throttles via TTL — safe to call each scan."""
    global _cache
    now = time.time()
    if now - _cache.get("ts", 0.0) < _TTL:
        return
    fng = None
    oi: dict = {}
    ls: dict = {}
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            # 1) Fear & Greed Index (crypto market-wide sentiment)
            try:
                r = await c.get(FNG_URL, timeout=8)
                if r.status_code == 200:
                    row = (r.json().get("data") or [{}])[0]
                    fng = {"value": int(row.get("value", 50)),
                           "class": row.get("value_classification", "")}
            except Exception:
                pass
            # 2) Binance open interest + long/short per crypto symbol
            for sym, bsm in CRYPTO_FAPI.items():
                try:
                    ro = await c.get(f"{FAPI}/fapi/v1/openInterest?symbol={bsm}", timeout=6)
                    if ro.status_code == 200:
                        oi[sym] = float(ro.json().get("openInterest", 0))
                except Exception:
                    pass
                try:
                    rl = await c.get(
                        f"{FAPI}/futures/data/globalLongShortAccountRatio"
                        f"?symbol={bsm}&period=15m", timeout=6)
                    if rl.status_code == 200:
                        arr = rl.json()
                        if arr:
                            ls[sym] = float(arr[0].get("longShortRatio", 1.0))
                except Exception:
                    pass
    except Exception as exc:
        log.warning("fundamentals refresh failed: %s", str(exc)[:60])
        return
    _cache = {"fng": fng, "oi": oi, "ls": ls, "ts": now}
    log.info("fundamentals refreshed: F&G=%s OI=%d symbols LS=%d symbols",
             (fng or {}).get("value"), len(oi), len(ls))


def detail(symbol: str, kind: str) -> dict:
    """Raw fundamental data for a symbol (for display / transparency)."""
    return {
        "fng": _cache.get("fng"),
        "open_interest": _cache.get("oi", {}).get(symbol),
        "long_short": _cache.get("ls", {}).get(symbol),
    }


def bias(symbol: str, kind: str, trend_up: bool) -> float:
    """Fundamental/sentiment bias in [-1, +1] ALIGNED TO the trade direction.
    +1 = fundamentals strongly support this direction; -1 = strongly against.
    Reads the cached values (sync). Returns 0.0 when no data (neutral)."""
    b = 0.0
    if kind == "crypto":
        fng = (_cache.get("fng") or {}).get("value")
        if fng is not None:
            # Greed (high) = bullish momentum; Fear (low) = bearish.
            b += (fng - 50) / 50.0                       # -1..+1
        ls_ratio = _cache.get("ls", {}).get(symbol)
        if ls_ratio is not None and ls_ratio > 0:
            # Crowd positioning: ratio>1 = more longs (bullish), <1 = bearish. Small tilt.
            b += max(-0.3, min(0.3, (ls_ratio - 1.0)))
    elif kind == "forex":
        try:
            from .config import get_settings
            rates = get_settings().cb_rates
            base, quote = symbol.split("/")
            diff = rates.get(base, 0.0) - rates.get(quote, 0.0)
            b += max(-1.0, min(1.0, diff / 5.0))          # rate differential → strength
        except Exception:
            pass
    elif kind == "metal":
        # USD-denominated: strong USD (high rate) → metals down.
        try:
            from .config import get_settings
            rates = get_settings().cb_rates
            b += max(-0.5, min(0.5, -(rates.get("USD", 4.0) - 4.0) / 5.0))
        except Exception:
            pass
    # Align to the trade direction (flip for SELL)
    return b if trend_up else -b
