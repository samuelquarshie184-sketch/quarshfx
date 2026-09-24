"""
Market Regime Engine — Professional Multi-Strategy Layer
=========================================================

Detects which MARKET REGIME we're in and applies the correct strategy:

  1. TRENDING  → Momentum (EMA crossover) — follow the trend
  2. RANGING   → Mean Reversion (Bollinger Z-score) — fade the extremes
  3. BREAKOUT  → Breakout (range expansion) — catch the explosive move
  4. CORRELATED → Pairs Divergence — trade convergence of correlated pairs

This module NEVER raises — always returns safe defaults.
It ENHANCES existing signals — it does NOT replace them.
"""
from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger("quarshfx.regime")


def detect_regime(closes: list[float]) -> dict:
    """Detect the current market regime: TRENDING / RANGING / BREAKOUT / VOLATILE.

    Uses:
      - ADX proxy (trend strength from directional movement)
      - Bollinger Band width (narrow = ranging, expanding = breakout)
      - Price acceleration (sudden moves = breakout)
      - ATR ratio (current vs historical = volatility regime)

    Returns {regime, confidence, description}
    """
    result = {"regime": "UNKNOWN", "confidence": 0, "description": "",
              "bb_width": 0, "trend_strength": 0, "volatility_ratio": 1.0}
    if len(closes) < 30:
        return result

    try:
        price = closes[-1]

        # ---- Bollinger Band width (measures volatility) ----
        window = closes[-20:]
        mid = sum(window) / 20
        from statistics import stdev
        sd = stdev(window) or 0.0001
        upper = mid + 2 * sd
        lower = mid - 2 * sd
        bb_width = (upper - lower) / mid if mid > 0 else 0
        result["bb_width"] = round(bb_width, 5)

        # Historical BB width for comparison
        if len(closes) >= 40:
            hist_window = closes[-40:-20]
            hist_mid = sum(hist_window) / 20
            hist_sd = stdev(hist_window) or 0.0001
            hist_width = (4 * hist_sd) / hist_mid if hist_mid > 0 else bb_width
            width_ratio = bb_width / hist_width if hist_width > 0 else 1.0
        else:
            width_ratio = 1.0

        # ---- Trend strength (ADX proxy) ----
        # Compare directional movement: how consistently price moves one direction
        moves_up = sum(1 for i in range(-10, 0) if closes[i] > closes[i - 1])
        moves_down = 10 - moves_up
        directional = abs(moves_up - moves_down) / 10.0  # 0 = choppy, 1 = strong trend
        result["trend_strength"] = round(directional, 3)

        # EMA slope as additional trend measure
        from .signal_engine import ema
        e9 = ema(closes, 9)
        e21 = ema(closes, 21)
        e50 = ema(closes, 50) if len(closes) >= 50 else e21
        ema_spread = abs(e9 - e21) / (e21 or 1)
        trend_score = min(1.0, directional * 0.5 + ema_spread * 200)

        # ---- ATR ratio (current volatility vs recent) ----
        recent_atr = max(abs(closes[i] - closes[i-1]) for i in range(-5, 0)) if len(closes) >= 6 else 0
        hist_atr = sum(abs(closes[i] - closes[i-1]) for i in range(-15, -5)) / 10 if len(closes) >= 16 else recent_atr
        vol_ratio = recent_atr / hist_atr if hist_atr > 0 else 1.0
        result["volatility_ratio"] = round(vol_ratio, 3)

        # ---- Breakout detection ----
        range_high = max(closes[-20:-3])  # exclude last 3 bars (potential breakout)
        range_low = min(closes[-20:-3])
        range_size = (range_high - range_low) / (range_low or 1)
        breaking_up = price > range_high * 1.001
        breaking_down = price < range_low * 0.999

        # ---- CLASSIFY REGIME ----
        if breaking_up or breaking_down:
            result["regime"] = "BREAKOUT"
            result["confidence"] = min(100, 60 + int(vol_ratio * 20))
            result["description"] = "Range breakout — momentum explosion"
        elif trend_score > 0.5 and width_ratio > 1.1:
            result["regime"] = "TRENDING"
            result["confidence"] = min(100, 50 + int(trend_score * 50))
            result["description"] = "Strong directional trend — follow momentum"
        elif width_ratio < 0.7 and trend_score < 0.3:
            result["regime"] = "RANGING"
            result["confidence"] = min(100, 55 + int((1 - trend_score) * 40))
            result["description"] = "Tight range — mean reversion mode"
        elif vol_ratio > 1.8:
            result["regime"] = "VOLATILE"
            result["confidence"] = 40
            result["description"] = "High volatility — reduce position size"
        else:
            result["regime"] = "TRANSITIONAL"
            result["confidence"] = 35
            result["description"] = "Mixed signals — wait for clarity"

        return result
    except Exception as exc:
        log.warning("regime detection error: %s", str(exc)[:60])
        return result


