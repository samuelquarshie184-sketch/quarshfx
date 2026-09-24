"""
Currency Strength Meter - Institutional Pro Feature.

Calculates the strength of each individual currency (USD, EUR, GBP, JPY, CHF, AUD, CAD)
by aggregating momentum across all pairs. Returns a 0-100 score for each currency.

Professional traders use this to find the strongest currency to buy and the
weakest to sell. Example: If USD is 85 (strong) and EUR is 25 (weak),
EUR/USD is a strong SELL.
"""
from __future__ import annotations
from typing import Any
from .signal_engine import ema, rsi, macd_hist


def calculate_currency_strength(signals: list[dict]) -> dict:
    """
    Calculate strength of each currency from the current signals.
    Returns {currency: score 0-100, trend: up/down/flat}.
    """
    # Track momentum for each currency
    # Positive = currency is strong, Negative = currency is weak
    raw_strengths: dict[str, list[float]] = {
        "USD": [], "EUR": [], "GBP": [], "JPY": [], "CHF": [], "AUD": [], "CAD": []
    }

    for s in signals:
        sym = s.get("symbol", "")
        price = s.get("price", 0)
        change = s.get("change_pct", 0)
        
        if "/" not in sym or sym.startswith("XAU") or sym.startswith("XAG") or sym.startswith("BTC"):
            continue

        base, quote = sym.split("/")
        if base not in raw_strengths or quote not in raw_strengths:
            continue

        # If price went UP, base currency is strong, quote is weak
        # If price went DOWN, base currency is weak, quote is strong
        momentum = change / 100.0  # normalize to decimal
        
        # RSI component: if RSI > 50, base is strong; if < 50, base is weak
        rsi_val = s.get("rsi", 50)
        rsi_signal = (rsi_val - 50) / 50.0  # -1 to 1

        # EMA trend component
        ema_signal = 0
        if s.get("ema9", 0) > s.get("ema21", 0):
            ema_signal = 0.5  # base trending up
        else:
            ema_signal = -0.5  # base trending down

        # Combine signals (weighted, normalized to -5 to +5 range)
        combined = momentum * 100 + rsi_signal * 3 + ema_signal * 2

        # Base currency gets positive score, quote gets negative
        raw_strengths[base].append(combined)
        raw_strengths[quote].append(-combined)

    # Average and normalize to 0-100 scale
    result = {}
    for currency, values in raw_strengths.items():
        if not values:
            result[currency] = {"score": 50, "trend": "flat", "strength": "Neutral"}
            continue
        
        avg = sum(values) / len(values)
        
        # Normalize: typical range is -5 to +5, map to 0-100
        # 50 = neutral, >70 = strong, <30 = weak
        score = round(max(0, min(100, 50 + avg * 5)), 1)
        
        trend = "up" if avg > 0.3 else "down" if avg < -0.3 else "flat"
        
        if score >= 70:
            strength = "Very Strong"
        elif score >= 60:
            strength = "Strong"
        elif score >= 45:
            strength = "Neutral"
        elif score >= 30:
            strength = "Weak"
        else:
            strength = "Very Weak"

        result[currency] = {
            "score": score,
            "trend": trend,
            "strength": strength
        }

    return result


def get_best_pairs(strength_data: dict) -> list[dict]:
    """
    Find the best trading pairs based on currency strength divergence.
    Buy the strongest, sell the weakest.
    """
    sorted_currencies = sorted(strength_data.items(), key=lambda x: x[1]["score"], reverse=True)
    
    best_pairs = []
    if len(sorted_currencies) >= 2:
        strongest = sorted_currencies[0]
        weakest = sorted_currencies[-1]
        
        # If strongest is above 60 and weakest is below 40, it's a good setup
        if strongest[1]["score"] > 60 and weakest[1]["score"] < 40:
            best_pairs.append({
                "action": f"BUY {strongest[0]}/{weakest[0]}",
                "reason": f"{strongest[0]} is {strongest[1]['strength']} ({strongest[1]['score']}%), "
                          f"{weakest[0]} is {weakest[1]['strength']} ({weakest[1]['score']}%)",
                "divergence": round(strongest[1]["score"] - weakest[1]["score"], 1)
            })
            best_pairs.append({
                "action": f"SELL {weakest[0]}/{strongest[0]}",
                "reason": f"Reverse: sell weak {weakest[0]}, buy strong {strongest[0]}",
                "divergence": round(strongest[1]["score"] - weakest[1]["score"], 1)
            })
    
    return best_pairs
