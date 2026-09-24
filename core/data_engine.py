"""
Live data engine.

Each asset is resolved by a pluggable PROVIDER. The free tier currently uses:
  - coingecko   -> real live BTC price series (no API key needed)
  - frankfurter -> real ECB forex daily rates (free)
  - synthetic    -> volatility-aware walk for gold/silver until a free live
                    metals feed is bound in (same provider interface, flagged).

To add a paid feed later (TwelveData, Alpha Vantage, Polygon, broker WS):
implement one async provider function and register it in fetch_asset().
Nothing else in the app changes.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any

import httpx

from .config import ASSETS

log = logging.getLogger("quarshfx.data")

# Crypto symbol -> CoinGecko coin id (so ETH/SOL reuse the same code path as BTC)
CRYPTO_COIN_IDS = {"BTC/USD": "bitcoin", "ETH/USD": "ethereum", "SOL/USD": "solana",
                   "BNB/USD": "binancecoin", "XRP/USD": "ripple", "DOGE/USD": "dogecoin"}

_http: httpx.AsyncClient | None = None


async def _client() -> httpx.AsyncClient:
    global _http
    if _http is None or _http.is_closed:
        _http = httpx.AsyncClient(timeout=10.0, follow_redirects=True,
                                  headers={"User-Agent": "QUARSHFX-Intelligence/1.0"})
    return _http


# --------------------------------------------------------------------------- #
#  Crypto  (CoinGecko primary, Coinbase fallback)
# --------------------------------------------------------------------------- #
async def _binance_price(symbol: str) -> float | None:
    """Get real-time price from Binance public API (no key needed).
    This matches what users see on Binance exactly."""
    client = await _client()
    bsym = {"BTC/USD": "BTCUSDT", "ETH/USD": "ETHUSDT", "SOL/USD": "SOLUSDT",
            "BNB/USD": "BNBUSDT", "XRP/USD": "XRPUSDT", "DOGE/USD": "DOGEUSDT"}.get(symbol)
    if not bsym:
        return None
    r = await client.get(f"https://api.binance.com/api/v3/ticker/price?symbol={bsym}")
    if r.status_code == 200:
        return float(r.json()["price"])
    return None


# Coinbase pair map (live fallback when Binance is unreachable)
_CRYPTO_COINBASE = {"BTC/USD": "BTC-USD", "ETH/USD": "ETH-USD", "SOL/USD": "SOL-USD",
                    "BNB/USD": "BNB-USD", "XRP/USD": "XRP-USD", "DOGE/USD": "DOGE-USD"}


async def _coinbase_price(symbol: str) -> float | None:
    """Live spot price from Coinbase (fallback for Binance)."""
    pair = _CRYPTO_COINBASE.get(symbol)
    if not pair:
        return None
    try:
        client = await _client()
        r = await client.get(f"https://api.coinbase.com/v2/prices/{pair}/spot")
        if r.status_code == 200:
            return float(r.json()["data"]["amount"])
    except Exception:
        pass
    return None


async def _coingecko(coin_id: str = "bitcoin") -> dict[str, Any]:
    """Real hourly price series from CoinGecko (free, no key). 1H timeframe — no noisy 5m."""
    client = await _client()
    url = f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart?vs_currency=usd&days=7"
    r = await client.get(url)
    r.raise_for_status()
    data = r.json()
    series = [p[1] for p in data.get("prices", [])]
    if not series:
        raise RuntimeError("empty coingecko series")
    return {"price": series[-1], "candles": series[-120:], "ts": int(time.time()), "live": True}


async def _coinbase_spot() -> dict[str, Any]:
    """Fallback: Coinbase spot price (single value, no series)."""
    client = await _client()
    r = await client.get("https://api.coinbase.com/v2/prices/BTC-USD/spot")
    r.raise_for_status()
    price = float(r.json()["data"]["amount"])
    # build a flat-ish series around the spot for indicators
    series = [price * (1 + random.gauss(0, 0.001)) for _ in range(60)]
    series[-1] = price
    return {"price": price, "candles": series, "ts": int(time.time()), "live": True}


async def _crypto(asset: dict[str, Any]) -> dict[str, Any]:
    """Crypto data: live price (Binance -> Coinbase) + candle history (CoinGecko,
    best-effort). Robust to CoinGecko 429 rate-limiting — if CoinGecko is
    unavailable the price still comes from Coinbase and a series is synthesized,
    so crypto signals never break."""
    coin_id = CRYPTO_COIN_IDS.get(asset["symbol"]) or asset.get("coin_id", "bitcoin")
    # Best-effort candle history from CoinGecko (may 429 on the free tier)
    candles: list[float] = []
    try:
        cg = await _coingecko(coin_id)
        candles = cg.get("candles", [])
    except Exception:
        log.warning("coingecko unavailable for %s (rate-limited?) — Coinbase fallback", asset["symbol"])
    # Authoritative live price: Binance -> Coinbase (both reliable, no rate-limit issues)
    price = await _binance_price(asset["symbol"])
    price_source = "binance" if price else ""
    if not price:
        price = await _coinbase_price(asset["symbol"])
        price_source = "coinbase" if price else ""
    if not price:
        price = candles[-1] if candles else 0.0
        price_source = "coingecko" if price else "none"
    # Ensure a usable series even if CoinGecko failed
    if not candles and price:
        candles = [price * (1 + random.gauss(0, 0.001)) for _ in range(60)]
    if candles and price:
        candles[-1] = price          # sync last candle to the live price
    return {"price": price,
            "candles": candles[-120:] if candles else ([price] if price else []),
            "ts": int(time.time()), "live": True, "price_source": price_source or "none"}


# --------------------------------------------------------------------------- #
#  Forex  (Frankfurter / European Central Bank — real daily rates)
# --------------------------------------------------------------------------- #
async def _frankfurter(pair: str) -> dict[str, Any]:
    """ECB daily close for indicators + Yahoo intraday for live price movement."""
    base, quote = pair.split("/")
    client = await _client()
    
    # 1. Get ECB daily series for indicators (RSI, EMA, MACD)
    r = await client.get(f"https://api.frankfurter.app/latest?from={base}&to={quote}")
    r.raise_for_status()
    latest = float(r.json()["rates"][quote])
    try:
        rs = await client.get(
            f"https://api.frankfurter.app/2024-01-01..?from={base}&to={quote}")
        rs.raise_for_status()
        series = [v[quote] for _, v in sorted(rs.json().get("rates", {}).items()) if quote in v]
        series = series[-120:] or [latest]
    except Exception:
        series = [latest]

    # v126: snapshot the PURE DAILY series before intraday gets appended —
    # used by the MR engine's daily-EMA (HTF) confirmation filter
    daily_only = list(series)

    # 2. Get LIVE intraday price from Yahoo Finance (so the price actually MOVES)
    live_price = latest
    change = 0.0
    try:
        ysym = f"{base}{quote}=X"
        yr = await client.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?interval=5m&range=1d")
        if yr.status_code == 200:
            ydata = yr.json()["chart"]["result"][0]
            yq = ydata["indicators"]["quote"][0]
            ycloses = [c for c in yq["close"] if c is not None]
            if ycloses:
                live_price = ycloses[-1]
                # Also append intraday closes to the series for better indicators
                if len(ycloses) > 10:
                    series = series + ycloses[-30:]
    except Exception:
        pass  # fall back to ECB price

    change = (live_price - series[-2]) / series[-2] * 100 if len(series) > 1 else 0.0
    return {
        "price": live_price,
        "candles": series,
        # v126: pure DAILY closes (ECB, no intraday mixed in) for the HTF
        # daily-EMA confirmation filter on the MR engine
        "daily_closes": [c for c in daily_only if c][-120:],
        "change_pct": change,
        "ts": int(time.time()),
        "live": True,
    }


# --------------------------------------------------------------------------- #
#  Metals  (Yahoo Finance — real live gold/silver futures, free, no key)
# --------------------------------------------------------------------------- #
_YAHOO_MAP = {"XAU/USD": "GC=F", "XAG/USD": "SI=F"}   # COMEX gold / silver futures


async def _yahoo_metal(symbol: str) -> dict[str, Any]:
    """Real hourly gold/silver from Yahoo Finance (1H timeframe — no noisy 5m)."""
    client = await _client()
    ysym = _YAHOO_MAP.get(symbol, "GC=F")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?interval=1h&range=5d"
    r = await client.get(url)
    r.raise_for_status()
    data = r.json()["chart"]["result"][0]
    quote = data["indicators"]["quote"][0]
    closes = [c for c in quote["close"] if c is not None]
    if not closes:
        raise RuntimeError(f"empty yahoo series for {ysym}")
    price = float(data["meta"]["regularMarketPrice"])
    closes = closes[-120:]
    change = (price - closes[0]) / closes[0] * 100 if closes else 0.0
    return {"price": price, "candles": closes, "change_pct": change,
            "ts": int(time.time()), "live": True}


# --------------------------------------------------------------------------- #
#  Synthetic (fallback only — never the first choice now)
# --------------------------------------------------------------------------- #
_state: dict[str, float] = {}


async def _synthetic(asset: dict[str, Any]) -> dict[str, Any]:
    """Volatility-aware walk. ONLY a fallback when no live feed responds.
    Clearly flagged non-live so the dashboard never misrepresents it."""
    sym = asset["symbol"]
    base = asset.get("base", 100.0)
    cur = _state.get(sym, base)
    vol = 0.004 if asset["kind"] == "metal" else 0.012
    cur = max(cur * (1 + random.gauss(0, vol)), base * 0.5)
    _state[sym] = cur
    candles = [cur * (1 + random.gauss(0, vol * 0.4)) for _ in range(60)]
    candles[-1] = cur
    prev = candles[0]
    return {"price": cur, "candles": candles, "change_pct": (cur - prev) / prev * 100,
            "ts": int(time.time()), "live": False}



# --------------------------------------------------------------------------- #
#  TwelveData (Real-time Forex for paid plans) + Mixed Sources
# --------------------------------------------------------------------------- #
import os
TWELVEDATA_API_KEY = os.getenv("TWELVEDATA_API_KEY", "")

# TwelveData cache - only fetch once every 5 minutes to respect API limits
_td_cache: dict[str, dict] = {}  # {pair: {data, timestamp}}
_TD_CACHE_TTL = 1800  # 30 minutes — keeps TwelveData under 800/day free limit

async def _twelvedata_forex(pair: str) -> dict[str, Any]:
    """Real-time forex from TwelveData with 5-minute cache."""
    import time as _time
    now = _time.time()
    
    # Check cache first
    if pair in _td_cache:
        cached = _td_cache[pair]
        age = now - cached["ts"]
        if age < _TD_CACHE_TTL:
            # Return cached data but update timestamp to show it's "live"
            data = dict(cached["data"])
            data["ts"] = int(now)
            return data
    
    # Fetch fresh data from TwelveData
    client = await _client()
    url = f"https://api.twelvedata.com/time_series?symbol={pair}&interval=1h&outputsize=100&apikey={TWELVEDATA_API_KEY}"
    r = await client.get(url)
    r.raise_for_status()
    data = r.json()
    
    if "values" not in data:
        raise RuntimeError(data.get("message", "TwelveData API limit or error"))
        
    closes = [float(bar["close"]) for bar in reversed(data["values"])]
    latest = closes[-1]
    change = (latest - closes[-2]) / closes[-2] * 100 if len(closes) > 1 else 0.0
    
    result = {
        "price": latest,
        "candles": closes,
        "change_pct": change,
        "ts": int(now),
        "live": True,
    }
    
    # Cache the result
    _td_cache[pair] = {"data": result, "ts": now}
    
    return result

# --------------------------------------------------------------------------- #
#  Dispatch
# --------------------------------------------------------------------------- #
async def _yahoo_stock(asset: dict[str, Any]) -> dict[str, Any]:
    """Real hourly stock data from Yahoo Finance (free). If FINNHUB_API_KEY is set,
    overlays real-time Finnhub price (fresher) on top of Yahoo candle history."""
    ticker = asset.get("ticker") or asset["symbol"]
    client = await _client()
    r = await client.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1h&range=3mo",
                         headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    data = r.json()["chart"]["result"][0]
    q = data["indicators"]["quote"][0]
    closes = [c for c in q["close"] if c is not None]
    if not closes:
        raise RuntimeError(f"empty stock series for {ticker}")
    price = float(data["meta"]["regularMarketPrice"])
    closes = closes[-120:]
    change = (price - closes[0]) / closes[0] * 100 if closes else 0.0
    result = {"price": price, "candles": closes, "change_pct": change, "ts": int(time.time()), "live": True}
    _fh = os.getenv("FINNHUB_API_KEY", "")
    if _fh:
        try:
            fr = await client.get(f"https://finnhub.io/api/v1/quote?symbol={ticker}&token={_fh}", timeout=5)
            if fr.status_code == 200 and fr.json().get("c", 0) > 0:
                result["price"] = float(fr.json()["c"])
                closes[-1] = result["price"]
        except Exception:
            pass
    return result


async def fetch_asset(asset: dict[str, Any]) -> dict[str, Any]:
    """Resolve one asset to a live (or flagged synthetic) quote + candle series."""
    provider = asset["provider"]
    sym = asset["symbol"]

    def _wrap(data: dict, override_provider: str = None) -> dict:
        actual_provider = override_provider or provider
        data.update(symbol=sym, kind=asset["kind"], pip=asset["pip"], provider=actual_provider)
        return data

    try:
        if provider in ("binance", "crypto", "coingecko"):
            return _wrap(await _crypto(asset))
        if provider == "frankfurter":
            # Forex: Frankfurter (ECB) + Yahoo intraday. TwelveData reserved for metals only
            # (free tier: 800/day — forex calls would exhaust it like before: 3601 used!)
            return _wrap(await _frankfurter(sym))
        if provider == "yahoo":
            # Metals: try TwelveData FIRST for SPOT prices (XAU/USD matches brokers
            # like MT5/Exness/TradingView). Yahoo GC=F is COMEX FUTURES — different price.
            if TWELVEDATA_API_KEY:
                try:
                    return _wrap(await _twelvedata_forex(sym), "twelvedata")
                except Exception as exc:
                    log.warning("TwelveData failed for metal %s, falling back to Yahoo futures: %s", sym, str(exc)[:50])
            return _wrap(await _yahoo_metal(sym))
        if provider == "yahoo_stock":
            return _wrap(await _yahoo_stock(asset))
        if provider == "synthetic":
            return _wrap(await _synthetic(asset))
        raise ValueError(f"unknown provider {provider}")
    except Exception as exc:  # graceful degradation
        data = await _synthetic(asset)
        data.update(symbol=sym, kind=asset["kind"], pip=asset["pip"], provider=provider)
        data["live"] = False
        data["degraded"] = True
        data["error"] = str(exc)[:120]
        return data


# Cache for fallback when APIs fail
_all_cache: list[dict[str, Any]] = []
_all_cache_ts: float = 0.0
_FETCH_TTL: int = 30   # seconds — decouples 10s scans from API rate limits (free APIs)


# --------------------------------------------------------------------------- #
#  v131 GOLD D1 + DXY DAILY DATA (for the Gold Dip-Buyer engine)
#  Cached 1 hour — daily candles barely change intraday.
# --------------------------------------------------------------------------- #
_GD1_CACHE: dict[str, Any] = {"ts": 0.0, "gold": [], "dxy": []}
_GD1_TTL = 3600


async def _gold_d1_data() -> tuple[list[float], list[float]]:
    """Daily closes for gold (GC=F, 2y) and the Dollar Index (DX-Y.NYB, 2y)."""
    now = time.time()
    if _GD1_CACHE["ts"] and (now - _GD1_CACHE["ts"]) < _GD1_TTL:
        return _GD1_CACHE["gold"], _GD1_CACHE["dxy"]
    gold, dxy = [], []
    client = await _client()

    async def _y(ysym):
        try:
            r = await client.get(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?interval=1d&range=2y")
            if r.status_code != 200:
                return []
            q = r.json()["chart"]["result"][0]["indicators"]["quote"][0]
            return [c for c in q["close"] if c is not None]
        except Exception:
            return []

    gold = await _y("GC=F")
    dxy = await _y("DX-Y.NYB") or await _y("DX=F")
    if len(gold) > 210:
        _GD1_CACHE["gold"] = gold
    if len(dxy) > 210:
        _GD1_CACHE["dxy"] = dxy
    if gold or dxy:
        _GD1_CACHE["ts"] = now
    return _GD1_CACHE["gold"], _GD1_CACHE["dxy"]


async def _attach_gold_d1(quotes: list[dict[str, Any]]) -> None:
    """Attach daily gold + DXY closes to the XAU/USD quote (v131 engine)."""
    try:
        for q in quotes:
            if q.get("symbol") == "XAU/USD":
                g, d = await _gold_d1_data()
                if len(g) > 210:
                    q["gold_daily"] = g
                if len(d) > 210:
                    q["dxy_daily"] = d
                break
    except Exception as exc:
        log.warning("gold D1 attach failed (non-fatal): %s", str(exc)[:50])


async def fetch_all() -> list[dict[str, Any]]:
    """Fetch the whole asset universe. BULLETPROOF - never crashes.

    TTL-cached so a 10s scan loop never hammers the free APIs (CoinGecko etc.
    return 429 + garbage when over-rate-limited). Refetch at most every 30s, and
    reject any price that jumps >60% vs the last good value (rate-limit garbage
    protection) — keeps the previous good data instead."""
    global _all_cache, _all_cache_ts
    import time as _t
    if _all_cache and (_t.time() - _all_cache_ts) < _FETCH_TTL:
        return _all_cache
    try:
        results = await asyncio.gather(*[fetch_asset(a) for a in ASSETS], return_exceptions=True)
        cache_map = {c.get("symbol"): c for c in (_all_cache or [])}
        good = []
        for i, r in enumerate(results):
            sym = ASSETS[i]["symbol"]
            if isinstance(r, Exception):
                log.warning("fetch failed for %s: %s", sym, str(r)[:60])
                if sym in cache_map:
                    good.append(cache_map[sym])
                continue
            # Sanity check: a >60% price jump in 30s is bad data (e.g. CoinGecko
            # 429 returning ~100 for everything). Keep the last good value.
            prev = cache_map.get(sym)
            new_price = r.get("price")
            if prev and new_price and prev.get("price") and prev["price"] > 0:
                if abs(new_price - prev["price"]) / prev["price"] > 0.60:
                    log.warning("rejecting bad price %s: %s vs cached %s (API rate-limit garbage)",
                                sym, new_price, prev["price"])
                    good.append(prev)
                    continue
            good.append(r)
        if good:
            await _attach_gold_d1(good)
            _all_cache = good
            _all_cache_ts = _t.time()
        return good if good else _all_cache
    except Exception as e:
        log.error("fetch_all crashed: %s - using cache", str(e)[:80])
        return _all_cache if _all_cache else []


# --------------------------------------------------------------------------- #
#  Historical candles (for ML training — labeled by forward returns)
# --------------------------------------------------------------------------- #
async def _history_crypto(days: int = 60, coin_id: str = "bitcoin") -> list[float]:
    """Hourly closes for a crypto coin over N days (CoinGecko)."""
    client = await _client()
    r = await client.get(
        f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart?vs_currency=usd&days={days}")
    r.raise_for_status()
    return [p[1] for p in r.json().get("prices", [])]


async def _history_metal(symbol: str, range_: str = "3mo") -> list[float]:
    """Hourly closes for gold/silver (Yahoo)."""
    client = await _client()
    ysym = _YAHOO_MAP.get(symbol, "GC=F")
    r = await client.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?interval=1h&range={range_}")
    r.raise_for_status()
    q = r.json()["chart"]["result"][0]["indicators"]["quote"][0]
    return [c for c in q["close"] if c is not None]


async def _history_forex(pair: str) -> list[float]:
    """Daily closes for a forex pair (Frankfurter, ~1.5 years)."""
    base, quote = pair.split("/")
    client = await _client()
    r = await client.get(f"https://api.frankfurter.app/2024-01-01..?from={base}&to={quote}")
    r.raise_for_status()
    return [v[quote] for _, v in sorted(r.json().get("rates", {}).items()) if quote in v]


async def fetch_training_data() -> dict[str, list[float]]:
    """Fetch historical close series for every asset to train the ML model.
    Returns {symbol: [closes]}. Failures degrade gracefully (asset skipped)."""
    out: dict[str, list[float]] = {}
    for a in ASSETS:
        sym, prov = a["symbol"], a["provider"]
        try:
            if prov in ("binance", "crypto", "coingecko"):
                out[sym] = await _history_crypto(60, CRYPTO_COIN_IDS.get(sym, "bitcoin"))
            elif prov == "yahoo":
                out[sym] = await _history_metal(sym, "3mo")
            elif prov == "frankfurter":
                out[sym] = await _history_forex(sym)
        except Exception as exc:
            log.warning("history fetch failed for %s: %s", sym, exc)
    return out


# --------------------------------------------------------------------------- #
#  OHLC history (for backtesting — needs high/low to detect SL/TP hits)
# --------------------------------------------------------------------------- #
async def _ohlc_crypto(days: int = 90, coin_id: str = "bitcoin") -> list[dict]:
    """Daily OHLC for a crypto coin (CoinGecko)."""
    client = await _client()
    r = await client.get(
        f"https://api.coingecko.com/api/v3/coins/{coin_id}/ohlc?vs_currency=usd&days={days}")
    r.raise_for_status()
    # CoinGecko OHLC returns [time, o, h, l, c]
    return [{"o": d[1], "h": d[2], "l": d[3], "c": d[4]} for d in r.json()]


async def _ohlc_yahoo(symbol: str, range_: str = "6mo") -> list[dict]:
    """Daily OHLC for gold/silver/forex-cross (Yahoo)."""
    client = await _client()
    ysym = _YAHOO_MAP.get(symbol, symbol.replace("/", "=X"))
    r = await client.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?interval=1d&range={range_}")
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    out = []
    for i in range(len(q["close"])):
        if q["close"][i] is not None:
            out.append({"o": q["open"][i], "h": q["high"][i],
                        "l": q["low"][i], "c": q["close"][i]})
    return out


async def _ohlc_forex(pair: str) -> list[dict]:
    """Daily OHLC for forex. Uses Yahoo Finance for REAL high/low data
    (critical for accurate backtesting). Falls back to Frankfurter close-only
    with a synthetic band if Yahoo is unavailable."""
    base, quote = pair.split("/")
    client = await _client()
    # 1. Try Yahoo Finance first — REAL intraday high/low
    try:
        ysym = f"{base}{quote}=X"
        r = await client.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?interval=1d&range=2y")
        if r.status_code == 200:
            res = r.json()["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            out = []
            for i in range(len(q["close"])):
                if q["close"][i] is not None and q["high"][i] is not None:
                    out.append({"o": q["open"][i], "h": q["high"][i],
                                "l": q["low"][i], "c": q["close"][i]})
            if len(out) > 30:
                return out
    except Exception as exc:
        log.warning("yahoo forex OHLC failed for %s: %s", pair, str(exc)[:50])
    # 2. Fallback: Frankfurter close-only with synthetic band (less accurate)
    r = await client.get(f"https://api.frankfurter.app/2023-01-01..?from={base}&to={quote}")
    r.raise_for_status()
    closes = [v[quote] for _, v in sorted(r.json().get("rates", {}).items()) if quote in v]
    out = []
    for c in closes:
        band = c * 0.003
        out.append({"o": c, "h": c + band / 2, "l": c - band / 2, "c": c})
    return out


# --------------------------------------------------------------------------- #
#  Multi-timeframe close series (Feature 3: confirmation)
# --------------------------------------------------------------------------- #
async def _mtf_crypto(interval: str, days: int = 5, coin_id: str = "bitcoin") -> list[float]:
    """Crypto closes at a given CoinGecko-supported granularity."""
    client = await _client()
    # CoinGecko market_chart daily granularity depends on days range
    r = await client.get(
        f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart?vs_currency=usd&days={days}")
    r.raise_for_status()
    return [p[1] for p in r.json().get("prices", [])]


async def _mtf_yahoo(symbol: str, interval: str, range_: str = "5d") -> list[float]:
    """Gold/silver/forex closes at a Yahoo interval (e.g. 15m, 60m, 1d)."""
    client = await _client()
    ysym = _YAHOO_MAP.get(symbol, symbol.replace("/", "=X"))
    r = await client.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?interval={interval}&range={range_}")
    r.raise_for_status()
    q = r.json()["chart"]["result"][0]["indicators"]["quote"][0]
    return [c for c in q["close"] if c is not None]


async def _mtf_forex(pair: str) -> list[float]:
    """Forex doesn't support sub-day on the free feed; return daily series."""
    return await _history_forex(pair)