def mean_reversion_signal(closes: list[float], regime: dict) -> dict:
    """Mean reversion strategy — only active in RANGING or TRANSITIONAL markets.

    Logic:
      BUY when: price below lower Bollinger Band + RSI oversold + Z-score < -2
      SELL when: price above upper Bollinger Band + RSI overbought + Z-score > 2

    This catches "rubber band" setups where price has stretched too far
    and is likely to snap back. Professional traders call these "fade" trades.
    """
    result = {"active": False, "direction": "NEUTRAL", "strength": 0,
              "z_score": 0, "bb_position": 0.5, "signal_type": ""}
    if len(closes) < 30:
        return result

    # Only activate in ranging or transitional markets
    current_regime = regime.get("regime", "UNKNOWN")
    if current_regime not in ("RANGING", "TRANSITIONAL"):
        return result

    try:
        from .signal_engine import rsi
        price = closes[-1]
        window = closes[-20:]
        mid = sum(window) / 20
        from statistics import stdev
        sd = stdev(window) or 0.0001

        # Z-score: how many std devs from the mean
        z_score = (price - mid) / sd
        result["z_score"] = round(z_score, 2)

        # Bollinger position (0 = lower band, 1 = upper band)
        bb_pos = (price - (mid - 2 * sd)) / (4 * sd) if sd > 0 else 0.5
        result["bb_position"] = round(bb_pos, 3)

        rsi_v = rsi(closes)

        # BUY signal: price stretched below mean (oversold)
        if z_score < -2.0 and rsi_v < 35 and bb_pos < 0.2:
            result["active"] = True
            result["direction"] = "BUY"
            result["strength"] = min(100, int(abs(z_score) * 25 + (35 - rsi_v)))
            result["signal_type"] = "Mean Reversion BUY (oversold fade)"

        # SELL signal: price stretched above mean (overbought)
        elif z_score > 2.0 and rsi_v > 65 and bb_pos > 0.8:
            result["active"] = True
            result["direction"] = "SELL"
            result["strength"] = min(100, int(z_score * 25 + (rsi_v - 65)))
            result["signal_type"] = "Mean Reversion SELL (overbought fade)"

        return result
    except Exception as exc:
        log.warning("mean reversion error: %s", str(exc)[:60])
        return result


def breakout_signal(closes: list[float], regime: dict) -> dict:
    """Breakout strategy — only active in BREAKOUT regime.

    Logic:
      BUY when: price breaks above 20-bar high + momentum confirmation
      SELL when: price breaks below 20-bar low + momentum confirmation

    Professional breakout traders look for volume/momentum confirmation
    to filter false breakouts.
    """
    result = {"active": False, "direction": "NEUTRAL", "strength": 0,
              "breakout_level": None, "signal_type": ""}
    if len(closes) < 25:
        return result

    current_regime = regime.get("regime", "UNKNOWN")
    if current_regime not in ("BREAKOUT", "TRENDING"):
        return result

    try:
        from .signal_engine import ema, macd_hist
        price = closes[-1]

        # Consolidation range (excluding last 3 bars)
        range_high = max(closes[-20:-3])
        range_low = min(closes[-20:-3])

        e9 = ema(closes, 9)
        e21 = ema(closes, 21)
        macd_h = macd_hist(closes)
        momentum_up = e9 > e21 and macd_h > 0
        momentum_down = e9 < e21 and macd_h < 0

        # Upside breakout
        if price > range_high and momentum_up:
            breakout_strength = (price - range_high) / range_high
            result["active"] = True
            result["direction"] = "BUY"
            result["strength"] = min(100, int(60 + breakout_strength * 5000))
            result["breakout_level"] = round(range_high, 5)
            result["signal_type"] = "Breakout BUY (range expansion up)"

        # Downside breakout
        elif price < range_low and momentum_down:
            breakout_strength = (range_low - price) / range_low
            result["active"] = True
            result["direction"] = "SELL"
            result["strength"] = min(100, int(60 + breakout_strength * 5000))
            result["breakout_level"] = round(range_low, 5)
            result["signal_type"] = "Breakout SELL (range expansion down)"

        return result
    except Exception as exc:
        log.warning("breakout detection error: %s", str(exc)[:60])
        return result


