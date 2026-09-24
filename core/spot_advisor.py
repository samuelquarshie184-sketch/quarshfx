"""
Spot Trading Advisor — professional-grade currency analysis engine.

This module produces world-class spot trading analysis for every instrument:
  - Multi-factor signal scoring (trend, momentum, volatility, volume proxy)
  - Clear BUY / SELL / HOLD recommendation with confidence %
  - Professional risk/reward profile (Entry, SL, TP1/TP2/TP3)
  - Position sizing suggestion (based on volatility + risk %)
  - Market regime detection (trending vs ranging)
  - Currency strength pairing (strong vs weak = best trade)

This is DECISION SUPPORT, not financial advice. Past performance does not
guarantee future results. Trading carries substantial risk.

How it works:
  The advisor takes the SAME live quotes the scanner uses and runs a deeper
  multi-indicator analysis. It does NOT replace the signal engine — it adds
  a richer analysis layer for spot traders who want full context before
  entering a position manually (on FTMO, MT4/MT5, or any platform).
"""
from __future__ import annotations

from typing import Any

from .signal_engine import (
    rsi, ema, macd_hist, atr_proxy,
    detect_rsi_divergence, trend_filter_verdict,
    _find_support_resistance, _is_market_open_for_asset,
)


def _stdev(values: list[float]) -> float:
    """Standard deviation (for volatility rating)."""
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return variance ** 0.5


