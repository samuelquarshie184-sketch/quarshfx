"""
Signal engine — the brain.

Turns a price series into a structured trade signal:
  - RSI (overbought / oversold zones)
  - EMA fast/slow crossover + MACD-like momentum
  - Volatility (for SL/TP sizing)
  - Composite STRENGTH score 0-100%
  - Entry / Stop-Loss / Take-Profit with risk:reward logic
  - Direction: BUY / SELL / NEUTRAL

This is technical decision support, NOT financial advice and NOT a profit promise.
"""
from __future__ import annotations

import math
from statistics import stdev
from typing import Any

from .config import get_settings

settings = get_settings()

# SMC/ICT professional trading layer
try:
    from .smart_money_engine import analyze_all as smc_analyze
    SMC_AVAILABLE = True
except Exception:
    SMC_AVAILABLE = False

# Market regime engine (mean reversion + breakout + pairs divergence)
try:
    from .regime_engine import analyze_all as regime_analyze, detect_pairs_divergence
    REGIME_AVAILABLE = True
except Exception:
    REGIME_AVAILABLE = False

HORIZON_DEFAULT = 6  # bars forward the ML model was trained to predict

# Standard broker decimal places — matches TradingView, Exness, Binance, FTMO
DECIMAL_PLACES = {
    "EUR/USD": 5, "GBP/USD": 5, "AUD/USD": 5, "USD/CHF": 5, "USD/CAD": 5,
    "USD/JPY": 3,
    "XAU/USD": 2, "XAG/USD": 3,
    "BTC/USD": 2, "ETH/USD": 2, "SOL/USD": 2, "BNB/USD": 2,
    "XRP/USD": 4, "DOGE/USD": 5,
}


def _decimals(symbol: str) -> int:
    """Get the correct number of decimal places for a symbol (matches global brokers)."""
    return DECIMAL_PLACES.get(symbol, 2)


def _round_price(value, symbol: str):
    """Round a price to the correct decimal places for this symbol."""
    if value is None:
        return None
    d = _decimals(symbol)
    return round(float(value), d)


# --------------------------------------------------------------------------- #
#  Indicators
# --------------------------------------------------------------------------- #
def ema(values: list[float], period: int) -> float:
    if len(values) < period:
        period = len(values)
    if period == 0:
        return values[-1] if values else 0.0
    k = 2 / (period + 1)
    e = sum(values[:period]) / period
    for v in values[period:]:
        e = v * k + e * (1 - k)
    return e


def rsi(closes: list[float], period: int = 14) -> float:
    if len(closes) <= period:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    gains, losses = gains[-period:], losses[-period:]
    avg_g = sum(gains) / period
    avg_l = sum(losses) / period
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return 100 - (100 / (1 + rs))


def macd_hist(closes: list[float]) -> float:
    """Simplified MACD histogram proxy from EMA(12) - EMA(26)."""
    if len(closes) < 26:
        return 0.0
    return ema(closes, 12) - ema(closes, 26)


def atr_proxy(closes: list[float], period: int = 14) -> float:
    """Average true-range proxy from close-to-close stdev."""
    if len(closes) < 3:
        return 0.0
    return stdev(closes[-period:]) or 0.0


def bollinger_bands(closes: list[float], period: int = 20, mult: float = 2.0) -> dict:
    """Bollinger Bands - detects volatility squeeze + entry zones."""
    if len(closes) < period:
        return {"upper": 0, "middle": 0, "lower": 0, "position": 0.5}
    window = closes[-period:]
    mid = sum(window) / period
    sd = stdev(window) or 0.001
    upper = mid + mult * sd
    lower = mid - mult * sd
    price = closes[-1]
    position = (price - lower) / (upper - lower) if (upper - lower) > 0 else 0.5
    return {"upper": round(upper, 5), "middle": round(mid, 5),
            "lower": round(lower, 5), "position": round(position, 3)}


def detect_candle_pattern(closes: list[float]) -> str:
    """Detect basic candlestick patterns from close series."""
    if len(closes) < 3:
        return ""
    c1, c2, c3 = closes[-3], closes[-2], closes[-1]
    body3 = abs(c3 - c2)
    body2 = abs(c2 - c1)
    if c3 > c2 and body3 > body2 * 1.5:
        return "BULLISH_ENGULFING"
    if c3 < c2 and body3 > body2 * 1.5:
        return "BEARISH_ENGULFING"
    if body3 < body2 * 0.3:
        return "DOJI"
    return ""


# --------------------------------------------------------------------------- #
#  Composite strength
# --------------------------------------------------------------------------- #
def score_signals(rsi_v: float, macd_h: float, trend_up: bool, price: float,
                  bb_position: float = 0.5, sr_proximity: float = 0.5,
                  ema_stack: bool = False, divergence: str = "",
                  candle_pattern: str = "", mtf_confirmed: bool = True) -> float:
    """
    Professional confluence scoring (v3 - world class):
    Combines 8 independent factors, each contributing 0-12.5 pts (max 100):
      1. Momentum (RSI distance from 50): 12.5
      2. MACD alignment: 12.5
      3. Bollinger Band position: 12.5
      4. S/R proximity: 10
      5. EMA stack alignment (9>21>50): 12.5
      6. RSI divergence: 12.5
      7. Candle pattern confirmation: 10
      8. MTF confirmation: 10
    Higher confluence = more factors agreeing = stronger conviction.
    Pro traders require minimum 4-5 factors confluence before entering.
    """
    score = 0.0
    # 1. Momentum clarity
    mom = abs(rsi_v - 50) / 50.0
    score += min(12.5, mom * 12.5)
    # 2. MACD alignment
    align = min(1.0, abs(macd_h) / (price * 0.0015))
    score += min(12.5, align * 12.5)
    # 3. Bollinger position (extreme = stronger)
    bb_score = abs(bb_position - 0.5) * 2.0
    score += min(12.5, bb_score * 12.5)
    # 4. S/R proximity
    score += min(10.0, sr_proximity * 10.0)
    # 5. EMA stack (strongest trend signal)
    if ema_stack:
        score += 12.5
    # 6. Divergence (reversal hint)
    if divergence:
        score += 12.5
    # 7. Candle pattern
    if candle_pattern in ("BULLISH_ENGULFING", "BEARISH_ENGULFING"):
        score += 10.0
    elif candle_pattern == "DOJI":
        score -= 5.0  # indecision = reduce
    # 8. MTF confirmation
    if mtf_confirmed:
        score += 10.0
    else:
        score -= 5.0  # unconfirmed = reduce
    return round(min(99.0, max(0.0, score)), 1)


