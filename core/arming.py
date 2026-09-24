"""
ARMING RADAR (v124)
===================
Pre-alerts for the Focus tab: tells the trader WHEN a mean-reversion
signal may be about to fire, so they can be at the screen instead of
missing the entry.

The MR engine fires when BOTH conditions are true:
  BUY:  RSI < 32  AND  price < Bollinger lower band
  SELL: RSI > 68  AND  price > Bollinger upper band

Both conditions are computable in advance. This module solves, from the
live candle series, the exact price that would satisfy the RSI condition
(one-bar-ahead algebra on the engine's own simple-average RSI), takes the
more demanding of the two thresholds, and converts the distance into an
estimated number of bars using current ATR.

HONEST LABELLING: the bar estimate is a statistical approximation at
current volatility — markets can accelerate or stall. Every note the
user sees says "could" / "at current volatility", never "will".
"""
from __future__ import annotations

import logging
import time

from .signal_engine_v2 import _rsi, _bollinger, _atr, _ema

log = logging.getLogger("quarshfx.arming")

MR_RSI_BUY = 32.0
MR_RSI_SELL = 68.0

_fired: dict[str, float] = {}     # symbol -> last epoch a Telegram pre-alert fired
_ALERT_COOLDOWN = 2700            # 45 minutes between pre-alerts per symbol


def _solve_rsi_trigger_prices(closes: list[float], period: int = 14) -> tuple[float, float]:
    """Solve the next-close price at which RSI would hit the MR thresholds.
    Returns (p_buy, p_sell): price → RSI 32 (buy zone) and price → RSI 68."""
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(0.0, d))
        losses.append(max(0.0, -d))
    sum_g = sum(gains[-(period - 1):])     # last 13 deltas; the 14th is the next bar
    sum_l = sum(losses[-(period - 1):])
    last = closes[-1]
    # BUY: next close p < last → RS' = sum_g / (sum_l + (last - p)) = 32/68
    #   sum_g = rs_buy * (sum_l + last - p)  →  p = last + sum_l - sum_g / rs_buy
    rs_buy = MR_RSI_BUY / (100.0 - MR_RSI_BUY)
    p_buy = last + sum_l - (sum_g / rs_buy if rs_buy > 0 else 0.0)
    # SELL: next close p > last → RS' = (sum_g + (p - last)) / sum_l = 68/32
    #   p = last + rs_sell * sum_l - sum_g
    rs_sell = MR_RSI_SELL / (100.0 - MR_RSI_SELL)
    p_sell = last + rs_sell * sum_l - sum_g
    return p_buy, p_sell


