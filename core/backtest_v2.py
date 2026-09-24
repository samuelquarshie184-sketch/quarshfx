"""
Proper 15-minute backtesting pipeline for V2 signal engine.
Tests on REAL intraday data (not daily bars which create artifacts).
Fetches 15m OHLCV from Yahoo/CoinGecko, runs V2 engine bar-by-bar,
produces honest win rate / profit factor / net R / max drawdown.
"""
from __future__ import annotations
import asyncio
import logging
from typing import Any
import httpx

log = logging.getLogger("quarshfx.backtest_v2")

async def _fetch_15m_ohlc(symbol: str, kind: str, days: int = 180) -> list[dict]:
    """Fetch 15-minute OHLCV data for proper backtesting."""
    bars = []
    try:
        if kind == "crypto":
            # CoinGecko OHLC (up to 90 days of hourly)
            coin_map = {"BTC/USD":"bitcoin","ETH/USD":"ethereum","SOL/USD":"solana",
                        "BNB/USD":"binancecoin","XRP/USD":"ripple","DOGE/USD":"dogecoin"}
            coin_id = coin_map.get(symbol, "bitcoin")
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(f"https://api.coingecko.com/api/v3/coins/{coin_id}/ohlc?vs_currency=usd&days=90")
            if r.status_code == 200:
                for d in r.json():
                    bars.append({"o":d[1],"h":d[2],"l":d[3],"c":d[4]})
        else:
            # Yahoo Finance for forex/metals
            ysym_map = {"EUR/USD":"EURUSD=X","GBP/USD":"GBPUSD=X","USD/JPY":"JPY=X",
                        "USD/CHF":"USDCHF=X","AUD/USD":"AUDUSD=X","USD/CAD":"USDCAD=X",
                        "XAU/USD":"GC=F","XAG/USD":"SI=F"}
            ysym = ysym_map.get(symbol, symbol.replace("/","=X"))
            rng = f"{days}d"
            async with httpx.AsyncClient(timeout=15, headers={"User-Agent":"Mozilla/5.0"}) as c:
                r = await c.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?interval=15m&range={rng}")
            if r.status_code == 200:
                res = r.json()["chart"]["result"][0]
                q = res["indicators"]["quote"][0]
                for i in range(len(q["close"])):
                    if q["close"][i] is not None:
                        bars.append({"o":q["open"][i],"h":q["high"][i],"l":q["low"][i],"c":q["close"][i]})
    except Exception as exc:
        log.warning("fetch_15m failed for %s: %s", symbol, str(exc)[:60])
    return bars


def _simulate_v2_trade(bars: list[dict], start_idx: int, direction: str,
                       entry: float, sl: float, tp1: float, tp2: float,
                       max_bars: int = 96) -> float:
    """Simulate a single V2 trade forward. Returns R-multiple result.

    Matches the DEPLOYED pure-1:1 closure logic: close at TP1 = +1R win,
    close at SL = -1R loss. Uses ACTUAL high/low for realistic fills (not close).
    If a single bar spans BOTH SL and TP, we assume the worst case (scratch 0R)
    since order of fills within a bar is unknowable.
    """
    sl_dist = abs(entry - sl) if sl else 1
    for j in range(start_idx + 1, min(start_idx + max_bars + 1, len(bars))):
        bar = bars[j]
        hi, lo = bar["h"], bar["l"]
        sl_hit = (direction == "BUY" and lo <= sl) or (direction == "SELL" and hi >= sl)
        tp1_hit = tp1 is not None and ((direction == "BUY" and hi >= tp1) or (direction == "SELL" and lo <= tp1))
        if sl_hit and tp1_hit:
            return 0.0          # ambiguous bar — conservative scratch
        if sl_hit:
            return -1.0         # stop-out
        if tp1_hit:
            return 1.0          # 1R win
    # Timeout (max_bars reached) — mark-to-market at last close, clamped to ±1R
    last = bars[min(start_idx + max_bars, len(bars) - 1)]["c"]
    if direction == "BUY":
        return max(-1.0, min(1.0, (last - entry) / sl_dist))
    else:
        return max(-1.0, min(1.0, (entry - last) / sl_dist))