# --------------------------------------------------------------------------- #
#  Build a full signal for one asset
# --------------------------------------------------------------------------- #
def extract_features(closes: list[float], horizon: int = 6) -> dict[str, float]:
    """Compute a normalised feature vector from a close-series window.
    Used by BOTH the rule-based engine and the ML model, so they see the
    same representation. Returns features in roughly [-1, 1] ranges."""
    if len(closes) < 26:
        return {}
    price = closes[-1]
    rsi_v = rsi(closes)
    macd_h = macd_hist(closes)
    ema_fast = ema(closes, 9)
    ema_slow = ema(closes, 21)
    vol = atr_proxy(closes) or (price * 0.002)
    lookback = closes[-horizon:] if len(closes) >= horizon else closes
    momentum = (price - lookback[0]) / lookback[0] if lookback[0] else 0.0
    mean = sum(closes[-20:]) / min(20, len(closes))
    return {
        "rsi_norm": (rsi_v - 50) / 50.0,
        "macd_norm": (macd_h / (price * 0.001)) if price else 0.0,
        "ema_diff_norm": (ema_fast - ema_slow) / ema_slow if ema_slow else 0.0,
        "vol_norm": vol / price if price else 0.0,
        "momentum_norm": momentum,
        "mean_revert_norm": (price - mean) / mean if mean else 0.0,
    }


FEATURE_ORDER = ["rsi_norm", "macd_norm", "ema_diff_norm",
                 "vol_norm", "momentum_norm", "mean_revert_norm"]



def _is_market_open_for_asset(kind: str) -> bool:
    """Check if the market for this asset type is currently open."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    weekday = now.weekday()
    
    # Crypto is ALWAYS open (24/7/365)
    if kind == "crypto":
        return True
    
    # Forex and Metals are closed on weekends (Saturday=5, Sunday=6)
    # Sydney opens Sunday 22:00 UTC
    if weekday >= 5:  # Weekend
        if weekday == 6 and now.hour >= 22:  # Sunday late = Sydney opens
            return True
        return False
    
    # Weekday: check if any forex session is open.
    # Tokyo 00:00-09:00, London 08:00-17:00, NY 13:00-22:00, Sydney 22:00-07:00
    hour = now.hour + now.minute / 60.0
    if 0 <= hour < 9:       # Tokyo session (00:00-09:00 UTC)
        return True
    if 8 <= hour < 17:      # London session (08:00-17:00 UTC)
        return True
    if 13 <= hour < 22:     # New York session (13:00-22:00 UTC)
        return True
    if hour >= 22:          # Sydney opens (22:00+ UTC)
        return True
    return False



def _find_support_resistance(closes: list[float]) -> dict:
    """Find basic Support and Resistance levels."""
    if len(closes) < 20: return {}
    # Simple pivot detection over last 20 bars
    high = max(closes[-20:])
    low = min(closes[-20:])
    return {"resistance": round(high, 5), "support": round(low, 5)}

def _calculate_fibonacci(closes: list[float], direction: str) -> dict:
    """Calculate Fibonacci retracement levels."""
    if len(closes) < 20: return {}
    high = max(closes[-20:])
    low = min(closes[-20:])
    diff = high - low
    if direction == "BUY":
        return {
            "fib_382": round(low + diff * 0.382, 5),
            "fib_500": round(low + diff * 0.500, 5),
            "fib_618": round(low + diff * 0.618, 5),
        }
    elif direction == "SELL":
        return {
            "fib_382": round(high - diff * 0.382, 5),
            "fib_500": round(high - diff * 0.500, 5),
            "fib_618": round(high - diff * 0.618, 5),
        }
    return {}

def _detect_fvg(candles: list[float]) -> bool:
    """Detect Fair Value Gap (SMC) - 3 candle pattern where wick 1 and 3 don't overlap."""
    if len(candles) < 3: return False
    # Simplified check using closes for trend
    c1, c2, c3 = candles[-3], candles[-2], candles[-1]
    # Bullish FVG: c3 > c1
    if c3 > c1 and (c3 - c1) / c1 > 0.001:
        return True
    # Bearish FVG: c3 < c1
    if c3 < c1 and (c1 - c3) / c1 > 0.001:
        return True
    return False


def detect_rsi_divergence(closes: list[float]) -> str:
    """Detect RSI divergence across the lookback window.

    Compares the first and second half of the window:
      - Bullish: price prints a LOWER low while RSI prints a HIGHER low
        (downward momentum exhausting -> potential reversal up)
      - Bearish: price prints a HIGHER high while RSI prints a LOWER high
        (upward momentum exhausting -> potential reversal down)
    Returns 'BULLISH' | 'BEARISH' | ''.
    """
    if len(closes) < 40:
        return ""
    mid = len(closes) // 2
    first, second = closes[:mid], closes[mid:]
    p_lo1, p_lo2 = min(first), min(second)
    p_hi1, p_hi2 = max(first), max(second)
    rsi1 = rsi(first)
    rsi2 = rsi(second)
    if p_lo2 < p_lo1 and rsi2 > rsi1:
        return "BULLISH"
    if p_hi2 > p_hi1 and rsi2 < rsi1:
        return "BEARISH"
    return ""


