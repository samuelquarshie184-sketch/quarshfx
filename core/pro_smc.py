"""
Professional SMC integration — uses the open-source smartmoneyconcepts package
(github.com/joshyattridge/smart-money-concepts, 1.9k stars) for institutional-grade
analysis. Implements the LIQUIDITY SWEEP + ORDER BLOCK entry strategy from
github.com/tsunafire/PineScript-SMC-Strategy.

Strategy:
  Long:  liquidity sweep BELOW recent lows + bullish confirmation candle → BUY at OB
  Short: liquidity sweep ABOVE recent highs + bearish confirmation candle → SELL at OB

This replaces the lagging EMA-crossover with a leading institutional entry model.
"""
from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np

log = logging.getLogger("quarshfx.pro_smc")

PRO_SMC_AVAILABLE = False
try:
    import pandas as pd
    import smartmoneyconcepts as smc
    PRO_SMC_AVAILABLE = True
except ImportError:
    log.info("smartmoneyconcepts not installed — using fallback SMC engine")


def _closes_to_ohlc(closes: list[float]) -> "pd.DataFrame":
    """Convert close-only series to an approximate OHLC DataFrame for SMC analysis.
    Uses ATR-based estimation for high/low (since we don't have real OHLC for all feeds)."""
    if len(closes) < 10:
        return pd.DataFrame()
    closes_arr = np.array(closes)
    # Estimate volatility (ATR proxy)
    diffs = np.abs(np.diff(closes_arr))
    atr = np.mean(diffs[-20:]) if len(diffs) >= 20 else np.mean(diffs)
    # Approximate OHLC: open = prev close, high/low = close ± fraction of ATR
    opens = np.roll(closes_arr, 1)
    opens[0] = closes_arr[0]
    # Vary the high/low spread to create realistic candle patterns
    rng = np.random.RandomState(42)
    spread = atr * (0.3 + rng.random(len(closes_arr)) * 0.7)
    highs = np.maximum(opens, closes_arr) + spread
    lows = np.minimum(opens, closes_arr) - spread
    volumes = rng.randint(1000, 10000, size=len(closes_arr)).astype(float)
    df = pd.DataFrame({
        "open": opens, "high": highs, "low": lows,
        "close": closes_arr, "volume": volumes,
    })
    return df


def pro_smc_analysis(closes: list[float], direction: str = "NEUTRAL") -> dict[str, Any]:
    """Run the PROFESSIONAL SMC analysis using smartmoneyconcepts.
    Returns a dict with: structure, order_blocks, liquidity, fvg, swings, sweep_detected.
    Falls back to empty dict if package unavailable."""
    if not PRO_SMC_AVAILABLE or len(closes) < 30:
        return {}
    try:
        ohlc = _closes_to_ohlc(closes)
        if ohlc.empty:
            return {}
        # 1. Swing highs/lows
        swings = smc.smc.swing_highs_lows(ohlc, swing_length=5)
        swings_clean = swings.dropna()
        # 2. BOS / CHoCH
        bc = smc.smc.bos_choch(ohlc, swings, close_break=True)
        bc_clean = bc.dropna()
        # 3. Order Blocks
        obs = smc.smc.ob(ohlc, swings)
        obs_clean = obs.dropna()
        # 4. Liquidity
        liq = smc.smc.liquidity(ohlc, swings, range_percent=0.01)
        liq_clean = liq.dropna()
        # 5. FVG
        fvgs = smc.smc.fvg(ohlc, join_consecutive=False)
        fvgs_clean = fvgs.dropna()

        # Extract latest OB levels
        bull_ob = bear_ob = None
        if not obs_clean.empty:
            last = obs_clean.iloc[-1]
            if last.get("OB") == 1.0:
                bull_ob = float(last.get("Top", 0))
            elif last.get("OB") == -1.0:
                bear_ob = float(last.get("Bottom", 0))

        # Extract structure
        last_bc = bc_clean.iloc[-1] if not bc_clean.empty else None
        structure_event = "NONE"
        if last_bc is not None:
            if last_bc.get("BOS") == 1.0:
                structure_event = "BOS_BULLISH"
            elif last_bc.get("BOS") == -1.0:
                structure_event = "BOS_BEARISH"
            elif last_bc.get("CHOCH") == 1.0:
                structure_event = "CHOCH_BULLISH"
            elif last_bc.get("CHOCH") == -1.0:
                structure_event = "CHOCH_BEARISH"

        # Liquidity sweep detection (THE KEY ENTRY TRIGGER)
        sweep = None
        if not liq_clean.empty:
            last_liq = liq_clean.iloc[-1]
            if last_liq.get("Swept") is not None and not (isinstance(last_liq.get("Swept"), float) and math.isnan(last_liq.get("Swept"))):
                liq_type = last_liq.get("Liquidity")
                if liq_type == -1.0:  # sell-side liquidity swept → bullish reversal
                    sweep = "SELL_SIDE"
                elif liq_type == 1.0:  # buy-side liquidity swept → bearish reversal
                    sweep = "BUY_SIDE"

        return {
            "structure_event": structure_event,
            "bull_ob": bull_ob,
            "bear_ob": bear_ob,
            "liquidity_sweep": sweep,
            "fvg_count": len(fvgs_clean),
            "ob_count": len(obs_clean),
            "swing_count": len(swings_clean),
            "package": "smartmoneyconcepts",
        }
    except Exception as exc:
        log.warning("pro_smc_analysis error: %s", str(exc)[:80])
        return {}