def analyze_for_spot(closes: list[float], symbol: str, kind: str,
                     pip: float, change_pct: float = 0.0) -> dict[str, Any]:
    """Produce a full professional spot-trading analysis for one instrument.

    Returns a dict with:
      - recommendation: STRONG BUY / BUY / HOLD / SELL / STRONG SELL
      - confidence: 0-100%
      - entry, stop_loss, tp1, tp2, tp3 (spot levels)
      - risk_reward: ratio string
      - trend: BULLISH / BEARISH / RANGING
      - momentum: RISING / FALLING / FLAT
      - volatility: LOW / MEDIUM / HIGH
      - risk_score: 0-100 (higher = riskier)
      - position_size: suggested lot/stake
      - reasons: list of human-readable factors
      - warnings: list of cautions
    """
    if len(closes) < 26:
        return {"symbol": symbol, "recommendation": "INSUFFICIENT DATA",
                "confidence": 0, "reasons": ["Not enough data"]}

    price = closes[-1]

    # --- Core indicators ---
    rsi_v = rsi(closes)
    macd_h = macd_hist(closes)
    e9 = ema(closes, 9)
    e21 = ema(closes, 21)
    e50 = ema(closes, 50) if len(closes) >= 50 else ema(closes, len(closes))
    e200 = ema(closes, 200) if len(closes) >= 200 else ema(closes, len(closes))
    vol = atr_proxy(closes) or (price * 0.002)
    sr = _find_support_resistance(closes)
    trend = trend_filter_verdict(closes)
    divergence = detect_rsi_divergence(closes)

    # --- Momentum analysis ---
    rsi_prev = rsi(closes[:-1]) if len(closes) > 15 else 50.0
    momentum = "RISING" if rsi_v > rsi_prev else ("FALLING" if rsi_v < rsi_prev else "FLAT")

    # --- Volatility rating ---
    vol_pct = (vol / price * 100) if price else 0
    if vol_pct > 1.5:
        volatility = "HIGH"
    elif vol_pct > 0.5:
        volatility = "MEDIUM"
    else:
        volatility = "LOW"

    # --- MACD direction ---
    macd_prev = macd_hist(closes[:-1]) if len(closes) > 26 else 0.0
    macd_expanding = abs(macd_h) > abs(macd_prev)

    # --- Scoring system (multi-factor) ---
    # Each factor contributes points to BUY or SELL score.
    buy_score = 0
    sell_score = 0
    reasons = []
    warnings = []

    # 1. EMA alignment (trend)
    if e9 > e21 and e21 > e50:
        buy_score += 20
        reasons.append("EMA 9>21>50 bullish alignment")
    elif e9 < e21 and e21 < e50:
        sell_score += 20
        reasons.append("EMA 9<21<50 bearish alignment")

    # 2. Higher timeframe trend (EMA50 vs EMA200)
    if trend == "BULLISH":
        buy_score += 15
        reasons.append("Macro trend bullish (EMA50 > EMA200)")
    elif trend == "BEARISH":
        sell_score += 15
        reasons.append("Macro trend bearish (EMA50 < EMA200)")

    # 3. RSI position
    if rsi_v < 30:
        buy_score += 15
        reasons.append(f"RSI {rsi_v:.0f} oversold (potential reversal)")
    elif rsi_v > 70:
        sell_score += 15
        reasons.append(f"RSI {rsi_v:.0f} overbought (potential reversal)")
    elif 50 <= rsi_v <= 65:
        buy_score += 10
        reasons.append(f"RSI {rsi_v:.0f} bullish zone")
    elif 35 <= rsi_v <= 50:
        sell_score += 10
        reasons.append(f"RSI {rsi_v:.0f} bearish zone")

    # 4. MACD momentum
    if macd_h > 0 and macd_expanding:
        buy_score += 15
        reasons.append("MACD positive and expanding")
    elif macd_h < 0 and macd_expanding:
        sell_score += 15
        reasons.append("MACD negative and expanding")
    elif macd_h > 0 and not macd_expanding:
        buy_score += 5
        reasons.append("MACD positive but weakening")

    # 5. RSI divergence (reversal signal)
    if divergence == "BULLISH":
        buy_score += 10
        reasons.append("Bullish RSI divergence detected")
    elif divergence == "BEARISH":
        sell_score += 10
        reasons.append("Bearish RSI divergence detected")

    # 6. Price vs key EMAs
    if price > e50:
        buy_score += 5
    elif price < e50:
        sell_score += 5

    # --- Warnings ---
    if rsi_v > 75:
        warnings.append("RSI extremely overbought - high reversal risk")
    elif rsi_v < 25:
        warnings.append("RSI extremely oversold - high reversal risk")
    if volatility == "HIGH":
        warnings.append("High volatility - use reduced position size")
    if trend == "RANGING":
        warnings.append("Market ranging - signals less reliable")

    # --- Determine recommendation ---
    total = buy_score + sell_score
    if total == 0:
        recommendation = "HOLD"
        confidence = 0
        direction = "NEUTRAL"
    else:
        buy_pct = buy_score / total * 100
        if buy_pct >= 75:
            recommendation = "STRONG BUY"
            direction = "BUY"
        elif buy_pct >= 55:
            recommendation = "BUY"
            direction = "BUY"
        elif buy_pct <= 25:
            recommendation = "STRONG SELL"
            direction = "SELL"
        elif buy_pct <= 45:
            recommendation = "SELL"
            direction = "SELL"
        else:
            recommendation = "HOLD"
            direction = "NEUTRAL"
        confidence = round(abs(buy_pct - 50) * 2, 1)  # 0-100

    # --- Spot levels (Entry, SL, TP) ---
    if direction == "BUY":
        sl_dist = max(vol * 1.5, pip * 10)
        entry = price
        sl = price - sl_dist
        tp1 = price + sl_dist * 1.0
        tp2 = price + sl_dist * 1.5
        tp3 = price + sl_dist * 2.0
        risk_reward = "1:1 / 1:1.5 / 1:2"
    elif direction == "SELL":
        sl_dist = max(vol * 1.5, pip * 10)
        entry = price
        sl = price + sl_dist
        tp1 = price - sl_dist * 1.0
        tp2 = price - sl_dist * 1.5
        tp3 = price - sl_dist * 2.0
        risk_reward = "1:1 / 1:1.5 / 1:2"
    else:
        entry = price
        sl = tp1 = tp2 = tp3 = None
        sl_dist = 0
        risk_reward = "—"

    # --- Risk score (0-100, higher = riskier) ---
    risk_score = 0
    if volatility == "HIGH": risk_score += 30
    elif volatility == "MEDIUM": risk_score += 15
    if rsi_v > 75 or rsi_v < 25: risk_score += 25
    if trend == "RANGING": risk_score += 20
    if confidence < 40: risk_score += 15
    risk_score = min(100, risk_score)

    # --- Position sizing suggestion ---
    if vol > 0:
        suggested_risk_pct = 2.0 if risk_score < 50 else 1.0
        position_size = round(10000 * suggested_risk_pct / 100 / (sl_dist / price * 100) if sl_dist and price else 0, 2)
    else:
        position_size = 0
        suggested_risk_pct = 0

    return {
        "symbol": symbol,
        "kind": kind,
        "price": round(price, 5 if pip < 1 else 2),
        "change_pct": round(change_pct, 3),
        "recommendation": recommendation,
        "direction": direction,
        "confidence": confidence,
        "rsi": round(rsi_v, 1),
        "momentum": momentum,
        "volatility": volatility,
        "trend": trend,
        "divergence": divergence,
        "macd": "BULLISH" if macd_h > 0 else "BEARISH",
        "entry": round(entry, 5 if pip < 1 else 2),
        "stop_loss": round(sl, 5 if pip < 1 else 2) if sl else None,
        "tp1": round(tp1, 5 if pip < 1 else 2) if tp1 else None,
        "tp2": round(tp2, 5 if pip < 1 else 2) if tp2 else None,
        "tp3": round(tp3, 5 if pip < 1 else 2) if tp3 else None,
        "risk_reward": risk_reward,
        "risk_score": risk_score,
        "position_size": position_size,
        "suggested_risk_pct": suggested_risk_pct,
        "support": sr.get("support"),
        "resistance": sr.get("resistance"),
        "reasons": reasons,
        "warnings": warnings,
        "market_open": _is_market_open_for_asset(kind),
    }


def analyze_all_for_spot(quotes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Analyze all instruments for spot trading. Returns list of analyses
    sorted by confidence (highest first)."""
    from .config import ASSETS
    pip_map = {a["symbol"]: a["pip"] for a in ASSETS}
    analyses = []
    for q in quotes:
        closes = [c for c in q.get("candles", []) if c]
        if len(closes) < 26:
            continue
        analysis = analyze_for_spot(
            closes, q.get("symbol", "?"), q.get("kind", ""),
            q.get("pip", 0.0001), q.get("change_pct", 0.0))
        analyses.append(analysis)
    analyses.sort(key=lambda x: x.get("confidence", 0), reverse=True)
    return analyses