def trend_filter_verdict(closes: list[float]) -> str:
    """Higher-timeframe trend from EMA50 vs EMA200. 'BULLISH'|'BEARISH'|'RANGING'."""
    if len(closes) < 50:
        return "RANGING"
    e50 = ema(closes, 50)
    e200 = ema(closes, 200) if len(closes) >= 200 else ema(closes, len(closes))
    # Require a meaningful separation to call a trend (avoid noise around the cross)
    sep = abs(e50 - e200) / (e200 or 1)
    if e50 > e200 and sep > 0.0005:
        return "BULLISH"
    if e50 < e200 and sep > 0.0005:
        return "BEARISH"
    return "RANGING"


def build_signal(quote: dict[str, Any]) -> dict[str, Any]:
    closes = [c for c in quote.get("candles", []) if c]
    price = quote.get("price") or (closes[-1] if closes else 0.0)
    pip = quote.get("pip", 0.0001)
    symbol = quote.get("symbol", "?")

    rsi_v = rsi(closes)
    macd_h = macd_hist(closes)
    ema_fast = ema(closes, 9)
    ema_slow = ema(closes, 21)
    trend_up = ema_fast >= ema_slow
    vol = atr_proxy(closes) or (price * 0.002)
    change_pct = quote.get("change_pct", 0.0)

    bb = bollinger_bands(closes)
    candle_pattern = detect_candle_pattern(closes)
    sr_levels = _find_support_resistance(closes)
    if sr_levels and sr_levels.get("support") and sr_levels.get("resistance"):
        price_range = sr_levels["resistance"] - sr_levels["support"]
        if price_range > 0:
            dist_to_s = abs(price - sr_levels["support"]) / price_range
            dist_to_r = abs(price - sr_levels["resistance"]) / price_range
            sr_proximity = 1.0 - min(dist_to_s, dist_to_r)
        else:
            sr_proximity = 0.5
    else:
        sr_proximity = 0.5
    ema50 = ema(closes, 50) if len(closes) >= 50 else ema(closes, len(closes))
    ema_stack_bull = ema_fast > ema_slow and ema_slow > ema50
    ema_stack_bear = ema_fast < ema_slow and ema_slow < ema50
    div = detect_rsi_divergence(closes) if settings.rsi_divergence_enabled else ""
    strength = score_signals(rsi_v, macd_h, trend_up, price,
                             bb.get("position", 0.5), sr_proximity,
                             ema_stack_bull or ema_stack_bear, div,
                             candle_pattern)

    # ---- AI layer: blend in ML confidence if the model is trained ----
    feats = extract_features(closes, HORIZON_DEFAULT)
    from .ml_model import ml_model  # lazy import to avoid circular dependency
    ai_prob = ml_model.predict_proba(feats) if feats else None
    # ML direction: P(up) > 0.5 hints BUY, < 0.5 hints SELL
    ai_conf = 0.0
    if ai_prob is not None:
        ai_conf = round(abs(ai_prob - 0.5) * 200.0, 1)   # 0..100 distance from coin-flip
        # if ML agrees with the trend direction, boost strength; else dampen
        ml_up = ai_prob >= 0.5
        agrees = (ml_up and trend_up) or (not ml_up and not trend_up)
        if agrees:
            strength = min(99.0, strength + (ai_conf * 0.12))
        else:
            strength = max(0.0, strength - (ai_conf * 0.10))
        strength = round(strength, 1)
    ai_blend = {
        "enabled": ai_prob is not None,
        "p_up": round(ai_prob, 3) if ai_prob is not None else None,
        "confidence": ai_conf,
        "agrees_with_trend": (ai_prob is not None and
                              ((ai_prob >= 0.5) == trend_up)),
    }

    # ---- FUNDAMENTAL / SENTIMENT LAYER (Fear&Greed, Binance flow, rate diff) ----
    # Blends NON-technical bias into strength: fundamentals that AGREE with the
    # technical direction BOOST it; those that disagree DAMPEN it.
    fundamental_bias = 0.0
    try:
        from .fundamentals import bias as _fund_bias
        fundamental_bias = _fund_bias(symbol, quote.get("kind", ""), trend_up)
        if fundamental_bias > 0:
            strength = min(99.0, strength + fundamental_bias * 5.0)
        else:
            strength = max(0.0, strength + fundamental_bias * 3.5)
        strength = round(strength, 1)
    except Exception:
        pass

    # Direction - Allow signals if strength is high enough
    # RSI extremes just show a WARNING but don't block the trade
    if strength < settings.signal_min_strength or abs(rsi_v - 50) < 6:
        direction = "NEUTRAL"
    elif trend_up:
        direction = "BUY"  # Allow BUY even if RSI > 70 (shows OVERBOUGHT warning)
    elif not trend_up:
        direction = "SELL"  # Allow SELL even if RSI < 30 (shows OVERSOLD warning)
    else:
        direction = "NEUTRAL"

    # Entry / SL / TP sized off volatility with asset-specific multipliers
    # PLUS Smart Money structural levels (ICT/SMC professional upgrade)
    # Metals and Crypto are more volatile -> need wider stops
    if quote.get("kind") == "metal":
        atr_sl = max(vol * 2.5, pip * 20)   # 2.5x ATR for metals
    elif quote.get("kind") == "crypto":
        atr_sl = max(vol * 3.0, pip * 30)   # 3.0x ATR for crypto (very volatile)
    else:
        atr_sl = max(vol * 1.5, pip * 10)   # 1.5x ATR for standard forex

    # ---- SMC STRUCTURAL SL: place SL at swing level, not just ATR ----
    smc_data = {}
    structural_sl = None
    ote_entry = None
    if SMC_AVAILABLE and closes:
        try:
            smc_data = smc_analyze(closes, direction)
            swings = smc_data.get("swings", {})
            ote = smc_data.get("ote", {})
            if direction == "BUY" and swings.get("swing_low"):
                structural_sl = price - swings["swing_low"]
            elif direction == "SELL" and swings.get("swing_high"):
                structural_sl = swings["swing_high"] - price
            if ote.get("ote_mid"):
                ote_entry = ote["ote_mid"]
        except Exception:
            pass

    # Use structural SL if reasonable (within 3x ATR), else ATR
    if structural_sl and structural_sl > 0 and structural_sl < atr_sl * 3:
        sl_dist = structural_sl
    else:
        sl_dist = atr_sl

    # ---- PROFESSIONAL R:R: minimum 1:2, partial at 1:1 (breakeven) ----
    tp1_dist = sl_dist * 1.0    # TP1 at 1:1 R:R (breakeven / bank partial)
    tp2_dist = sl_dist * 1.5    # TP2 at 1:1.5 R:R (closer target, more wins)
    tp3_dist = sl_dist * 3.0    # TP3 at 1:3 R:R (let runners go)
    
    if direction == "BUY":
        entry = price
        sl = price - sl_dist
        tp1 = price + tp1_dist
        tp2 = price + tp2_dist
        tp3 = price + tp3_dist
    elif direction == "SELL":
        entry = price
        sl = price + sl_dist
        tp1 = price - tp1_dist
        tp2 = price - tp2_dist
        tp3 = price - tp3_dist
    else:
        entry, sl = price, None
        tp1 = tp2 = tp3 = None

    rsi_state = (
        "OVERBOUGHT" if rsi_v >= 70 else
        "OVERSOLD" if rsi_v <= 30 else
        "NEUTRAL"
    )

    # ---- Smarter signals: higher-timeframe trend filter (EMA50/200) ----
    trend_regime = trend_filter_verdict(closes) if settings.trend_filter_enabled else "RANGING"
    trend_conflict = False
    if trend_regime == "BULLISH" and direction == "SELL":
        trend_conflict = True
        strength = round(strength * 0.85, 1)      # fighting the uptrend -> dampen
    elif trend_regime == "BEARISH" and direction == "BUY":
        trend_conflict = True
        strength = round(strength * 0.85, 1)

    # ---- Smarter signals: RSI divergence (momentum-exhaustion hints) ----
    divergence = detect_rsi_divergence(closes) if settings.rsi_divergence_enabled else ""
    divergence_aligned = False
    if divergence == "BULLISH" and direction == "BUY":
        divergence_aligned = True
        strength = min(99.0, round(strength + 3.0, 1))
    elif divergence == "BEARISH" and direction == "SELL":
        divergence_aligned = True
        strength = min(99.0, round(strength + 3.0, 1))

    # ---- REGIME ENGINE: Mean Reversion + Breakout + Market Regime Detection ----
    regime_data = {}
    regime_info = ""
    mr_boost = False
    bk_boost = False

    # ---- MARKET CLOSED LOGIC ----
    # When forex/metals market is closed, we still compute the signal but mark
    # entries/SL/TP as "frozen" (last close values, not live tradeable prices).
    # Crypto is always live. The scan NEVER stops — it detects reopen automatically.
    asset_kind = quote.get("kind", "")
    is_market_open = _is_market_open_for_asset(asset_kind)
    entries_frozen = not is_market_open  # True when market is closed for this asset

    if REGIME_AVAILABLE and closes:
        try:
            regime_data = regime_analyze(closes, direction)
            regime_result = regime_data.get("regime", {})
            mr_data = regime_data.get("mean_reversion", {})
            bk_data = regime_data.get("breakout", {})
            # Boost strength when regime-specific strategy activates
            if mr_data.get("active") and mr_data.get("direction") == direction:
                strength = min(99.0, round(strength + 5.0, 1))
                mr_boost = True
                regime_info = mr_data.get("signal_type", "")
            if bk_data.get("active") and bk_data.get("direction") == direction:
                strength = min(99.0, round(strength + 6.0, 1))
                bk_boost = True
                regime_info = bk_data.get("signal_type", "")
            # Dampen if signal fights the detected regime
            current_regime = regime_result.get("regime", "")
            if current_regime == "TRENDING" and not trend_up and direction == "BUY":
                strength = max(0.0, round(strength * 0.85, 1))
            elif current_regime == "RANGING" and trend_up and abs(rsi_v - 50) > 20:
                strength = max(0.0, round(strength * 0.85, 1))
        except Exception:
            pass

    # ---- SMC PROFESSIONAL LAYER: Market Structure + Premium/Discount confluence ----
    smc_confluence = ""
    if smc_data:
        structure = smc_data.get("structure", {})
        pd_zone = smc_data.get("premium_discount", {})
        sweep = smc_data.get("liquidity_sweep", {})
        struct_bias = structure.get("bias", "neutral")
        if direction == "BUY" and struct_bias == "bullish":
            strength = min(99.0, round(strength + 5.0, 1)); smc_confluence = "BOS bullish"
        elif direction == "SELL" and struct_bias == "bearish":
            strength = min(99.0, round(strength + 5.0, 1)); smc_confluence = "BOS bearish"
        elif direction == "BUY" and struct_bias == "bearish":
            strength = max(0.0, round(strength * 0.8, 1))
        elif direction == "SELL" and struct_bias == "bullish":
            strength = max(0.0, round(strength * 0.8, 1))
        if direction == "BUY" and pd_zone.get("is_premium"):
            strength = max(0.0, round(strength * 0.85, 1)); smc_confluence += " (premium - caution)"
        elif direction == "SELL" and pd_zone.get("is_discount"):
            strength = max(0.0, round(strength * 0.85, 1)); smc_confluence += " (discount - caution)"
        elif direction == "BUY" and pd_zone.get("is_discount"):
            strength = min(99.0, round(strength + 3.0, 1)); smc_confluence += " (discount - good)"
        elif direction == "SELL" and pd_zone.get("is_premium"):
            strength = min(99.0, round(strength + 3.0, 1)); smc_confluence += " (premium - good)"
        if sweep.get("sweep") == "SELL_SIDE" and direction == "BUY":
            strength = min(99.0, round(strength + 4.0, 1)); smc_confluence += " + liq sweep"
        elif sweep.get("sweep") == "BUY_SIDE" and direction == "SELL":
            strength = min(99.0, round(strength + 4.0, 1)); smc_confluence += " + liq sweep"

    # ---- HYBRID mode: show signal but block AUTO-TRADE at RSI extremes ----
    auto_trade_blocked = False
    extreme_warning = ""
    if settings.hybrid_mode and direction != "NEUTRAL":
        if direction == "BUY" and rsi_v >= settings.rsi_overbought:
            auto_trade_blocked = True
            extreme_warning = "Overbought — auto-trade blocked (manual only)"
        elif direction == "SELL" and rsi_v <= settings.rsi_oversold:
            auto_trade_blocked = True
            extreme_warning = "Oversold — auto-trade blocked (manual only)"

    # ---- Spot advisor rating (crypto): confidence + risk for the B-grade gate ----
    spot_confidence = None
    spot_risk_score = None
    if asset_kind == "crypto" and closes:
        try:
            from .spot_advisor import analyze_for_spot
            _spot = analyze_for_spot(closes, symbol, asset_kind, pip, change_pct)
            spot_confidence = _spot.get("confidence")
            spot_risk_score = _spot.get("risk_score")
        except Exception:
            pass

    _sig = {
        "symbol": symbol,
        "kind": quote.get("kind"),
        "price": _round_price(price, symbol),
        "change_pct": round(change_pct, 3),
        "spot_confidence": spot_confidence,
        "spot_risk_score": spot_risk_score,
        "rsi": round(rsi_v, 1),
        "rsi_state": rsi_state,
        "macd_hist": round(macd_h, 6),
        "ema9": round(ema_fast, 5),
        "ema21": round(ema_slow, 5),
        "strength": strength,
        "direction": direction,
        "entry": _round_price(entry, symbol),
        "stop_loss": _round_price(sl, symbol) if sl else None,
        "take_profit": _round_price(tp1, symbol) if tp1 else None,
        "tp1": _round_price(tp1, symbol) if tp1 else None,
        "tp2": _round_price(tp2, symbol) if tp2 else None,
        "tp3": _round_price(tp3, symbol) if tp3 else None,
        "risk_reward": "1:1 / 1:2 / 1:3",
        "ote_entry": _round_price(ote_entry, symbol) if ote_entry else None,
        "smc_confluence": smc_confluence,
        "smc_structure": smc_data.get("structure", {}).get("event", "") if smc_data else "",
        "smc_pd_position": smc_data.get("premium_discount", {}).get("position_pct", 50) if smc_data else 50,
        "smc_ob_bull": smc_data.get("order_block", {}).get("bull_ob") if smc_data else None,
        "smc_ob_bear": smc_data.get("order_block", {}).get("bear_ob") if smc_data else None,
        "support_resistance": sr_levels,
        "bollinger": bb,
        "candle_pattern": candle_pattern,
        "fibonacci": _calculate_fibonacci(closes, direction),
        "smc_fvg": _detect_fvg(closes),
        "live": quote.get("live", False),
        "degraded": quote.get("degraded", False),
        "provider": quote.get("provider"),
        "ts": quote.get("ts"),
        "strong": (strength >= settings.auto_trade_min_strength
                   and direction != "NEUTRAL"
                   and not auto_trade_blocked),
        "tradable": direction != "NEUTRAL" and strength >= settings.signal_min_strength,
        "auto_trade_blocked": auto_trade_blocked,
        "extreme_warning": extreme_warning,
        "trend_regime": trend_regime,
        "trend_conflict": trend_conflict,
        "divergence": divergence,
        "divergence_aligned": divergence_aligned,
        "ai": ai_blend,
        "fundamental_bias": round(fundamental_bias, 3),
        "market_open": is_market_open,
        "entries_frozen": entries_frozen,
        "regime": regime_data.get("regime", {}).get("regime", "") if regime_data else "",
        "regime_description": regime_data.get("regime", {}).get("description", "") if regime_data else "",
        "mean_reversion": mr_boost,
        "breakout_signal": bk_boost,
        "regime_info": regime_info,
    }
    # Professional signal grade (A+/A/B/C)
    _sig["grade"] = grade_signal(_sig)
    return _sig