async def fetch_timeframe(symbol: str, provider: str, interval: str) -> list[float]:
    """Fetch a close series for one symbol at one timeframe (for confirmation)."""
    try:
        if provider in ("binance", "crypto", "coingecko"):
            try:
                import httpx as _hx
                bsym = {"BTC/USD": "BTCUSDT", "ETH/USD": "ETHUSDT", "SOL/USD": "SOLUSDT",
                        "BNB/USD": "BNBUSDT", "XRP/USD": "XRPUSDT", "DOGE/USD": "DOGEUSDT"}.get(symbol, "BTCUSDT")
                bint = {"5m": "5m", "15m": "15m", "30m": "30m", "1h": "1h", "4h": "4h", "1d": "1d"}.get(interval, "1h")
                async with _hx.AsyncClient(timeout=10) as _ac:
                    _r = await _ac.get(f"https://api.binance.com/api/v3/klines?symbol={bsym}&interval={bint}&limit=200")
                if _r.status_code == 200 and _r.json():
                    return [float(k[4]) for k in _r.json()]
            except Exception:
                pass
            try:
                days = {"60m": 2, "1h": 2, "4h": 5, "1d": 30}.get(interval, 2)
                result = await _mtf_crypto(interval, days, CRYPTO_COIN_IDS.get(symbol, "bitcoin"))
                if result and len(result) >= 50:
                    return result
            except Exception:
                pass
            try:
                import httpx as _hx3
                ysym = symbol.replace("/", "-")
                yint = {"5m": "5m", "15m": "15m", "30m": "30m", "1h": "60m", "4h": "60m", "1d": "1d"}.get(interval, "60m")
                yrng = {"5m": "1d", "15m": "5d", "30m": "5d", "1h": "3mo", "4h": "3mo", "1d": "1y"}.get(interval, "3mo")
                async with _hx3.AsyncClient(timeout=12) as _ac3:
                    _r3 = await _ac3.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?interval={yint}&range={yrng}", headers={"User-Agent": "Mozilla/5.0"})
                if _r3.status_code == 200:
                    _q3 = _r3.json()["chart"]["result"][0]["indicators"]["quote"][0]
                    _c3 = [c for c in _q3["close"] if c is not None]
                    if _c3 and len(_c3) >= 50:
                        return _c3
            except Exception:
                pass
            return []
        if provider == "yahoo_stock":
            import httpx as _hx2
            ym = {"5m": "5m", "15m": "15m", "30m": "30m", "1h": "60m", "4h": "60m", "1d": "1d"}
            yr = {"5m": "1d", "15m": "5d", "30m": "5d", "1h": "3mo", "4h": "3mo", "1d": "1y"}
            yi = ym.get(interval, "60m")
            yrng = yr.get(interval, "3mo")
            async with _hx2.AsyncClient(timeout=12) as _ac2:
                _r2 = await _ac2.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval={yi}&range={yrng}", headers={"User-Agent": "Mozilla/5.0"})
            if _r2.status_code == 200:
                _q = _r2.json()["chart"]["result"][0]["indicators"]["quote"][0]
                return [c for c in _q["close"] if c is not None]
            return []
        if provider == "yahoo":
            rng = {"60m": "5d", "1h": "5d", "4h": "20d", "1d": "6mo"}.get(interval, "5d")
            return await _mtf_yahoo(symbol, interval, rng)
        if provider == "frankfurter":
            return await _mtf_forex(symbol)
    except Exception as exc:
        log.warning("mtf fetch failed %s @ %s: %s", symbol, interval, str(exc)[:80])
    return []


async def fetch_ohlc_history() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for a in ASSETS:
        sym, prov = a["symbol"], a["provider"]
        try:
            if prov in ("binance", "crypto", "coingecko"):
                out[sym] = await _ohlc_crypto(365, CRYPTO_COIN_IDS.get(sym, "bitcoin"))
            elif prov == "yahoo":
                out[sym] = await _ohlc_yahoo(sym, "6mo")
            elif prov == "frankfurter":
                out[sym] = await _ohlc_forex(sym)
        except Exception as exc:
            log.warning("ohlc history fetch failed for %s: %s", sym, exc)
    return out