# Correlated pairs for divergence trading
CORRELATED_PAIRS = {
    "EUR/USD": {"GBP/USD": 0.85, "AUD/USD": 0.70, "XAU/USD": 0.50},
    "GBP/USD": {"EUR/USD": 0.85, "AUD/USD": 0.65},
    "USD/JPY": {"USD/CHF": 0.60, "USD/CAD": 0.55},
    "USD/CHF": {"USD/JPY": 0.60},
    "AUD/USD": {"XAU/USD": 0.65, "EUR/USD": 0.70},
    "XAU/USD": {"XAG/USD": 0.80, "AUD/USD": 0.65},
}


def detect_pairs_divergence(signals: list[dict]) -> dict:
    """Detect when correlated pairs are diverging — trade convergence.

    Example: EUR/USD and GBP/USD normally move together (85% correlation).
    If EUR/USD is BUY but GBP/USD is SELL, they've diverged.
    The divergence usually resolves by both moving back together.

    Returns {divergence_found, pairs, direction, strength}
    """
    result = {"divergence_found": False, "pairs": [], "direction": "NEUTRAL",
              "strength": 0, "description": ""}
    if len(signals) < 2:
        return result

    try:
        # Build a lookup of signal directions
        sig_map = {}
        for s in signals:
            sig_map[s.get("symbol")] = s

        divergences = []
        for sym1, correlations in CORRELATED_PAIRS.items():
            if sym1 not in sig_map:
                continue
            s1 = sig_map[sym1]
            if s1.get("direction") == "NEUTRAL":
                continue
            for sym2, expected_corr in correlations.items():
                if sym2 not in sig_map:
                    continue
                s2 = sig_map[sym2]
                if s2.get("direction") == "NEUTRAL":
                    continue
                # Check if they're diverging (opposite directions)
                if s1["direction"] != s2["direction"]:
                    # High correlation pair moving opposite = divergence
                    combined_strength = (s1.get("strength", 0) + s2.get("strength", 0)) / 2
                    divergences.append({
                        "pair": f"{sym1}/{sym2}",
                        "sym1": sym1, "dir1": s1["direction"],
                        "sym2": sym2, "dir2": s2["direction"],
                        "correlation": expected_corr,
                        "strength": int(combined_strength),
                    })

        if divergences:
            # Sort by correlation (highest correlation divergence = strongest signal)
            divergences.sort(key=lambda x: x["correlation"], reverse=True)
            best = divergences[0]
            result["divergence_found"] = True
            result["pairs"] = divergences[:3]
            # The direction to trade = follow the higher-strength signal
            s1 = sig_map.get(best["sym1"], {})
            s2 = sig_map.get(best["sym2"], {})
            if s1.get("strength", 0) >= s2.get("strength", 0):
                result["direction"] = s1.get("direction", "NEUTRAL")
            else:
                result["direction"] = s2.get("direction", "NEUTRAL")
            result["strength"] = best["strength"]
            result["description"] = (f"{best['sym1']} {best['dir1']} vs {best['sym2']} {best['dir2']} "
                                   f"(corr={best['correlation']:.0%}) — convergence likely")

        return result
    except Exception as exc:
        log.warning("pairs divergence error: %s", str(exc)[:60])
        return result


def analyze_all(closes: list[float], direction: str = "NEUTRAL") -> dict:
    """Run ALL regime analyses and return combined result."""
    try:
        regime = detect_regime(closes)
        mr = mean_reversion_signal(closes, regime)
        bk = breakout_signal(closes, regime)

        return {
            "regime": regime,
            "mean_reversion": mr,
            "breakout": bk,
        }
    except Exception as exc:
        log.warning("regime analysis error: %s", str(exc)[:60])
        return {
            "regime": {"regime": "UNKNOWN", "confidence": 0, "description": ""},
            "mean_reversion": {"active": False},
            "breakout": {"active": False},
        }