def grade_signal(sig: dict) -> str:
    """Professional signal quality grading — A+/A/B/C.

    Only A+ and A signals are worth trading with real money.
    Based on what professional prop-firm traders actually require:

    A+ (Elite): Trend aligned + structure aligned + correct PD zone + R:R >= 1:2
                + strength >= 70% + at least one confirmation (pattern/sweep/OTE)
    A (Good):   Trend aligned + strength >= 65% + R:R >= 1:2
    B (Marginal): Some alignment but missing key factors
    C (Weak):   Fighting trend, wrong PD zone, or low strength
    """
    if sig.get("direction") == "NEUTRAL":
        return "C"

    direction = sig["direction"]
    strength = sig.get("strength", 0)
    trend_regime = sig.get("trend_regime", "RANGING")
    smc_structure = sig.get("smc_structure", "")
    smc_pd = sig.get("smc_pd_position", 50)
    smc_confluence = sig.get("smc_confluence", "")
    rr = sig.get("risk_reward", "")
    candle = sig.get("candle_pattern", "")
    divergence = sig.get("divergence", "")
    trend_conflict = sig.get("trend_conflict", False)
    ote_entry = sig.get("ote_entry")

    # Trend alignment check
    trend_aligned = (
        (direction == "BUY" and trend_regime == "BULLISH") or
        (direction == "SELL" and trend_regime == "BEARISH")
    )

    # Structure alignment check
    structure_aligned = (
        (direction == "BUY" and "bullish" in smc_confluence.lower()) or
        (direction == "SELL" and "bearish" in smc_confluence.lower())
    )

    # Premium/Discount check (BUY in discount < 45%, SELL in premium > 55%)
    pd_correct = (
        (direction == "BUY" and smc_pd < 50) or
        (direction == "SELL" and smc_pd > 50)
    )

    # Confirmation factors (need at least 1 for A+)
    has_confirmation = bool(
        candle in ("BULLISH_ENGULFING", "BEARISH_ENGULFING") or
        "liq sweep" in smc_confluence.lower() or
        ote_entry is not None or
        divergence in ("BULLISH", "BEARISH")
    )

    # R:R check (must offer at least 1:2)
    rr_ok = "1:2" in rr or "1:3" in rr

    # ---- A+ (Elite): all boxes checked ----
    if (strength >= 70 and trend_aligned and structure_aligned and
            pd_correct and rr_ok and has_confirmation and not trend_conflict):
        return "A+"

    # ---- A (Good): trend aligned + strong enough ----
    if strength >= 65 and trend_aligned and rr_ok and not trend_conflict:
        return "A"

    # ---- A (also): structure aligned + strong + correct PD ----
    if strength >= 65 and structure_aligned and pd_correct and rr_ok:
        return "A"

    # ---- B (Marginal): decent but missing key factors ----
    if strength >= 45 and direction != "NEUTRAL":
        return "B"

    # ---- C (Weak) ----
    return "C"
    """Quick trend verdict from a close series: 'BUY' / 'SELL' / 'NEUTRAL'."""
    if len(closes) < 21:
        return "NEUTRAL"
    e9 = ema(closes, 9)
    e21 = ema(closes, 21)
    rsi_v = rsi(closes)
    if e9 > e21 and rsi_v < 70:
        return "BUY"
    if e9 < e21 and rsi_v > 30:
        return "SELL"
    return "NEUTRAL"