def arming_state(closes: list[float], kind: str = "forex",
                 daily_closes: list[float] | None = None) -> dict | None:
    """Compute how close this pair is to firing an MR signal.

    Returns None when there is nothing useful to say (or too little data).
    Status ladder:
      armed       — conditions could complete on the next bar (~15 min)
      approaching — ~1-2 bars of typical movement away
      watching    — ~2-4 bars on a strong move
      far         — no meaningful timing (not shown in the UI)
    """
    if not closes or len(closes) < 21:
        return None
    price = closes[-1]
    rsi = _rsi(closes)
    bb = _bollinger(closes)
    atr = _atr(closes) or (price * 0.0005)
    try:
        p_buy, p_sell = _solve_rsi_trigger_prices(closes)
    except Exception:
        return None

    # pick the side worth watching (the closer zone); the BUY trigger is the
    # LOWER of the RSI-solve price and the Bollinger band (both must be true),
    # the SELL trigger is the HIGHER of the two. When the RSI condition is
    # already satisfied (RSI past the extreme, or the solve lands on the wrong
    # side of price), the Bollinger band is the only binding constraint.
    buy_trigger = min(p_buy, bb["lower"]) if bb["lower"] else p_buy
    sell_trigger = max(p_sell, bb["upper"]) if bb["upper"] else p_sell
    buy_gap = price - buy_trigger
    sell_gap = sell_trigger - price
    side, gap, trigger = ("BUY", buy_gap, buy_trigger) if buy_gap <= sell_gap else ("SELL", sell_gap, sell_trigger)
    rsi_buy_met = rsi <= MR_RSI_BUY or p_buy >= price
    rsi_sell_met = rsi >= MR_RSI_SELL or p_sell <= price
    binding = "RSI" if ((side == "BUY" and not rsi_buy_met) or (side == "SELL" and not rsi_sell_met)) else "Bollinger band"

    est_bars = max(1, int(round(gap / atr))) if gap > 0 else 0

    if gap <= 0.75 * atr or gap <= 0:
        status = "armed"
    elif gap <= 2 * atr:
        status = "approaching"
    elif gap <= 4 * atr:
        status = "watching"
    else:
        status = "far"

    gap_txt = f"${gap:,.2f}" if kind == "metal" else f"{gap:.5f} ({gap / 0.0001:.0f} pips)"
    trig_txt = f"${trigger:,.2f}" if kind == "metal" else f"{trigger:.5f}"

    if status == "armed":
        note = (f"⚡ ARMED — the MR {side} could fire on the next 1-2 bars (~15-30 min) "
                f"at current volatility. Trigger ≈ {trig_txt} ({gap_txt} away, waiting on {binding}). STAY ALERT")
    elif status == "approaching":
        note = (f"🎯 APPROACHING — ~1-2 bars (15-45 min) of typical movement from the "
                f"MR {side} trigger ≈ {trig_txt} ({gap_txt} away, waiting on {binding})")
    elif status == "watching":
        note = (f"👀 WATCHING — a strong move could reach the MR {side} trigger "
                f"≈ {trig_txt} in ~{est_bars} bars ({gap_txt} away)")
    else:
        return {"status": "far", "rsi": round(rsi, 1), "side": side,
                "trigger": round(trigger, 5), "est_bars": est_bars, "note": ""}

    # v125: EMA-200 trend-filter state — if the filter would currently block
    # this side, SAY SO (the trader shouldn't wait for a signal that can't fire)
    try:
        from .config import get_settings
        if get_settings().mr_ema_filter_enabled and len(closes) >= 50:
            _ep = 200 if len(closes) >= 200 else 50
            _e = _ema(closes, _ep)
            if side == "BUY" and price < _e:
                note += " · ⚠ EMA-200 filter currently BLOCKS BUYs (price below the trend baseline)"
            elif side == "SELL" and price > _e:
                note += " · ⚠ EMA-200 filter currently BLOCKS SELLs (price above the trend baseline)"
    except Exception:
        pass
    # v126: daily HTF filter state
    try:
        from .config import get_settings
        _d = [c for c in (daily_closes or []) if c]
        if get_settings().mr_htf_filter_enabled and len(_d) >= 25:
            _de = _ema(_d, 20)
            if side == "BUY" and _d[-1] < _de:
                note += " · ⚠ daily EMA-20 also BLOCKS BUYs (daily trend down)"
            elif side == "SELL" and _d[-1] > _de:
                note += " · ⚠ daily EMA-20 also BLOCKS SELLs (daily trend up)"
    except Exception:
        pass

    return {
        "status": status, "side": side, "rsi": round(rsi, 1),
        "trigger": round(trigger, 5), "gap": round(gap, 5),
        "est_bars": est_bars, "atr": round(atr, 5),
        "binding": binding, "note": note,
    }


async def attach_arming(signals: list[dict], quotes: list[dict], notif: dict) -> None:
    """Called from scan_once: attach arming state to non-active focus-pair
    signals, and fire a ONE-TIME Telegram pre-alert when a pair becomes ARMED
    (45-min cooldown per symbol, focus pairs only)."""
    try:
        from .live_guard import focus_pairs
        syms = focus_pairs()
    except Exception:
        return
    qmap = {q.get("symbol"): q for q in quotes or []}
    for s in signals:
        try:
            sym = s.get("symbol")
            if sym not in syms or s.get("direction") in ("BUY", "SELL"):
                continue                       # active signal — nothing to pre-alert
            if s.get("strategy") == "gold_d1":
                continue                       # gold uses D1 zone logic (endpoint)
            q = qmap.get(sym) or {}
            closes = [c for c in (q.get("candles") or []) if c]
            st = arming_state(closes, s.get("kind", "forex"),
                              q.get("daily_closes"))
            if not st:
                continue
            s["arming"] = st
            if (st.get("status") == "armed" and s.get("market_open", True)
                    and (notif or {}).get("telegram")):
                now = time.time()
                if now - _fired.get(sym, 0.0) > _ALERT_COOLDOWN:
                    _fired[sym] = now
                    try:
                        from .notifier import send_telegram
                        await send_telegram(
                            f"⚡ PRE-ALERT — {sym}\n"
                            f"RSI {st['rsi']} · the MR {st['side']} signal could fire soon "
                            f"(trigger ≈ {st['trigger']}, waiting on {st['binding']}).\n"
                            f"Open the Focus tab and stay alert — this is a heads-up, not an entry signal."
                        )
                        log.info("ARMING pre-alert sent: %s %s", sym, st["side"])
                    except Exception as exc:
                        log.warning("arming telegram failed (non-fatal): %s", str(exc)[:50])
        except Exception:
            continue
