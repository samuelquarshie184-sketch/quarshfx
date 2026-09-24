"""
QUARSHFX Signal Engine V2 — Adaptive Multi-Asset Professional Signal Analyzer
=============================================================================

Rebuilt from scratch. Combines the best techniques from multiple proven GitHub
repos + institutional trading logic into ONE unified, adaptive engine.

ARCHITECTURE (5 independent analysis layers → unified confluence score):
  Layer 1: TECHNICAL — EMA stack, RSI, MACD, Bollinger, ATR, candle patterns
  Layer 2: STRUCTURE — Market regime (trending/ranging/volatile), BOS/CHoCH
  Layer 3: SMART MONEY — Order blocks, FVG, liquidity, premium/discount, OTE
           (uses professional smartmoneyconcepts package when available)
  Layer 4: FUNDAMENTALS — Fear & Greed, rate differentials, sentiment
  Layer 5: ML — XGBoost probability prediction

ADAPTIVE: Each asset class (forex/metal/crypto) gets optimized parameters.
ENTRY TIMING: Pullback detection — waits for optimal entry, doesn't chase.

DESIGN PRINCIPLES:
  - NO single indicator determines direction — CONFLUENCE required
  - Each layer votes independently (bullish/bearish/neutral)
  - Final direction = majority vote weighted by layer confidence
  - Entry score = weighted sum of all aligned layers
  - Works for ALL assets (forex, metals, crypto) — not gold-only
"""
from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np

log = logging.getLogger("quarshfx.engine_v2")


# ================================================================== #
#  INDICATOR CALCULATIONS (clean, vectorized where possible)
# ================================================================== #

def _ema(values: list[float], period: int) -> float:
    if len(values) < period:
        return sum(values) / len(values) if values else 0
    k = 2 / (period + 1)
    e = sum(values[:period]) / period
    for v in values[period:]:
        e = v * k + e * (1 - k)
    return e