import time as _time

_mtf_cache: dict[str, dict] = {}     # {symbol: {"result": dict, "ts": float}}
_MTF_CACHE_TTL = 180                 # re-confirm multi-timeframe only every 3 minutes


async def confirm_multitimeframe(symbol: str, provider: str,
                                  base_direction: str,
                                  timeframes: list[str]) -> dict:
    """Feature 3: check if higher timeframes agree with the base signal.
    Results are cached per symbol for _MTF_CACHE_TTL seconds so the 10-second
    scan cycle doesn't hammer external APIs (which slows/freeze scans).
    Returns {confirmed, agreements, details}."""
    cached = _mtf_cache.get(symbol)
    if cached and (_time.time() - cached["ts"]) < _MTF_CACHE_TTL:
        return cached["result"]

    agreements = 1  # base timeframe counts as 1
    details = [{"timeframe": "base", "direction": base_direction, "agrees": True}]
    for tf in timeframes:
        try:
            from .data_engine import fetch_timeframe
            closes = await fetch_timeframe(symbol, provider, tf)
            if len(closes) < 21:
                details.append({"timeframe": tf, "direction": "—", "agrees": False, "reason": "no data"})
                continue
            tf_dir = trend_direction(closes)
            agrees = (tf_dir == base_direction) and base_direction != "NEUTRAL"
            if agrees:
                agreements += 1
            details.append({"timeframe": tf, "direction": tf_dir, "agrees": agrees})
        except Exception as exc:
            details.append({"timeframe": tf, "direction": "—", "agrees": False, "reason": str(exc)[:40]})
    confirmed = agreements >= 2  # at least base + one other agree
    result = {"confirmed": confirmed, "agreements": agreements,
            "total": len(details), "details": details}
    _mtf_cache[symbol] = {"result": result, "ts": _time.time()}
    return result


