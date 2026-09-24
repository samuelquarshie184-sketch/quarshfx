"""
Smart Money Concepts (SMC) / ICT Engine — Professional Trading Layer
====================================================================

Implements the core concepts used by professional prop-firm traders (FTMO
passers, ICT practitioners) to achieve 65-75% win rates:

  1. MARKET STRUCTURE — Break of Structure (BOS) & Change of Character (CHoCH)
  2. ORDER BLOCKS — Last opposite candle before displacement move
  3. FAIR VALUE GAPS (FVG) — Price imbalances that act as magnets
  4. PREMIUM / DISCOUNT — Only buy in discount, sell in premium
  5. OTE ENTRY ZONE — Optimal Trade Entry (62%-79% Fibonacci retracement)
  6. LIQUIDITY SWEEPS — Stop-hunt detection (price briefly breaks level, reverses)

This module works with CLOSE-PRICE series (no OHLC required) by deriving
swing structure from pivot detection. It NEVER raises — always returns dicts
with safe defaults so it can't crash the signal engine.

HOW IT'S BLENDED:
  - build_signal() calls these functions and adds their results to the
    confluence score (market structure agreement = +points)
  - Entry zones show the OTE price (ideal pullback entry)
  - SL is placed at structural swing level, not just ATR
  - R:R minimum shifts to 1:2 for primary targets
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger("quarshfx.smc")


def detect_swings(closes: list[float], lookback: int = 3) -> dict:
    """Detect swing highs and lows using pivot analysis.
    A swing high = a bar whose close is higher than `lookback` bars on each side.
    Returns the most recent swing high and swing low prices."""
    if len(closes) < lookback * 2 + 1:
        return {"swing_high": max(closes) if closes else 0,
                "swing_low": min(closes) if closes else 0,
                "swing_high_idx": 0, "swing_low_idx": 0}

    swing_high = 0.0
    swing_high_idx = 0
    swing_low = float("inf")
    swing_low_idx = 0

    for i in range(lookback, len(closes) - lookback):
        window = closes[i - lookback: i + lookback + 1]
        center = closes[i]
        if center == max(window) and center != swing_high:
            swing_high = center
            swing_high_idx = i
        if center == min(window) and center != swing_low:
            swing_low = center
            swing_low_idx = i

    if swing_high == 0:
        swing_high = max(closes[-20:]) if len(closes) >= 20 else max(closes)
    if swing_low == float("inf"):
        swing_low = min(closes[-20:]) if len(closes) >= 20 else min(closes)

    return {
        "swing_high": round(swing_high, 6),
        "swing_low": round(swing_low, 6),
        "swing_high_idx": swing_high_idx,
        "swing_low_idx": swing_low_idx,
    }


def detect_market_structure(closes: list[float]) -> dict:
    """Detect Break of Structure (BOS) and Change of Character (CHoCH).

    BOS = price breaks the previous swing high (bullish continuation) or
          low (bearish continuation) → trend CONFIRMED.
    CHoCH = first break in the OPPOSITE direction after a series of
            same-direction structures → potential REVERSAL.

    Returns bias ('bullish'/'bearish'), structure event, and confidence.
    """
    result = {
        "bias": "neutral",
        "event": "NONE",
        "confidence": 0.0,
        "bos_price": None,
        "choch_price": None,
    }
    if len(closes) < 20:
        return result

    swings = detect_swings(closes, lookback=3)
    sh = swings["swing_high"]
    sl = swings["swing_low"]
    current = closes[-1]

    # Identify recent structure sequence (last ~40 bars split into halves)
    mid = len(closes) // 2
    first_half = closes[:mid]
    second_half = closes[mid:]

    fh_high = max(first_half) if first_half else 0
    fh_low = min(first_half) if first_half else 0
    sh_high = max(second_half) if second_half else 0
    sh_low = min(second_half) if second_half else 0

    # BOS Bullish: second half high breaks first half high
    bos_bull = sh_high > fh_high
    # BOS Bearish: second half low breaks first half low
    bos_bear = sh_low < fh_low

    if bos_bull and not bos_bear:
        result["bias"] = "bullish"
        result["event"] = "BOS"
        result["bos_price"] = round(fh_high, 6)
        result["confidence"] = min(100.0, 60 + (sh_high - fh_high) / (fh_high or 1) * 5000)
    elif bos_bear and not bos_bull:
        result["bias"] = "bearish"
        result["event"] = "BOS"
        result["bos_price"] = round(fh_low, 6)
        result["confidence"] = min(100.0, 60 + (fh_low - sh_low) / (fh_low or 1) * 5000)
    elif bos_bull and bos_bear:
        # Both directions broke — volatile/expanding. Use most recent direction.
        result["bias"] = "bullish" if closes[-1] > closes[len(closes) // 2] else "bearish"
        result["event"] = "VOLATILE"
        result["confidence"] = 40.0
    else:
        # No structure break — ranging
        result["bias"] = "neutral"
        result["event"] = "RANGING"
        result["confidence"] = 30.0

    # CHoCH detection: current price reverses from the structure bias
    recent_5 = closes[-5:] if len(closes) >= 5 else closes
    if result["bias"] == "bullish" and current < sl:
        # Price broke below recent swing low while bullish → CHoCH
        result["event"] = "CHoCH_BEARISH"
        result["bias"] = "bearish"
        result["choch_price"] = round(sl, 6)
    elif result["bias"] == "bearish" and current > sh:
        result["event"] = "CHoCH_BULLISH"
        result["bias"] = "bullish"
        result["choch_price"] = round(sh, 6)

    return result


def detect_order_block(closes: list[float]) -> dict:
    """Detect institutional Order Block — the last opposite-direction candle
    before a strong displacement move.

    Bullish OB = last DOWN candle before a strong UP move
    Bearish OB = last UP candle before a strong DOWN move

    These zones act as support/resistance where institutions entered.
    """
    result = {"bull_ob": None, "bear_ob": None}
    if len(closes) < 10:
        return result

    avg_body = sum(abs(closes[i] - closes[i - 1]) for i in range(1, len(closes))) / (len(closes) - 1)

    # Scan last 20 bars for displacement moves
    scan = min(20, len(closes) - 2)
    for i in range(len(closes) - scan, len(closes) - 2):
        if i < 1:
            continue
        move = abs(closes[i + 2] - closes[i])
        if move > avg_body * 2.5:  # displacement = 2.5x average
            if closes[i + 2] > closes[i]:
                # Bullish displacement → look for last down candle
                for j in range(i, max(0, i - 5), -1):
                    if j > 0 and closes[j] < closes[j - 1]:
                        result["bull_ob"] = round(closes[j], 6)
                        break
            elif closes[i + 2] < closes[i]:
                # Bearish displacement → look for last up candle
                for j in range(i, max(0, i - 5), -1):
                    if j > 0 and closes[j] > closes[j - 1]:
                        result["bear_ob"] = round(closes[j], 6)
                        break
            if result["bull_ob"] or result["bear_ob"]:
                break

    return result


def calculate_premium_discount(closes: list[float]) -> dict:
    """Calculate the equilibrium (50%) of the recent trading range.
    Professional traders ONLY buy in DISCOUNT (below equilibrium) and
    ONLY sell in PREMIUM (above equilibrium). This prevents buying tops
    and selling bottoms — the #1 reason trades hit SL.
    """
    if len(closes) < 10:
        return {"equilibrium": closes[-1] if closes else 0, "range_high": 0, "range_low": 0,
                "is_premium": False, "is_discount": True, "position_pct": 50}

    recent = closes[-30:] if len(closes) >= 30 else closes
    range_high = max(recent)
    range_low = min(recent)
    equilibrium = (range_high + range_low) / 2
    current = closes[-1]
    rng = range_high - range_low or 1
    position_pct = ((current - range_low) / rng) * 100

    return {
        "equilibrium": round(equilibrium, 6),
        "range_high": round(range_high, 6),
        "range_low": round(range_low, 6),
        "is_premium": position_pct > 55,
        "is_discount": position_pct < 45,
        "position_pct": round(position_pct, 1),
    }


def calculate_ote(closes: list[float], direction: str) -> dict:
    """Optimal Trade Entry zone — the professional entry point.

    Uses the most recent significant swing and calculates the 62%-79%
    Fibonacci retracement. This is where ICT traders enter — they WAIT
    for price to pull back to this zone rather than chasing at market.

    For BUY: OTE = swing_low + (swing_high - swing_low) * (0.62 to 0.79)
    For SELL: OTE = swing_high - (swing_high - swing_low) * (0.62 to 0.79)
    """
    swings = detect_swings(closes, lookback=3)
    sh = swings["swing_high"]
    sl = swings["swing_low"]
    rng = sh - sl

    if rng <= 0 or direction == "NEUTRAL":
        return {"ote_low": None, "ote_high": None, "ote_mid": None, "active": False}

    if direction == "BUY":
        # For BUY, the swing goes from low to high. OTE is the retracement
        # back DOWN from the high toward the low (62%-79% of the move).
        ote_high = round(sh - rng * 0.62, 6)
        ote_low = round(sh - rng * 0.79, 6)
    else:
        # For SELL, OTE is the retracement UP from the low toward the high.
        ote_high = round(sl + rng * 0.79, 6)
        ote_low = round(sl + rng * 0.62, 6)

    ote_mid = round((ote_high + ote_low) / 2, 6)
    current = closes[-1]

    # Is current price inside the OTE zone?
    active = ote_low <= current <= ote_high

    return {
        "ote_low": ote_low,
        "ote_high": ote_high,
        "ote_mid": ote_mid,
        "active": active,
    }


def detect_fvg(closes: list[float]) -> dict:
    """Detect Fair Value Gap (FVG) — a 3-candle price imbalance.

    Bullish FVG: candle1 high < candle3 low (gap up)
    Bearish FVG: candle1 low > candle3 high (gap down)

    Since we only have closes, we approximate using close-to-close gaps
    that are significantly larger than average.
    """
    result = {"bull_fvg": False, "bear_fvg": False, "fvg_level": None}
    if len(closes) < 4:
        return result

    avg_move = sum(abs(closes[i] - closes[i - 1]) for i in range(1, len(closes))) / (len(closes) - 1)

    # Check last 3 candles for FVG pattern
    c1, c2, c3 = closes[-3], closes[-2], closes[-1]

    # Bullish FVG: c3 significantly higher than c1 (gap between them)
    if c3 > c1 and (c3 - c1) > avg_move * 1.5:
        result["bull_fvg"] = True
        result["fvg_level"] = round((c1 + c3) / 2, 6)
    # Bearish FVG
    elif c3 < c1 and (c1 - c3) > avg_move * 1.5:
        result["bear_fvg"] = True
        result["fvg_level"] = round((c1 + c3) / 2, 6)

    return result


def detect_liquidity_sweep(closes: list[float]) -> dict:
    """Detect a liquidity sweep (stop hunt) — price briefly breaks a key
    level then reverses. This is the highest-probability ICT setup.

    Pattern: recent low was taken out (price went below) but closed back above
    → sell-side liquidity was swept → bullish reversal likely.
    """
    result = {"sweep": None, "level": None}
    if len(closes) < 10:
        return result

    recent = closes[-15:] if len(closes) >= 15 else closes
    recent_low = min(recent[:-2])  # exclude last 2 bars
    recent_high = max(recent[:-2])
    current = closes[-1]
    prev = closes[-2]

    # Sell-side sweep: price dipped below recent_low but closed back above
    if prev < recent_low and current > recent_low:
        result["sweep"] = "SELL_SIDE"  # sell-side liquidity grabbed → bullish
        result["level"] = round(recent_low, 6)
    # Buy-side sweep: price spiked above recent_high but closed back below
    elif prev > recent_high and current < recent_high:
        result["sweep"] = "BUY_SIDE"  # buy-side liquidity grabbed → bearish
        result["level"] = round(recent_high, 6)

    return result


def analyze_all(closes: list[float], direction: str = "NEUTRAL") -> dict:
    """Run ALL SMC analyses and return a combined result dict.
    This is the main entry point called by build_signal()."""
    try:
        structure = detect_market_structure(closes)
        order_block = detect_order_block(closes)
        pd_zone = calculate_premium_discount(closes)
        ote = calculate_ote(closes, direction)
        fvg = detect_fvg(closes)
        sweep = detect_liquidity_sweep(closes)

        return {
            "structure": structure,
            "order_block": order_block,
            "premium_discount": pd_zone,
            "ote": ote,
            "fvg": fvg,
            "liquidity_sweep": sweep,
            "swings": detect_swings(closes),
        }
    except Exception as exc:
        log.warning("SMC analysis error (non-fatal): %s", str(exc)[:80])
        return {
            "structure": {"bias": "neutral", "event": "NONE", "confidence": 0},
            "order_block": {},
            "premium_discount": {"is_discount": True, "is_premium": False, "position_pct": 50},
            "ote": {"active": False},
            "fvg": {},
            "liquidity_sweep": {},
            "swings": {},
        }