def liquidity_sweep_entry(closes: list[float], current_direction: str) -> dict[str, Any]:
    """THE PROFESSIONAL ENTRY MODEL — Liquidity Sweep + OB confirmation.
    Returns enhanced entry info or empty dict if no setup.

    From github.com/tsunafire/PineScript-SMC-Strategy:
      Long:  sweep below recent lows + bullish candle → BUY
      Short: sweep above recent highs + bearish candle → SELL
    """
    analysis = pro_smc_analysis(closes, current_direction)
    if not analysis:
        return {}
    sweep = analysis.get("liquidity_sweep")
    bull_ob = analysis.get("bull_ob")
    bear_ob = analysis.get("bear_ob")
    structure = analysis.get("structure_event", "NONE")
    price = closes[-1]

    # SELL_SIDE sweep (sell stops hunted) → BULLISH reversal → BUY signal
    if sweep == "SELL_SIDE" and bull_ob and current_direction == "BUY":
        return {
            "entry_type": "LIQ_SWEEP_BUY",
            "ob_level": bull_ob,
            "structure": structure,
            "strength_boost": 15,  # major confluence boost
            "description": f"Sell-side liquidity swept → BUY at OB {bull_ob}",
        }
    # BUY_SIDE sweep (buy stops hunted) → BEARISH reversal → SELL signal
    if sweep == "BUY_SIDE" and bear_ob and current_direction == "SELL":
        return {
            "entry_type": "LIQ_SWEEP_SELL",
            "ob_level": bear_ob,
            "structure": structure,
            "strength_boost": 15,
            "description": f"Buy-side liquidity swept → SELL at OB {bear_ob}",
        }
    # BOS + OB entry (trend continuation at OB)
    if "BOS_BULLISH" in structure and bull_ob and current_direction == "BUY":
        return {
            "entry_type": "BOS_OB_BUY",
            "ob_level": bull_ob,
            "structure": structure,
            "strength_boost": 10,
            "description": f"BOS confirmed → BUY at OB {bull_ob}",
        }
    if "BOS_BEARISH" in structure and bear_ob and current_direction == "SELL":
        return {
            "entry_type": "BOS_OB_SELL",
            "ob_level": bear_ob,
            "structure": structure,
            "strength_boost": 10,
            "description": f"BOS confirmed → SELL at OB {bear_ob}",
        }
    # CHoCH reversal at OB
    if "CHOCH_BULLISH" in structure and bull_ob and current_direction == "BUY":
        return {
            "entry_type": "CHOCH_OB_BUY",
            "ob_level": bull_ob,
            "structure": structure,
            "strength_boost": 12,
            "description": f"CHoCH reversal → BUY at OB {bull_ob}",
        }
    if "CHOCH_BEARISH" in structure and bear_ob and current_direction == "SELL":
        return {
            "entry_type": "CHOCH_OB_SELL",
            "ob_level": bear_ob,
            "structure": structure,
            "strength_boost": 12,
            "description": f"CHoCH reversal → SELL at OB {bear_ob}",
        }
    return {}