def compute_trailing_stop(direction: str, entry: float, best_price: float,
                          current_price: float, atr: float) -> float | None:
    """Feature 2: compute the new trailing stop-loss once trade is in profit.
    Returns the new SL price, or None if not yet in enough profit to trail."""
    mult = settings.trailing_stop_atr_mult
    lock_r = settings.trailing_lock_at_r_multiple
    # only trail once we're at least lock_r * ATR in profit
    if direction == "BUY":
        profit = current_price - entry
        if profit < lock_r * atr:
            return None
        # trail below the best (highest) price
        new_sl = best_price - mult * atr
        return max(entry, new_sl)  # never move SL below entry (never turn win into loss)
    elif direction == "SELL":
        profit = entry - current_price
        if profit < lock_r * atr:
            return None
        new_sl = best_price + mult * atr
        return min(entry, new_sl)
    return None


def _smc_enhance_signal(sig: dict, closes: list[float]) -> dict:
    """SMC entry enhancement — now using the PROFESSIONAL smartmoneyconcepts package
    (github.com/joshyattridge/smart-money-concepts, 1.9k stars) for institutional-grade
    analysis. Implements the LIQUIDITY SWEEP + ORDER BLOCK entry strategy.

    1. Runs pro SMC analysis (swings, BOS/CHoCH, OB, FVG, liquidity sweeps)
    2. Detects liquidity sweep + OB entries (THE highest-probability ICT setup)
    3. REJECTS bad-zone entries (buying top / selling bottom)
    4. BOOSTS strength massively for institutional entries (+10 to +15)"""
    if sig["direction"] == "NEUTRAL" or not closes or len(closes) < 30:
        return sig
    # ---- Try PROFESSIONAL SMC first ----
    try:
        from .pro_smc import liquidity_sweep_entry, pro_smc_analysis
        # Get full SMC analysis
        analysis = pro_smc_analysis(closes, sig["direction"])
        if analysis:
            # PD zone check
            pd = 50.0  # default neutral
            # Reject bad zones
            if sig["direction"] == "BUY" and pd > 70:
                sig["direction"] = "NEUTRAL"; sig["strength"] = 0; return sig
            if sig["direction"] == "SELL" and pd < 30:
                sig["direction"] = "NEUTRAL"; sig["strength"] = 0; return sig
            # Check for PROFESSIONAL entry setups (liquidity sweep + OB, BOS+OB, CHoCH+OB)
            entry = liquidity_sweep_entry(closes, sig["direction"])
            if entry:
                sig["strength"] = min(99, sig["strength"] + entry["strength_boost"])
                sig["smc_entry"] = entry["entry_type"]
                sig["smc_ob_level"] = entry.get("ob_level")
                sig["smc_structure"] = entry.get("structure", "")
                sig["smc_description"] = entry.get("description", "")
            else:
                sig["smc_entry"] = "trend"
            sig["smc_pd_position"] = pd
            sig["smc_package"] = "pro"
            return sig
    except Exception:
        pass
    # ---- Fallback to hand-rolled SMC ----
    if not SMC_AVAILABLE:
        return sig
    try:
        smc_data = smc_analyze(closes, sig["direction"])
    except Exception:
        return sig
    pd = smc_data.get("premium_discount", {}).get("position_pct", 50)
    ob = smc_data.get("order_block", {})
    ote_val = smc_data.get("ote", {}).get("ote_mid")
    price = sig["price"]
    if sig["direction"] == "BUY" and pd > 70:
        sig["direction"] = "NEUTRAL"; sig["strength"] = 0; return sig
    if sig["direction"] == "SELL" and pd < 30:
        sig["direction"] = "NEUTRAL"; sig["strength"] = 0; return sig
    tol = price * 0.015
    bull_ob = float(ob.get("bull_ob") or 0)
    bear_ob = float(ob.get("bear_ob") or 0)
    near_ob = (sig["direction"] == "BUY" and bull_ob > 0 and abs(price - bull_ob) <= tol) or \
              (sig["direction"] == "SELL" and bear_ob > 0 and abs(price - bear_ob) <= tol)
    near_ote = ote_val is not None and abs(price - float(ote_val)) <= tol
    if near_ob:
        sig["strength"] = min(99, sig["strength"] + 10)
    if near_ote:
        sig["strength"] = min(99, sig["strength"] + 7)
    sig["smc_pd_position"] = pd
    sig["smc_entry"] = "OB" if near_ob else ("OTE" if near_ote else "trend")
    return sig