def _rsi(closes: list[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(0, d))
        losses.append(max(0, -d))
    avg_g = sum(gains[-period:]) / period
    avg_l = sum(losses[-period:]) / period
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return 100 - (100 / (1 + rs))


def _macd(closes: list[float]) -> tuple[float, float]:
    """Returns (MACD line, signal line)."""
    if len(closes) < 35:
        return 0.0, 0.0
    ema12 = _ema(closes[-30:], 12)
    ema26 = _ema(closes[-35:], 26)
    macd_line = ema12 - ema26
    # Simple signal (would need MACD histogram series for accuracy)
    signal = macd_line * 0.9  # approximation
    return macd_line, signal


def _bollinger(closes: list[float], period: int = 20, std_dev: float = 2.0) -> dict:
    if len(closes) < period:
        return {"upper": 0, "mid": 0, "lower": 0, "pct": 0.5}
    window = closes[-period:]
    mid = sum(window) / period
    var = sum((x - mid) ** 2 for x in window) / period
    sd = math.sqrt(var)
    upper = mid + sd * std_dev
    lower = mid - sd * std_dev
    price = closes[-1]
    rng = upper - lower or 1
    pct = (price - lower) / rng
    return {"upper": upper, "mid": mid, "lower": lower, "pct": max(0, min(1, pct))}


def _atr(closes: list[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return abs(closes[-1] - closes[-2]) if len(closes) >= 2 else 0.01
    trs = []
    for i in range(1, len(closes)):
        trs.append(abs(closes[i] - closes[i - 1]))
    return sum(trs[-period:]) / period


def _atr_pct(closes: list[float], period: int = 14) -> float:
    """ATR as percentage of price — normalized volatility."""
    atr = _atr(closes, period)
    price = closes[-1] if closes else 1
    return (atr / price * 100) if price > 0 else 1.0


def _candle_pattern(closes: list[float]) -> str:
    """Detect basic candle patterns from close series."""
    if len(closes) < 3:
        return "NONE"
    c1, c2, c3 = closes[-3], closes[-2], closes[-1]
    body2 = abs(c2 - c1)
    body3 = abs(c3 - c2)
    # Bullish engulfing (approx)
    if c2 < c1 and c3 > c2 and body3 > body2:
        return "BULLISH_ENGULFING"
    if c2 > c1 and c3 < c2 and body3 > body2:
        return "BEARISH_ENGULFING"
    # Momentum continuation
    if c3 > c2 > c1:
        return "BULLISH_MOMENTUM"
    if c3 < c2 < c1:
        return "BEARISH_MOMENTUM"
    # Reversal hint
    if c2 < c1 and c3 > c2:
        return "BULLISH_REVERSAL"
    if c2 > c1 and c3 < c2:
        return "BEARISH_REVERSAL"
    return "NONE"


def _stoch(closes: list[float], period: int = 14) -> tuple[float, float]:
    """Stochastic oscillator — (%K, %D)."""
    if len(closes) < period:
        return 50.0, 50.0
    window = closes[-period:]
    hi = max(window)
    lo = min(window)
    rng = hi - lo or 1
    k = ((closes[-1] - lo) / rng) * 100
    # %D = 3-period SMA of %K (approximate)
    ks = []
    for i in range(-3, 0):
        if len(closes) >= period + abs(i):
            w = closes[-period + i: -period + i + period] if i < 0 else closes[-period:]
            h = max(w) if w else hi
            l = min(w) if w else lo
            r = h - l or 1
            ks.append(((closes[-1 + i] - l) / r) * 100 if len(closes) >= abs(i) else k)
    d = sum(ks) / len(ks) if ks else k
    return k, d


# ================================================================== #
#  LAYER 1: TECHNICAL ANALYSIS
# ================================================================== #

def _layer_technical(closes: list[float]) -> dict:
    """Layer 1: Technical indicators voting."""
    price = closes[-1]
    ema9 = _ema(closes, 9)
    ema21 = _ema(closes, 21)
    ema50 = _ema(closes, 50) if len(closes) >= 50 else _ema(closes, len(closes))
    ema200 = _ema(closes, 200) if len(closes) >= 200 else _ema(closes, len(closes))
    rsi_v = _rsi(closes)
    macd_line, macd_signal = _macd(closes)
    bb = _bollinger(closes)
    stoch_k, stoch_d = _stoch(closes)
    pattern = _candle_pattern(closes)
    atr = _atr(closes)

    # Stack alignment (strongest trend signal)
    ema_stack_bull = ema9 > ema21 > ema50
    ema_stack_bear = ema9 < ema21 < ema50

    # --- Voting ---
    votes = []  # (direction, weight)
    # EMA trend
    if ema9 > ema21:
        votes.append(("BUY", 15 if ema_stack_bull else 8))
    elif ema9 < ema21:
        votes.append(("SELL", 15 if ema_stack_bear else 8))
    # Higher TF bias
    if ema50 > ema200:
        votes.append(("BUY", 12))
    elif ema50 < ema200:
        votes.append(("SELL", 12))
    # RSI
    if rsi_v < 35:
        votes.append(("BUY", 10))  # oversold → buy
    elif rsi_v > 65:
        votes.append(("SELL", 10))  # overbought → sell
    elif rsi_v > 50:
        votes.append(("BUY", 5))
    else:
        votes.append(("SELL", 5))
    # MACD
    if macd_line > macd_signal:
        votes.append(("BUY", 8))
    else:
        votes.append(("SELL", 8))
    # Bollinger
    if bb["pct"] < 0.2:
        votes.append(("BUY", 7))  # near lower band
    elif bb["pct"] > 0.8:
        votes.append(("SELL", 7))  # near upper band
    # Stochastic
    if stoch_k < 20:
        votes.append(("BUY", 6))
    elif stoch_k > 80:
        votes.append(("SELL", 6))
    # Candle pattern
    if "BULLISH" in pattern:
        votes.append(("BUY", 8 if "ENGULFING" in pattern or "MOMENTUM" in pattern else 5))
    elif "BEARISH" in pattern:
        votes.append(("SELL", 8 if "ENGULFING" in pattern or "MOMENTUM" in pattern else 5))

    # Tally
    buy_score = sum(w for d, w in votes if d == "BUY")
    sell_score = sum(w for d, w in votes if d == "SELL")
    direction = "BUY" if buy_score > sell_score else ("SELL" if sell_score > buy_score else "NEUTRAL")
    confidence = abs(buy_score - sell_score) / (buy_score + sell_score) if (buy_score + sell_score) > 0 else 0

    return {
        "direction": direction,
        "confidence": round(confidence * 100, 1),
        "buy_score": buy_score,
        "sell_score": sell_score,
        "rsi": round(rsi_v, 1),
        "ema_stack": "bull" if ema_stack_bull else ("bear" if ema_stack_bear else "mixed"),
        "macd": "bull" if macd_line > macd_signal else "bear",
        "bollinger_pct": round(bb["pct"], 2),
        "stoch_k": round(stoch_k, 1),
        "pattern": pattern,
        "atr": atr,
        "atr_pct": round(_atr_pct(closes), 2),
        "ema9": round(ema9, 6),
        "ema21": round(ema21, 6),
        "ema50": round(ema50, 6),
        "ema200": round(ema200, 6),
    }


# ================================================================== #
#  LAYER 2: MARKET STRUCTURE / REGIME
# ================================================================== #

def _layer_structure(closes: list[float]) -> dict:
    """Layer 2: Market regime + structure analysis."""
    if len(closes) < 50:
        return {"direction": "NEUTRAL", "confidence": 0, "regime": "UNKNOWN"}

    ema50 = _ema(closes, 50)
    ema200 = _ema(closes, 200) if len(closes) >= 200 else _ema(closes, len(closes))
    price = closes[-1]
    atr_pct = _atr_pct(closes)

    # ADX proxy — measure trend strength via EMA separation
    ema_sep = abs(ema50 - ema200) / price * 100 if price > 0 else 0

    # Regime detection
    if ema_sep > 2.0 and atr_pct > 1.0:
        regime = "TRENDING"
    elif ema_sep < 0.5:
        regime = "RANGING"
    elif atr_pct > 2.5:
        regime = "VOLATILE"
    else:
        regime = "TRANSITIONAL"

    # Direction from structure
    if ema50 > ema200 and price > ema50:
        direction = "BUY"
        confidence = min(100, 40 + ema_sep * 20)
    elif ema50 < ema200 and price < ema50:
        direction = "SELL"
        confidence = min(100, 40 + ema_sep * 20)
    else:
        direction = "NEUTRAL"
        confidence = 20

    # Recent highs/lows for structure breaks
    recent = closes[-20:] if len(closes) >= 20 else closes
    recent_high = max(recent)
    recent_low = min(recent)
    bos_bull = price > recent_high * 0.999 and len(closes) >= 2 and closes[-1] > closes[-2]
    bos_bear = price < recent_low * 1.001 and len(closes) >= 2 and closes[-1] < closes[-2]

    if bos_bull:
        direction = "BUY"
        confidence = min(100, confidence + 20)
    elif bos_bear:
        direction = "SELL"
        confidence = min(100, confidence + 20)

    return {
        "direction": direction,
        "confidence": round(confidence, 1),
        "regime": regime,
        "ema_separation": round(ema_sep, 2),
        "bos_bull": bos_bull,
        "bos_bear": bos_bear,
        "recent_high": round(recent_high, 6),
        "recent_low": round(recent_low, 6),
    }


# ================================================================== #
#  LAYER 3: SMART MONEY CONCEPTS (professional package)
# ================================================================== #

def _layer_smart_money(closes: list[float], direction: str) -> dict:
    """Layer 3: SMC analysis using professional smartmoneyconcepts package."""
    result = {"direction": "NEUTRAL", "confidence": 0, "smc_data": {}}

    # Try professional package first
    try:
        from .pro_smc import pro_smc_analysis, liquidity_sweep_entry
        analysis = pro_smc_analysis(closes, direction)
        if analysis:
            entry = liquidity_sweep_entry(closes, direction)
            if entry:
                result["direction"] = direction
                result["confidence"] = min(100, 50 + entry.get("strength_boost", 10) * 3)
                result["smc_data"] = {**analysis, "entry": entry}
            elif analysis.get("structure_event", "NONE") != "NONE":
                result["direction"] = direction
                result["confidence"] = 30
                result["smc_data"] = analysis
            return result
    except Exception:
        pass

    # Fallback to hand-rolled SMC
    try:
        from .smart_money_engine import analyze_all
        smc = analyze_all(closes, direction)
        structure = smc.get("structure", {})
        ob = smc.get("order_block", {})
        pd_zone = smc.get("premium_discount", {})
        sweep = smc.get("liquidity_sweep", {})
        ote = smc.get("ote", {})

        conf = 0
        if structure.get("event") in ("BOS",):
            conf += 25
        if structure.get("event", "").startswith("CHoCH"):
            conf += 30
        if ob.get("bull_ob") or ob.get("bear_ob"):
            conf += 15
        if sweep.get("sweep"):
            conf += 30
        if ote.get("active"):
            conf += 20

        result["direction"] = direction if conf > 20 else "NEUTRAL"
        result["confidence"] = min(100, conf)
        result["smc_data"] = smc
    except Exception:
        pass

    return result


# ================================================================== #
#  LAYER 4: FUNDAMENTALS / SENTIMENT
# ================================================================== #

def _layer_fundamentals(symbol: str, kind: str, direction: str) -> dict:
    """Layer 4: Fundamentals and sentiment."""
    result = {"direction": "NEUTRAL", "confidence": 0}
    try:
        from .fundamentals import bias
        fb = bias(symbol, kind, direction == "BUY")
        if fb > 0:
            result["direction"] = direction
            result["confidence"] = min(100, abs(fb) * 50)
        elif fb < 0:
            result["direction"] = "SELL" if direction == "BUY" else "BUY"
            result["confidence"] = min(50, abs(fb) * 30)
    except Exception:
        pass
    return result


# ================================================================== #
#  LAYER 5: ML PREDICTION
# ================================================================== #

def _layer_ml(closes: list[float]) -> dict:
    """Layer 5: XGBoost ML prediction."""
    result = {"direction": "NEUTRAL", "confidence": 0, "probability": 0.5}
    try:
        from .ml_model import ml_model, extract_features, HORIZON_DEFAULT
        feats = extract_features(closes, HORIZON_DEFAULT)
        if feats:
            prob = ml_model.predict_proba(feats)
            if prob is not None:
                result["probability"] = round(prob, 3)
                if prob >= 0.58:
                    result["direction"] = "BUY"
                    result["confidence"] = min(100, (prob - 0.5) * 200)
                elif prob <= 0.42:
                    result["direction"] = "SELL"
                    result["confidence"] = min(100, (0.5 - prob) * 200)
    except Exception:
        pass
    return result


# ================================================================== #
#  LAYER 6: ADVANCED — RSI divergence (reversal timing) + Fibonacci  #
#  golden-zone entry refinement. Ported from V1 with a fixed window  #
#  (V1 split the full array — useless at scale). Toggleable so the   #
#  edge can be measured before/after on real data.                   #
# ================================================================== #
ADVANCED_LAYER_ENABLED: bool = True   # compute divergence/fib for display
ADVANCED_VOTE_ENABLED: bool = False   # OFF: backtest proved voting HURTS win rate
                                       # (51.0%->50.8%, +46R->+39R over 6,200 trades).
                                       # Kept as display-only indicators instead.


def _detect_divergence(closes: list[float]) -> str:
    """RSI divergence on the RECENT window (last 50 bars), not the whole series.
      Bullish: price LOWER low while RSI HIGHER low (down-move exhausting -> buy)
      Bearish: price HIGHER high while RSI LOWER high (up-move exhausting -> sell)
    Returns 'BULLISH' | 'BEARISH' | ''."""
    if len(closes) < 50:
        return ""
    win = closes[-50:]
    mid = len(win) // 2
    first, second = win[:mid], win[mid:]
    p_lo1, p_lo2 = min(first), min(second)
    p_hi1, p_hi2 = max(first), max(second)
    r1, r2 = _rsi(first), _rsi(second)
    if p_lo2 < p_lo1 and r2 > r1:
        return "BULLISH"
    if p_hi2 > p_hi1 and r2 < r1:
        return "BEARISH"
    return ""


def _fibonacci_zone(closes: list[float], direction: str) -> dict:
    """Is price sitting in the optimal Fibonacci entry zone (0.45–0.70 retracement
    of the recent ~50-bar swing)? That deep-pullback zone is where pro entries
    happen (OTE / golden ratio). Returns {at_zone, retracement}."""
    if len(closes) < 50:
        return {"at_zone": False}
    win = closes[-50:]
    swing_high, swing_low = max(win), min(win)
    diff = swing_high - swing_low
    if diff <= 0:
        return {"at_zone": False}
    price = closes[-1]
    # retracement depth from the move's extreme (0=fresh extreme, 1=full retrace)
    retr = (swing_high - price) / diff if direction == "BUY" else (price - swing_low) / diff
    return {"at_zone": 0.45 <= retr <= 0.70, "retracement": round(retr, 2),
            "swing_high": swing_high, "swing_low": swing_low}


def _layer_advanced(closes: list[float], direction: str) -> dict:
    """Layer 6: reversal-timing + optimal-entry METADATA.
    Divergence + Fibonacci are ALWAYS computed and returned for dashboard display
    (manual-trader intel). They only VOTE on the confluence score when
    ADVANCED_VOTE_ENABLED is True — which is OFF by default, because a 6,200-trade
    backtest proved letting them vote lowered the win rate (trend vs reversal
    conflict). So this layer is display-only unless explicitly enabled."""
    result = {"direction": "NEUTRAL", "confidence": 0,
              "divergence": "", "fib_zone": False}
    if direction == "NEUTRAL" or not ADVANCED_LAYER_ENABLED:
        return result
    div = _detect_divergence(closes)
    result["divergence"] = div
    fib = _fibonacci_zone(closes, direction)
    result["fib_zone"] = bool(fib.get("at_zone"))
    if not ADVANCED_VOTE_ENABLED:
        return result                       # display-only — no confluence vote
    conf = 0
    if (direction == "BUY" and div == "BULLISH") or (direction == "SELL" and div == "BEARISH"):
        conf += 40                          # momentum-exhaustion entry trigger
    if fib.get("at_zone"):
        conf += 35                          # deep-pullback optimal entry
    if conf > 0:
        result["direction"] = direction
        result["confidence"] = min(100, conf)
    return result


# ================================================================== #
#  ADAPTIVE PARAMETERS (per asset class)
# ================================================================== #

# Per-pair parameter overrides (verified on real 60-day data).
# GBP/USD needs 3-layer alignment — at 2 layers it's breakeven (PF 0.99); at 3
# it flips to PF 1.16 / WR 54.1% (+34.6R). Other losers (EUR/USD, USD/JPY,
# AUD/USD) resist every config tested, so they stay display-only.
_PER_PAIR_PARAMS: dict[str, dict] = {
    "GBP/USD": {"min_layers": 3},
}


def _get_params(kind: str, symbol: str = "") -> dict:
    """Adaptive parameters per asset class — OPTIMIZED from 6-month real-data backtest.
    R:R targets set to the PROFITABLE zones (1:1 has 51% WR, 1:2 has 35% WR — both profitable).
    Per-pair overrides (_PER_PAIR_PARAMS) rescue specific pairs (e.g. GBP/USD)."""
    if kind == "crypto":
        base = {
            "sl_atr_mult": 2.5,
            "tp_atr_mult": 2.5,   # 1:1 R:R — backtest proven 51% WR profitable
            "min_confidence": 55,
            "min_layers": 2,
            "volatility_cap": 8.0,
        }
    elif kind == "metal":
        base = {
            "sl_atr_mult": 2.0,
            "tp_atr_mult": 2.0,   # 1:1 R:R for metals
            "min_confidence": 50,
            "min_layers": 2,
            "volatility_cap": 5.0,
        }
    elif kind == "stock":
        base = {
            "sl_atr_mult": 2.0,
            "tp_atr_mult": 2.0,   # 1:1 R:R for stocks
            "min_confidence": 50,
            "min_layers": 2,
            "volatility_cap": 6.0,  # stocks can be more volatile
        }
    else:  # forex
        base = {
            "sl_atr_mult": 1.8,
            "tp_atr_mult": 1.8,
            "min_confidence": 50,
            "min_layers": 2,
            "volatility_cap": 3.0,
        }
    if symbol and symbol in _PER_PAIR_PARAMS:
        base = {**base, **_PER_PAIR_PARAMS[symbol]}
    return base


# ================================================================== #
#  MAIN ENGINE: BUILD SIGNAL V2
# ================================================================== #

def build_signal_v2(quote: dict[str, Any]) -> dict[str, Any]:
    """THE PROFESSIONAL SIGNAL ENGINE — 5-layer confluence system.

    Takes a quote dict with: symbol, kind, price, pip, candles (close series).
    Returns a unified signal with direction, confidence, entry, SL, TP, and
    all layer breakdowns for transparency.

    This is NOT a patch on the old engine — it's a complete rebuild with
    adaptive parameters per asset class and 5 independent analysis layers.
    """
    closes = [c for c in quote.get("candles", []) if c]
    symbol = quote.get("symbol", "?")
    kind = quote.get("kind", "forex")
    price = quote.get("price") or (closes[-1] if closes else 0)
    pip = quote.get("pip", 0.0001)

    if len(closes) < 50:
        return _empty_signal(symbol, kind, price, "insufficient data")

    params = _get_params(kind, symbol)

    # ---- Market-open detection + per-pair decimal precision ----
    # Crypto is 24/7; forex/metals CLOSE on weekends and reopen Sunday 22:00 UTC.
    # When closed, the pair is flagged frozen (entries/SL/TP held at last values).
    try:
        from .market_sessions import market_status as _ms_fn
        _fx_open = _ms_fn().get("forex_open", True)
    except Exception:
        _fx_open = True
    _market_open = True if kind == "crypto" else _fx_open
    if kind == "stock":
        from datetime import datetime as _dt2, timezone as _tz2
        # BUG FIX (v119): was `_dt2.now(_tz2)` — passing the timezone CLASS
        # instead of timezone.utc raised TypeError on EVERY stock signal,
        # which crashed build_all_v2 and silently dropped the WHOLE platform
        # to the V1 fallback engine. This one character broke V2+MR for all
        # 20 instruments since stocks were added.
        _now2 = _dt2.now(_tz2.utc)
        _market_open = _now2.weekday() < 5 and 13 <= _now2.hour < 21  # US market ~9:30AM-4PM ET
    try:
        from .signal_engine import DECIMAL_PLACES as _DP
    except Exception:
        _DP = {}
    _dp = _DP.get(symbol, 6)

    # ---- Run all layers ----
    tech = _layer_technical(closes)
    structure = _layer_structure(closes)
    smc = _layer_smart_money(closes, tech["direction"])
    fund = _layer_fundamentals(symbol, kind, tech["direction"])
    ml = _layer_ml(closes)
    advanced = _layer_advanced(closes, tech["direction"])

    # ---- CONFLUENCE SCORING ----
    # Weighted vote: each layer contributes its direction weighted by confidence
    layer_weights = {
        "technical": 1.0,    # base indicators
        "structure": 1.5,    # market regime (heavier — context matters)
        "smc": 1.3,          # smart money (institutional edge)
        "fundamentals": 0.7, # sentiment (supporting)
        "ml": 1.0,           # ML prediction
        "advanced": 1.1,     # RSI divergence + Fibonacci entry timing
    }
    layers = {
        "technical": tech,
        "structure": structure,
        "smc": smc,
        "fundamentals": fund,
        "ml": ml,
        "advanced": advanced,
    }

    buy_power = 0.0
    sell_power = 0.0
    aligned_layers = 0
    total_layers = 0

    for name, layer in layers.items():
        d = layer.get("direction", "NEUTRAL")
        c = layer.get("confidence", 0)
        w = layer_weights.get(name, 1.0)
        if d == "NEUTRAL" or c < 5:
            continue
        total_layers += 1
        weighted = (c / 100) * w
        if d == "BUY":
            buy_power += weighted
        elif d == "SELL":
            sell_power += weighted

    # ---- DIRECTION DECISION ----
    total_power = buy_power + sell_power
    if total_power < 0.5:
        direction = "NEUTRAL"
        confidence = 0
    elif buy_power > sell_power:
        direction = "BUY"
        confidence = round((buy_power / total_power) * 100, 1) if total_power > 0 else 0
        aligned_layers = sum(1 for l in layers.values() if l.get("direction") == "BUY" and l.get("confidence", 0) > 5)
    else:
        direction = "SELL"
        confidence = round((sell_power / total_power) * 100, 1) if total_power > 0 else 0
        aligned_layers = sum(1 for l in layers.values() if l.get("direction") == "SELL" and l.get("confidence", 0) > 5)

    # ---- CONFIDENCE THRESHOLD (adaptive) ----
    if confidence < params["min_confidence"]:
        direction = "NEUTRAL"

    # ---- MINIMUM LAYER ALIGNMENT (quality gate) ----
    min_layers = params.get("min_layers", 2)
    if direction != "NEUTRAL" and aligned_layers < min_layers:
        direction = "NEUTRAL"

    # ---- VOLATILITY CHECK ----
    atr_pct = tech.get("atr_pct", 1.0)
    if atr_pct > params["volatility_cap"]:
        direction = "NEUTRAL"  # too volatile — skip

    # ---- ENTRY / SL / TP (1:1 R:R — proven 51% WR on 6-month real data) ----
    atr = tech.get("atr", price * 0.005)
    # 1R = SL distance (ATR-based, minimum 0.3% of price for protection).
    sl_dist = max(atr * params["sl_atr_mult"], price * 0.003)

    # TP ladder, all built as clean multiples of 1R so levels never duplicate:
    #   TP1 = 1R  -> the bot's CLOSE point (banks the win at the proven 51% WR).
    #   TP2 = 2R  -> optional manual target (Exness/MT4 traders who hold longer).
    #   TP3 = 3R  -> optional runner.
    if direction == "BUY":
        entry = price
        sl = entry - sl_dist
        tp1 = entry + sl_dist        # 1R — primary take profit (bot closes here)
        tp2 = entry + sl_dist * 2    # 2R — manual primary target
        tp3 = entry + sl_dist * 3    # 3R — manual runner
    elif direction == "SELL":
        entry = price
        sl = entry + sl_dist
        tp1 = entry - sl_dist        # 1R
        tp2 = entry - sl_dist * 2    # 2R
        tp3 = entry - sl_dist * 3    # 3R
    else:
        entry, sl, tp1, tp2, tp3 = price, None, None, None, None

    # ---- STRENGTH SCORE (0-100, unified) ----
    # Map confidence + aligned layers to strength
    strength = min(99, round(confidence * 0.6 + aligned_layers * 8 + total_power * 5, 1))

    # ---- PULLBACK ENTRY — tight gap for fast fills ----
    # Forex: max 8 pips from market (fills in minutes)
    # Metals: max $0.50 / Crypto: max $100
    PULLBACK_PAIRS = {"GBP/USD", "XAG/USD", "USD/CHF", "BTC/USD"}
    if symbol in PULLBACK_PAIRS and direction != "NEUTRAL" and sl:
        _pb_frac = 0.33
        _pb_max = 8 * 0.0001 if kind == "forex" else (0.50 if kind == "metal" else (100.0 if kind == "crypto" else 0))
        _pb_dist = sl_dist * _pb_frac
        if _pb_max > 0 and _pb_dist > _pb_max:
            _pb_dist = _pb_max
        pb_entry = (entry - _pb_dist) if direction == "BUY" else (entry + _pb_dist)
        pb_rr = round(abs(tp1 - pb_entry) / abs(pb_entry - sl), 1) if abs(pb_entry - sl) > 0 else 1.0
        entry_mode = "pullback"
    else:
        pb_entry = None
        pb_rr = None
        entry_mode = "market"

    # ---- GRADE (A+/A/B/C) ----
    if strength >= 75 and aligned_layers >= 4:
        grade = "A+"
    elif strength >= 60 and aligned_layers >= 3:
        grade = "A"
    elif strength >= 45:
        grade = "B"
    else:
        grade = "C"

    return {
        "symbol": symbol,
        "kind": kind,
        "price": price,
        "direction": direction,
        "strength": strength,
        "grade": grade,
        "confidence": confidence,
        "aligned_layers": aligned_layers,
        "total_layers_active": total_layers,
        "buy_power": round(buy_power, 2),
        "sell_power": round(sell_power, 2),
        "entry": round(entry, _dp) if entry else None,
        "stop_loss": round(sl, _dp) if sl else None,
        "tp1": round(tp1, _dp) if tp1 else None,
        "tp2": round(tp2, _dp) if tp2 else None,
        "tp3": round(tp3, _dp) if tp3 else None,
        "take_profit": round(tp1, _dp) if tp1 else None,   # bot closes at the 1R target
        "risk_reward": "1:1",
        "decimals": _dp,
        "pullback_entry": round(pb_entry, _dp) if pb_entry else None,
        "pullback_rr": pb_rr,
        "entry_mode": entry_mode,
        "atr": round(atr, 6),
        "atr_pct": atr_pct,
        "regime": structure.get("regime", "UNKNOWN"),
        "rsi": tech.get("rsi", 50),
        "rsi_state": ("OVERBOUGHT" if tech.get("rsi", 50) >= 70 else
                      "OVERSOLD" if tech.get("rsi", 50) <= 30 else "NEUTRAL"),
        "ema_stack": tech.get("ema_stack", "mixed"),
        "pattern": tech.get("pattern", "NONE"),
        "macd_hist": round(tech.get("macd_line", 0) - tech.get("macd_signal", 0), 6) if "macd_line" in tech else 0,
        "smc_entry": smc.get("smc_data", {}).get("entry", {}).get("entry_type", "trend") if isinstance(smc.get("smc_data"), dict) else "trend",
        "smc_structure": smc.get("smc_data", {}).get("structure_event", "NONE") if isinstance(smc.get("smc_data"), dict) else "NONE",
        "smc_pd_position": 50,
        "trend_regime": structure.get("regime", "UNKNOWN"),
        "fundamental_bias": round(fund.get("confidence", 0) * (1 if fund.get("direction") == direction else -1) / 100, 2),
        "ml_probability": ml.get("probability", 0.5),
        "ml_direction": ml.get("direction", "NEUTRAL"),
        "layers": {
            "technical": {"dir": tech["direction"], "conf": tech["confidence"]},
            "structure": {"dir": structure["direction"], "conf": structure["confidence"]},
            "smc": {"dir": smc["direction"], "conf": smc["confidence"]},
            "fundamentals": {"dir": fund["direction"], "conf": fund["confidence"]},
            "ml": {"dir": ml["direction"], "conf": ml["confidence"]},
            "advanced": {"dir": advanced["direction"], "conf": advanced["confidence"]},
        },
        "divergence": advanced.get("divergence", ""),
        "divergence_aligned": advanced.get("divergence") in ("BULLISH", "BEARISH") and tech["direction"] != "NEUTRAL",
        "fib_zone": advanced.get("fib_zone", False),
        "live": quote.get("live", False),
        "degraded": quote.get("degraded", False),
        "provider": quote.get("provider"),
        "ts": quote.get("ts"),
        "strong": direction != "NEUTRAL" and strength >= 45,
        "tradable": direction != "NEUTRAL",
        "auto_trade_blocked": False,
        "extreme_warning": "",
        "market_open": _market_open,
        "entries_frozen": not _market_open,
        "fundamental_bias_val": 0,
        "ai": {"enabled": ml.get("probability") is not None, "p_up": ml.get("probability"),
               "confidence": round(abs(ml.get("probability", 0.5) - 0.5) * 200, 1),
               "agrees_with_trend": ml.get("direction") == direction},
    }


def _empty_signal(symbol: str, kind: str, price: float, reason: str) -> dict:
    """Return a NEUTRAL signal when data is insufficient."""
    return {
        "symbol": symbol, "kind": kind, "price": price, "direction": "NEUTRAL",
        "strength": 0, "grade": "C", "confidence": 0, "entry": price,
        "stop_loss": None, "tp1": None, "tp2": None, "tp3": None,
        "take_profit": None, "rsi": 50, "strong": False, "tradable": False,
        "auto_trade_blocked": False, "extreme_warning": "",
        "trend_regime": "UNKNOWN", "layers": {}, "live": False,
        "fundamental_bias": 0, "ml_probability": 0.5,
        "market_open": True, "fundamental_bias_val": 0,
        "divergence": "", "divergence_aligned": False,
        "ai": {"enabled": False, "p_up": None, "confidence": 0, "agrees_with_trend": False},
    }


# ================================================================== #
#  DEDICATED MEAN-REVERSION ENGINE (for choppy/ranging pairs)         #
#  Proven on real 60-day 15-min data: USD/JPY PF 1.51/+18R,           #
#  AUD/USD PF 1.19/+9R. Opposite of the trend engine, so it can never #
#  affect the proven trend pairs (USD/CAD, XAG, USD/CHF, GBP/USD).    #
# ================================================================== #
MR_PAIRS = {"USD/JPY", "AUD/USD"}
MR_RSI_BUY = 32      # oversold -> buy the snap-back
MR_RSI_SELL = 68     # overbought -> sell the snap-back
MR_ATR_MULT = 1.6    # 1:1 R:R, SL/TP at 1.6xATR


def mean_reversion_signal(quote: dict[str, Any]) -> dict[str, Any]:
    """Dedicated MEAN-REVERSION engine for choppy/ranging pairs (USD/JPY, AUD/USD).
    Fades RSI + Bollinger extremes, targets the return to the mean (1:1 R:R).
    Returns a V2-compatible signal dict so cards / closure / dashboard all work."""
    closes = [c for c in quote.get("candles", []) if c]
    symbol = quote.get("symbol", "?")
    kind = quote.get("kind", "forex")
    price = quote.get("price") or (closes[-1] if closes else 0)
    if len(closes) < 50:
        return _empty_signal(symbol, kind, price, "insufficient data")
    try:
        from .market_sessions import market_status as _ms_fn
        _market_open = True if kind == "crypto" else _ms_fn().get("forex_open", True)
    except Exception:
        _market_open = True
    try:
        from .signal_engine import DECIMAL_PLACES as _DP
    except Exception:
        _DP = {}
    _dp = _DP.get(symbol, 6)

    rsi_v = _rsi(closes)
    bb = _bollinger(closes)
    atr = _atr(closes)
    atr_pct = _atr_pct(closes)
    regime = _layer_structure(closes).get("regime", "RANGING")

    direction = "NEUTRAL"; stretch = 0.0
    if rsi_v < MR_RSI_BUY and price < bb["lower"]:
        direction = "BUY"; stretch = MR_RSI_BUY - rsi_v
    elif rsi_v > MR_RSI_SELL and price > bb["upper"]:
        direction = "SELL"; stretch = rsi_v - MR_RSI_SELL

    # ---- v125 EMA-200 TREND FILTER (owner-requested, backtested) ----
    # Only fade extremes IN the direction of the longer trend: BUY oversold
    # dips when price is above the EMA-200 baseline, SELL overbought pushes
    # when below it. 2-year net-of-cost test: AUD/USD 0.98 -> 1.90 (split
    # halves 1.74 / 1.56 — consistent), USD/JPY 0.66 -> 1.00 (rescued).
    # Togglable via MR_EMA_FILTER_ENABLED.
    try:
        from .config import get_settings as _gs
        if (direction != "NEUTRAL" and _gs().mr_ema_filter_enabled
                and len(closes) >= 50):
            _ep = 200 if len(closes) >= 200 else 50
            _e = _ema(closes, _ep)
            if (direction == "BUY" and price < _e) or (direction == "SELL" and price > _e):
                return _empty_signal(symbol, kind, price,
                                     "MR setup against EMA-200 trend — filtered")
    except Exception:
        pass

    # ---- v126 DAILY HTF CONFIRMATION (top-down model, backtested) ----
    # The signal must also agree with the DAILY trend: BUY only when the last
    # completed ECB daily close is above the daily EMA-20; SELL only below.
    # 2-year test on top of the EMA-200 filter: AUD/USD PF 1.90 -> 2.02 with
    # MORE consistent halves (1.83/1.75); USD/JPY 1.00 -> 1.15 (halves mixed).
    # Togglable via MR_HTF_FILTER_ENABLED.
    try:
        from .config import get_settings as _gs2
        _daily = [c for c in (quote.get("daily_closes") or []) if c]
        if (direction != "NEUTRAL" and _gs2().mr_htf_filter_enabled
                and len(_daily) >= 25):
            _de = _ema(_daily, 20)
            if (direction == "BUY" and _daily[-1] < _de) or (direction == "SELL" and _daily[-1] > _de):
                return _empty_signal(symbol, kind, price,
                                     "MR setup against the daily EMA-20 trend — HTF filtered")
    except Exception:
        pass

    sl_dist = max(atr * MR_ATR_MULT, price * 0.003)
    if direction == "BUY":
        entry, sl = price, price - sl_dist
        tp1, tp2, tp3 = entry + sl_dist, entry + sl_dist * 2, entry + sl_dist * 3
    elif direction == "SELL":
        entry, sl = price, price + sl_dist
        tp1, tp2, tp3 = entry - sl_dist, entry - sl_dist * 2, entry - sl_dist * 3
    else:
        entry, sl = price, None
        tp1 = tp2 = tp3 = None

    strength = min(99, round(50 + stretch * 2.5, 1)) if direction != "NEUTRAL" else 0
    grade = "A+" if strength >= 75 else "A" if strength >= 60 else "B" if strength >= 45 else "C"

    return {
        "symbol": symbol, "kind": kind, "price": price,
        "direction": direction, "strength": strength, "grade": grade,
        "confidence": strength, "strategy": "mean_reversion",
        "aligned_layers": 1 if direction != "NEUTRAL" else 0,
        "entry": round(entry, _dp) if entry else None,
        "stop_loss": round(sl, _dp) if sl else None,
        "tp1": round(tp1, _dp) if tp1 else None,
        "tp2": round(tp2, _dp) if tp2 else None,
        "tp3": round(tp3, _dp) if tp3 else None,
        "take_profit": round(tp1, _dp) if tp1 else None,
        "risk_reward": "1:1", "decimals": _dp,
        "pullback_entry": None, "pullback_rr": None, "entry_mode": "market",
        "atr": round(atr, 6), "atr_pct": atr_pct,
        "regime": regime, "trend_regime": regime,
        "rsi": round(rsi_v, 1),
        "rsi_state": "OVERSOLD" if rsi_v <= 30 else "OVERBOUGHT" if rsi_v >= 70 else "NEUTRAL",
        "layers": {"mean_reversion": {"dir": direction, "conf": strength}},
        "divergence": "", "divergence_aligned": False, "fib_zone": False,
        "smc_entry": "trend", "smc_structure": "NONE", "smc_pd_position": 50,
        "macd_hist": 0, "pattern": "NONE", "ema_stack": "mixed",
        "fundamental_bias": 0, "fundamental_bias_val": 0,
        "ml_probability": 0.5, "ml_direction": "NEUTRAL",
        "live": quote.get("live", False), "provider": quote.get("provider"), "ts": quote.get("ts"),
        "strong": direction != "NEUTRAL" and strength >= 45, "tradable": direction != "NEUTRAL",
        "auto_trade_blocked": False, "extreme_warning": "",
        "market_open": _market_open, "entries_frozen": not _market_open,
        "ai": {"enabled": False, "p_up": None, "confidence": 0, "agrees_with_trend": False},
    }


def gold_d1_signal(quote: dict[str, Any]) -> dict[str, Any]:
    """GOLD D1 DIP-BUYER (v131) — the first strategy to EARN gold a place on
    the Focus tab (researched, then 20-year backtested, robustness-verified).

    Entry (long-only, ~1-2 signals/month):
      - RSI(2) on DAILY closes < 10        (deep 2-day dip)
      - close > 200-day average            (only buy dips in the long-term
                                            uptrend — sits out bear markets)
      - DXY regime filter (owner-requested): only when the Dollar Index is
        BELOW its own 200-day average (weak-dollar regime). Measured inverse
        gold/dollar daily correlation: -0.38 over 20y; the filter lifts
        backtest PF 1.21 -> 1.30 (halves 1.09/1.38 -> 1.57/1.05).

    Exit: price recovers to the 5-day average (TP1 = current SMA5; the
    backtested exit is a close above SMA5 — TP1 slightly conservative).
    Disaster SL: 5% (backtest ran stopless; this bounds tail risk).
    20y: 336 trades, 68.2% WR, net PF 1.21 after $0.30 spread + $0.20/oz/night
    swap estimate; with DXY filter: PF 1.30, 207 trades.
    """
    symbol = quote.get("symbol", "XAU/USD")
    kind = "metal"
    daily = [c for c in (quote.get("gold_daily") or []) if c]
    dxy = [c for c in (quote.get("dxy_daily") or []) if c]
    price = quote.get("price") or (daily[-1] if daily else 0.0)
    if len(daily) < 210:
        return _empty_signal(symbol, kind, price, "insufficient D1 data")

    try:
        from .config import get_settings as _gs
        _cfg = _gs()
    except Exception:
        _cfg = None

    c = daily[-1]
    sma200 = sum(daily[-200:]) / 200
    sma5 = sum(daily[-5:]) / 5
    rsi2 = _rsi(daily, 2)

    # --- DXY regime (weak dollar = gold tailwind) ---
    dxy_regime = "unknown"
    dxy_ok = True
    if len(dxy) >= 200:
        d_sma200 = sum(dxy[-200:]) / 200
        dxy_regime = "weak" if dxy[-1] < d_sma200 else "strong"
        if _cfg is not None and getattr(_cfg, "gold_d1_dxy_filter", True):
            dxy_ok = (dxy_regime == "weak")

    dip = rsi2 < 10
    uptrend = c > sma200
    blocked_by = None
    if dip and not uptrend:
        blocked_by = "trend"        # deep dip but gold is BELOW its 200-day avg
    elif dip and uptrend and not dxy_ok:
        blocked_by = "dxy"          # setup valid but the dollar regime blocks it

    direction = "BUY" if (dip and uptrend and dxy_ok) else "NEUTRAL"

    # market hours (metals follow the FX week)
    try:
        from .market_sessions import market_status as _ms_fn
        _market_open = _ms_fn().get("forex_open", True)
    except Exception:
        _market_open = True

    if direction == "NEUTRAL":
        base = _empty_signal(symbol, kind, price, "no D1 dip-buy setup")
    else:
        entry = price
        sl = round(entry * 0.95, 2)          # disaster stop 5%
        tp1 = round(sma5, 2)                 # recovery to the 5-day average
        tp2 = round(sma5 + (sma5 - entry) * 0.5, 2)
        tp3 = round(entry * 1.06, 2)
        strength = min(95.0, 55.0 + (10.0 - rsi2) * 4.0)
        grade = "A+" if (rsi2 < 5 and dxy_regime == "weak") else "A"
        base = {
            "symbol": symbol, "kind": kind, "price": price,
            "direction": direction, "strength": round(strength, 1),
            "grade": grade, "confidence": round(strength, 1),
            "strategy": "gold_d1",
            "aligned_layers": 3 if grade == "A+" else 2,
            "entry": round(entry, 2), "stop_loss": sl,
            "tp1": tp1, "tp2": tp2, "tp3": tp3,
            "take_profit": tp1,
            "risk_reward": f"1:{round(abs(tp1 - entry) / abs(entry - sl), 2)}",
            "decimals": 2, "atr": round(abs(sma5 - entry), 2),
            "atr_pct": round(abs(sma5 - entry) / entry * 100, 2),
            "regime": "GOLD D1 DIP-BUY", "trend_regime": "BULLISH" if uptrend else "BEARISH",
            "rsi": round(rsi2, 1), "rsi_state": "OVERSOLD" if rsi2 < 10 else "NEUTRAL",
            "layers": {"gold_d1": {"dir": direction, "conf": strength}},
            "divergence": "", "divergence_aligned": False, "fib_zone": False,
            "smc_entry": "trend", "smc_structure": "NONE", "smc_pd_position": 50,
            "macd_hist": 0, "pattern": "NONE", "ema_stack": "bullish" if uptrend else "bearish",
            "fundamental_bias_val": 0, "ml_probability": 0.5, "ml_direction": "NEUTRAL",
            "live": True, "provider": quote.get("provider"),
            "strong": True, "tradable": True,
            "auto_trade_blocked": False, "extreme_warning": "",
            "market_open": _market_open, "entries_frozen": not _market_open,
            "entry_mode": "market",
            "exit_note": "D1 strategy: exit when gold closes above its 5-day average (TP1 approximates it). Holds run days — swap applies.",
            "ai": {"enabled": False, "p_up": None, "confidence": 0, "agrees_with_trend": False},
        }
    # extra diagnostic fields (both states — strategy/rsi are stamped in ALL
    # states so the Focus endpoint's D1 zone logic works while waiting too)
    base.update({
        "strategy": "gold_d1",
        "rsi": round(rsi2, 1),
        "dxy_regime": dxy_regime,
        "dip_depth": round(rsi2, 1),
        "blocked_by": blocked_by,
        "d1_sma5": round(sma5, 2),
        "d1_sma200": round(sma200, 2),
    })
    return base


def gold_4h_smc_signal(quote):
    """GOLD 4H SMC BULLISH (v135) — sweep->BOS->FVG, long-only.
    2y backtest: 25 tr, 68% WR, PF 1.52 (halves 1.74/1.38). No shorts."""
    h1 = [c for c in (quote.get("candles") or []) if c]
    if len(h1) < 80:
        return None
    bars4 = []
    for i in range(0, len(h1) - 3, 4):
        chunk = h1[i:i+4]
        if chunk:
            bars4.append({"h": max(chunk), "l": min(chunk), "c": chunk[-1]})
    if len(bars4) < 20:
        return None
    recent = bars4[-15:]
    price = quote.get("price") or h1[-1]
    if price <= 0:
        return None
    # swing lows
    swing_lows = []
    for i in range(2, len(recent) - 2):
        if (recent[i]["l"] < recent[i-1]["l"] and recent[i]["l"] < recent[i-2]["l"]
                and recent[i]["l"] < recent[i+1]["l"] and recent[i]["l"] < recent[i+2]["l"]):
            swing_lows.append({"idx": i, "low": recent[i]["l"]})
    if not swing_lows:
        return None
    # sweep
    sl_ref = swing_lows[-1]
    sweep_low, sweep_idx = None, None
    for j in range(sl_ref["idx"] + 1, len(recent)):
        if recent[j]["l"] < sl_ref["low"]:
            sweep_low = recent[j]["l"]; sweep_idx = j; break
    if sweep_low is None:
        return None
    # BOS
    pre_sweep_high = max(b["h"] for b in recent[:sweep_idx])
    bos_idx = None
    for j in range(sweep_idx + 1, len(recent)):
        if recent[j]["c"] > pre_sweep_high:
            bos_idx = j; break
    if bos_idx is None:
        return None
    # FVG
    fvg_top, fvg_bottom = None, None
    for i in range(max(sweep_idx, 2), min(bos_idx + 1, len(recent))):
        if i >= 2 and recent[i]["l"] > recent[i - 2]["h"]:
            fvg_top = recent[i]["l"]; fvg_bottom = recent[i - 2]["h"]; break
    if fvg_top is None or fvg_top <= fvg_bottom:
        return None
    # price in/near FVG?
    fvg_range = fvg_top - fvg_bottom
    in_zone = fvg_bottom <= price <= fvg_top
    near_zone = abs(price - fvg_top) < fvg_range * 0.6
    if not (in_zone or near_zone):
        return None
    sl = sweep_low; tp = pre_sweep_high; entry = price
    risk = entry - sl
    if risk <= 0:
        return None
    rr = (tp - entry) / risk
    try:
        from .market_sessions import market_status as _ms_fn
        _open = _ms_fn().get("forex_open", True)
    except Exception:
        _open = True
    strength = min(88.0, 52.0 + rr * 18.0)
    grade = "A+" if rr >= 1.0 else "A" if rr >= 0.6 else "B"
    return {
        "symbol": "XAU/USD", "kind": "metal", "price": price,
        "direction": "BUY", "strength": round(strength, 1),
        "grade": grade, "confidence": round(strength, 1),
        "strategy": "gold_4h_smc", "aligned_layers": 3 if grade == "A+" else 2,
        "entry": round(entry, 2), "stop_loss": round(sl, 2),
        "tp1": round(tp, 2), "tp2": round(tp + (tp - entry) * 0.5, 2),
        "tp3": round(entry + risk * 2.0, 2), "take_profit": round(tp, 2),
        "risk_reward": f"1:{round(rr, 2)}", "decimals": 2,
        "rsi": round(_rsi(h1, 14), 1), "rsi_state": "NEUTRAL",
        "layers": {"gold_4h_smc": {"dir": "BUY", "conf": strength}},
        "regime": "4H SMC BULLISH SWEEP", "trend_regime": "BULLISH",
        "divergence": "", "divergence_aligned": False, "fib_zone": False,
        "smc_entry": "FVG", "smc_structure": "BOS_AFTER_SWEEP",
        "smc_pd_position": 50, "macd_hist": 0, "pattern": "FVG_RETRACE",
        "ema_stack": "bullish", "fundamental_bias_val": 0,
        "ml_probability": 0.5, "ml_direction": "NEUTRAL",
        "live": True, "provider": quote.get("provider"),
        "strong": True, "tradable": True,
        "auto_trade_blocked": False, "extreme_warning": "",
        "market_open": _open, "entries_frozen": not _open,
        "entry_mode": "market",
        "exit_note": "4H SMC: SL below sweep low, TP at pre-BOS high. Long-only.",
        "fvg_zone": f"${fvg_bottom:.2f}-${fvg_top:.2f}",
        "sweep_low": round(sweep_low, 2), "bos_level": round(pre_sweep_high, 2),
        "ai": {"enabled": False, "p_up": None, "confidence": 0, "agrees_with_trend": False},
    }


def build_all_v2(quotes: list[dict]) -> list[dict]:
    """Build V2 signals for all quotes. Mean-reversion pairs (USD/JPY, AUD/USD)
    use the dedicated MR engine; every other pair uses the V2 trend-confluence
    engine — so proven pairs are completely untouched."""
    out = []
    try:
        from .config import get_settings as _gs
        _gold_d1_on = _gs().gold_d1_enabled
    except Exception:
        _gold_d1_on = True
    for q in quotes:
        if q.get("symbol") in MR_PAIRS:
            out.append(mean_reversion_signal(q))
        elif q.get("symbol") == "XAU/USD" and _gold_d1_on:
            sig = gold_d1_signal(q)          # v131: D1 Dip-Buyer (slow)
            if sig.get("direction") == "NEUTRAL":
                smc = gold_4h_smc_signal(q)  # v135: 4H SMC (faster, long-only)
                if smc:
                    sig = smc
            out.append(sig)
        else:
            out.append(build_signal_v2(q))
    return out