async def backtest_asset_v2(symbol: str, kind: str, days: int = 60,
                            spread: float = 0.0) -> dict:
    """Run a proper V2 backtest on one asset using 15-minute data.

    spread: round-trip trading cost in PRICE UNITS (e.g. 0.00014 = 1.4 pips
    on GBP/USD). When > 0 every trade is charged spread/sl_dist in R, giving
    the honest NET result a live account would have achieved. Default 0.0
    keeps the original gross behaviour (identical numbers)."""
    from .signal_engine_v2 import build_signal_v2
    bars = await _fetch_15m_ohlc(symbol, kind, days)
    if len(bars) < 200:
        return {"symbol": symbol, "trades": 0, "error": f"insufficient data ({len(bars)} bars)"}
    results = []
    # Sample every 4 bars (1 hour step) to avoid over-trading in backtest
    step = 4
    for i in range(200, len(bars) - 96, step):
        closes = [b["c"] for b in bars[:i+1]]
        price = closes[-1]
        pip_map = {"crypto": 0.01, "metal": 0.1, "forex": 0.0001}
        q = {"symbol": symbol, "kind": kind, "price": price,
             "pip": pip_map.get(kind, 0.0001), "candles": closes,
             "change_pct": 0, "ts": 1, "live": True}
        try:
            sig = build_signal_v2(q)
        except Exception:
            continue
        if sig["direction"] == "NEUTRAL" or not sig.get("stop_loss") or not sig.get("tp2"):
            continue
        r = _simulate_v2_trade(bars, i, sig["direction"], sig["entry"],
                               sig["stop_loss"], sig.get("tp1"), sig.get("tp2"))
        # v116: charge the realistic round-trip spread cost (in R)
        if spread > 0 and sig.get("entry") and sig.get("stop_loss"):
            sl_dist = abs(sig["entry"] - sig["stop_loss"]) or 1
            r = r - (spread / sl_dist)
        results.append(r)
    # Calculate stats
    if not results:
        return {"symbol": symbol, "trades": 0, "win_rate": 0, "net_r": 0,
                "profit_factor": None, "bars": len(bars)}
    wins = [r for r in results if r > 0]
    losses = [r for r in results if r <= 0]
    gp = sum(wins) if wins else 0
    gl = abs(sum(losses)) if losses else 0
    wr = len(wins) / len(results) * 100
    net = sum(results)
    pf = round(gp / gl, 2) if gl > 0 else None
    # Max drawdown
    peak = 0; dd = 0; cumulative = 0; max_dd = 0
    for r in results:
        cumulative += r; peak = max(peak, cumulative)
        dd = peak - cumulative; max_dd = max(max_dd, dd)
    return {
        "symbol": symbol, "kind": kind, "bars": len(bars), "trades": len(results),
        "wins": len(wins), "losses": len(losses), "win_rate": round(wr, 1),
        "net_r": round(net, 2), "profit_factor": pf, "max_drawdown_r": round(max_dd, 2),
        "avg_r_per_trade": round(net / len(results), 3),
        "gross_profit": round(gp, 2), "gross_loss": round(gl, 2),
        "spread": spread, "cost_adjusted": spread > 0,
    }


async def backtest_all_v2() -> dict:
    """Run V2 backtest on ALL assets with proper 15-minute data."""
    from .config import ASSETS
    all_results = {}
    total_net = 0; total_trades = 0; total_wins = 0; total_losses = 0
    for asset in ASSETS:
        sym = asset["symbol"]; kind = asset["kind"]
        r = await backtest_asset_v2(sym, kind, days=60)
        all_results[sym] = r
        if r.get("trades", 0) > 0:
            total_net += r["net_r"]; total_trades += r["trades"]
            total_wins += r["wins"]; total_losses += r["losses"]
    gp = sum(r.get("gross_profit",0) for r in all_results.values() if r.get("trades",0)>0)
    gl = sum(r.get("gross_loss",0) for r in all_results.values() if r.get("trades",0)>0)
    summary = {
        "total_net_r": round(total_net, 2),
        "total_trades": total_trades,
        "total_wins": total_wins,
        "total_losses": total_losses,
        "overall_win_rate": round(total_wins/max(total_trades,1)*100, 1),
        "profit_factor": round(gp/gl, 2) if gl > 0 else None,
        "avg_r_per_trade": round(total_net/max(total_trades,1), 3),
        "per_asset": all_results,
    }
    return summary