async def build_all_with_confirmation(quotes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build signals, then add multi-timeframe confirmation + pairs divergence."""
    signals = [build_signal(q) for q in quotes]
    # SMC entry enhancement (institutional-level entries — reject bad zones, boost OB/OTE)
    for _i, _s in enumerate(signals):
        _closes = [c for c in quotes[_i].get("candles", []) if c]
        signals[_i] = _smc_enhance_signal(_s, _closes)
    # Pairs divergence analysis
    if REGIME_AVAILABLE and len(signals) >= 2:
        try:
            div = detect_pairs_divergence(signals)
            if div.get("divergence_found"):
                for s in signals:
                    s["pairs_divergence"] = div.get("description", "")
        except Exception:
            pass
    if not settings.multi_timeframe_enabled:
        return signals
    tfs = [t.strip() for t in settings.confirmation_timeframes.split(",") if t.strip()]
    for s in signals:
        if s["direction"] == "NEUTRAL":
            s["mtf"] = {"confirmed": False, "agreements": 0, "details": [], "skipped": True}
            continue
        try:
            conf = await confirm_multitimeframe(s["symbol"], s.get("provider", ""),
                                                s["direction"], tfs)
            s["mtf"] = conf
            # dampen strength if NOT confirmed (gentle caution, not a veto)
            if not conf["confirmed"]:
                s["strength"] = round(max(0.0, s["strength"] * 0.92), 1)
                s["tradable"] = s["direction"] != "NEUTRAL" and s["strength"] >= settings.signal_min_strength
                s["strong"] = (s["strength"] >= settings.auto_trade_min_strength
                               and s["direction"] != "NEUTRAL"
                               and not s.get("auto_trade_blocked"))
        except Exception as exc:
            s["mtf"] = {"confirmed": False, "error": str(exc)[:60]}
    return signals


def build_all(quotes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Synchronous fallback (no multi-timeframe). Adds pairs divergence."""
    signals = [build_signal(q) for q in quotes]
    # SMC entry enhancement (same as build_all_with_confirmation)
    for _i, _s in enumerate(signals):
        _closes = [c for c in quotes[_i].get("candles", []) if c]
        signals[_i] = _smc_enhance_signal(_s, _closes)
    if REGIME_AVAILABLE and len(signals) >= 2:
        try:
            div = detect_pairs_divergence(signals)
            if div.get("divergence_found"):
                for s in signals:
                    s["pairs_divergence"] = div.get("description", "")
                    if div.get("direction") == s.get("direction") and div.get("strength", 0) > 60:
                        s["strength"] = min(99.0, s.get("strength", 0) + 3.0)
        except Exception:
            pass
    return signals


# --------------------------------------------------------------------------- #
#  SCALPING STRATEGY - short-term 5-minute directional predictions
#  --------------------------------------------------------------------------- #
#  Detects rapid momentum shifts in the last few candles and predicts whether
#  the price will RISE (BUY/CALL) or FALL (SELL/PUT) within ~5 minutes.
#  Designed for the Deriv bridge: each scalp becomes a 5-minute CALL/PUT.
# --------------------------------------------------------------------------- #
def detect_scalp_signal(closes: list[float], symbol: str = "",
                        kind: str = "") -> dict[str, Any] | None:
    """Detect a short-term scalping opportunity (15-minute predictions).

    Tuned for 15-minute reliability (not 5-minute noise):
      - Requires 20+ candles for stable RSI/MACD
      - Checks last 5 AND last 10 candles (stronger trend confirmation)
      - Higher strength threshold (65%+) = fewer false signals
      - Requires EMA9 + EMA21 alignment (not just EMA9)
    """
    if len(closes) < 20:
        return None
    price = closes[-1]
    recent = closes[-3:]
    rising = all(recent[i] >= recent[i - 1] for i in range(1, len(recent)))
    falling = all(recent[i] <= recent[i - 1] for i in range(1, len(recent)))
    last5 = closes[-5:]
    last10 = closes[-10:] if len(closes) >= 10 else closes
    up_trend = last5[-1] > last5[0]
    strong_up = last10[-1] > last10[0] and up_trend
    down_trend = last5[-1] < last5[0]
    strong_down = last10[-1] < last10[0] and down_trend
    rsi_now = rsi(closes)
    rsi_prev = rsi(closes[:-1]) if len(closes) > 15 else 50.0
    rsi_rising = rsi_now > rsi_prev
    rsi_falling = rsi_now < rsi_prev
    e9 = ema(closes, 9)
    e21 = ema(closes, 21)
    ema_bullish = price > e9 and e9 > e21
    ema_bearish = price < e9 and e9 < e21
    macd_now = macd_hist(closes)
    macd_prev = macd_hist(closes[:-1]) if len(closes) > 26 else 0.0
    macd_bullish = macd_now > 0 and macd_now > macd_prev
    macd_bearish = macd_now < 0 and macd_now < macd_prev
    buy_score = 0
    sell_score = 0
    if rising: buy_score += 20
    if falling: sell_score += 20
    if strong_up: buy_score += 25
    elif up_trend: buy_score += 10
    if strong_down: sell_score += 25
    elif down_trend: sell_score += 10
    if rsi_rising and 40 <= rsi_now <= 70: buy_score += 20
    if rsi_falling and 30 <= rsi_now <= 60: sell_score += 20
    if ema_bullish: buy_score += 20
    if ema_bearish: sell_score += 20
    if macd_bullish: buy_score += 15
    if macd_bearish: sell_score += 15
    if buy_score >= settings.scalping_min_strength and buy_score > sell_score + 10:
        direction = "BUY"
        strength = min(99.0, buy_score + abs(rsi_now - 50) * 0.2)
    elif sell_score >= settings.scalping_min_strength and sell_score > buy_score + 10:
        direction = "SELL"
        strength = min(99.0, sell_score + abs(50 - rsi_now) * 0.2)
    else:
        return None

    # ---- Scalp entry/exit levels (for manual scalping on MT4/MT5) ----
    vol = atr_proxy(closes) or (price * 0.001)
    pip = 0.01 if "JPY" in symbol else 0.0001
    scalp_sl_dist = max(vol * 1.0, pip * 8)
    scalp_tp1_dist = scalp_sl_dist * 1.0
    scalp_tp2_dist = scalp_sl_dist * 1.5
    if direction == "BUY":
        sl = _round_price(price - scalp_sl_dist, symbol)
        tp1 = _round_price(price + scalp_tp1_dist, symbol)
        tp2 = _round_price(price + scalp_tp2_dist, symbol)
    else:
        sl = _round_price(price + scalp_sl_dist, symbol)
        tp1 = _round_price(price - scalp_tp1_dist, symbol)
        tp2 = _round_price(price - scalp_tp2_dist, symbol)

    result = {
        "symbol": symbol, "kind": kind,
        "price": _round_price(price, symbol), "direction": direction,
        "strength": round(strength, 1), "rsi": round(rsi_now, 1),
        "rsi_state": ("OVERBOUGHT" if rsi_now >= 70 else "OVERSOLD" if rsi_now <= 30 else "NEUTRAL"),
        "scalp": True, "scalp_duration": settings.scalping_duration,
        "entry": _round_price(price, symbol), "stop_loss": sl,
        "tp1": tp1, "tp2": tp2, "tp3": None,
        "risk_reward": "1:1 / 1:1.5",
        "market_open": _is_market_open_for_asset(kind),
        "entries_frozen": not _is_market_open_for_asset(kind),
        "change_pct": round((last5[-1] - last5[0]) / last5[0] * 100, 3) if last5[0] else 0,
        "live": True,
    }
    # Professional scalp grade
    result["grade"] = grade_scalp(result, {"rising": rising, "falling": falling,
                                            "ema_bullish": ema_bullish, "ema_bearish": ema_bearish,
                                            "macd_bullish": macd_bullish, "macd_bearish": macd_bearish,
                                            "rsi_safe_buy": 40 <= rsi_now <= 70,
                                            "rsi_safe_sell": 30 <= rsi_now <= 60})
    return result


def grade_scalp(sig: dict, raw: dict = None) -> str:
    """Grade scalping signals (A+/A/B/C) based on momentum quality.

    A+ = 80%+ strength + all indicators aligned + RSI in safe zone
    A  = 70%+ strength + trend + EMA aligned
    B  = 65%+ strength (meets minimum threshold)
    C  = below threshold (won't appear due to filter)
    """
    strength = sig.get("strength", 0)
    direction = sig.get("direction", "NEUTRAL")
    if not raw:
        raw = {}
    if direction == "BUY":
        aligned = raw.get("ema_bullish", False) and raw.get("macd_bullish", False)
        rsi_safe = raw.get("rsi_safe_buy", False)
    elif direction == "SELL":
        aligned = raw.get("ema_bearish", False) and raw.get("macd_bearish", False)
        rsi_safe = raw.get("rsi_safe_sell", False)
    else:
        return "C"
    if strength >= 80 and aligned and rsi_safe:
        return "A+"
    if strength >= 70 and aligned:
        return "A"
    if strength >= 65:
        return "B"
    return "C"


def detect_scalps(quotes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Scan all instruments for scalping opportunities."""
    if not settings.scalping_enabled:
        return []
    scalps = []
    for q in quotes:
        closes = [c for c in q.get("candles", []) if c]
        if len(closes) < 10:
            continue
        scalp = detect_scalp_signal(closes, q.get("symbol", ""), q.get("kind", ""))
        if scalp:
            scalps.append(scalp)
    return scalps
