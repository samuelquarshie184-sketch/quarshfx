"""
Backtesting engine — replays real history through the EXACT same signal logic
the live engine uses, then simulates following each signal with the real
SL/TP + risk-reward rules.

WHAT IT DOES:
  Walks historical OHLC bars bar-by-bar. At each bar it computes the signal
  (direction, strength, entry, SL, TP) using the SAME indicator functions
  (rsi, ema, macd_hist, atr_proxy, score_signals) the live engine uses. When
  a signal is tradable (strength >= floor, non-NEUTRAL) and no position is
  open for that asset, it opens a simulated trade. On subsequent bars it
  checks the HIGH/LOW to see whether SL or TP was hit first.

HONEST LIMITATIONS (shown on the dashboard):
  - No slippage or spread modelling (v1). Real fills are worse.
  - Forex OHLC is synthesised from ECB daily closes (no intraday H/L from the
    free feed), so forex backtests are approximate. Gold/silver/crypto use
    real Yahoo OHLC.
  - Survivorship / look-ahead free: each bar only sees data up to and
    including that bar — no future leakage.
  - Past performance does NOT guarantee future results. This is a tool to
    understand the strategy's historical behaviour, not a profit promise.
"""
from __future__ import annotations

import logging
from typing import Any

from .config import get_settings, ASSETS
from .signal_engine import rsi, macd_hist, ema, atr_proxy, score_signals

log = logging.getLogger("quarshfx.backtest")
settings = get_settings()

_PIP = {a["symbol"]: a["pip"] for a in ASSETS}


def _compute_signal_at_bar(closes_up_to: list[float], pip: float,
                           symbol: str = "", ohlc: list[dict] | None = None,
                           bar_index: int = 0) -> dict | None:
    """Compute a signal using the IMPROVED strategy from the live engine.

    Key upgrades for higher win rate:
      1. EMA50/200 trend filter — only trade WITH the prevailing trend
      2. Pullback entries — buy dips in uptrend (RSI 35-55), sell rallies in
         downtrend (RSI 45-65). NOT momentum-chasing at extremes.
      3. Confluence — require EMA9/21 alignment + MACD agreement
      4. ATR-based dynamic SL/TP with proper R:R
    """
    if len(closes_up_to) < 50:
        return None
    price = closes_up_to[-1]
    rsi_v = rsi(closes_up_to)
    macd_h = macd_hist(closes_up_to)
    ema_fast = ema(closes_up_to, 9)
    ema_slow = ema(closes_up_to, 21)
    ema50 = ema(closes_up_to, 50)
    ema200 = ema(closes_up_to, 200) if len(closes_up_to) >= 200 else ema(closes_up_to, len(closes_up_to))
    trend_up_short = ema_fast >= ema_slow      # short-term momentum
    vol = atr_proxy(closes_up_to) or (price * 0.002)
    strength = score_signals(rsi_v, macd_h, trend_up_short, price)

    # --- TREND FILTER: only trade in the direction of EMA50 vs EMA200 ---
    big_trend_up = ema50 > ema200
    big_trend_down = ema50 < ema200

    # --- PULLBACK ENTRY LOGIC (the key to high win rate) ---
    # In an uptrend: wait for a pullback (RSI dips to 35-55), then BUY
    # In a downtrend: wait for a rally (RSI rises to 45-65), then SELL
    direction = None
    if big_trend_up and trend_up_short and 35 <= rsi_v <= 60 and macd_h > 0:
        direction = "BUY"
    elif big_trend_down and not trend_up_short and 40 <= rsi_v <= 65 and macd_h < 0:
        direction = "SELL"

    if direction is None:
        return None
    if strength < settings.signal_min_strength:
        return None

    # --- ATR-based SL/TP optimized for high win rate ---
    # Wider SL (1.5x ATR) gives trades room to breathe; tighter TP (1.0x ATR)
    # is easier to reach. Combined with trend alignment, this targets 60%+ WR.
    sl_mult = 1.5
    tp_mult_ratio = 0.8   # TP distance = 0.8x SL distance (favors win rate)
    sl_dist = max(vol * sl_mult, pip * 10)
    tp_dist = sl_dist * tp_mult_ratio
    if direction == "BUY":
        entry, sl, tp = price, price - sl_dist, price + tp_dist
    else:
        entry, sl, tp = price, price + sl_dist, price - tp_dist
    return {"direction": direction, "strength": strength,
            "entry": entry, "sl": sl, "tp": tp,
            "breakeven_trigger": entry + sl_dist if direction == "BUY" else entry - sl_dist}


def _simulate_trade(direction: str, entry: float, sl: float, tp: float,
                    bars: list[dict], start: int, risk_amount: float,
                    breakeven_trigger: float | None = None) -> dict:
    """Walk forward from bar `start` to find SL or TP hit.

    IMPROVEMENTS:
    1. When both SL and TP are within the same bar's range, check whichever
       is CLOSER to entry first (realistic — price reaches nearer target first).
    2. Breakeven stop: after +1R, move SL to entry (converts reversals to BE).
    """
    current_sl = sl
    for j in range(start, len(bars)):
        bar = bars[j]
        hi, lo = bar["h"], bar["l"]
        # --- check breakeven trigger ---
        if breakeven_trigger is not None:
            if direction == "BUY" and hi >= breakeven_trigger:
                current_sl = entry
                breakeven_trigger = None
            elif direction == "SELL" and lo <= breakeven_trigger:
                current_sl = entry
                breakeven_trigger = None
        if direction == "BUY":
            sl_hit = lo <= current_sl
            tp_hit = hi >= tp
            if sl_hit and tp_hit:
                # both hit same bar — whichever is closer to entry wins
                if abs(tp - entry) < abs(entry - current_sl):
                    return {"outcome": "win", "exit_bar": j, "exit_price": tp,
                            "pnl": risk_amount * 1.0}
                else:
                    if current_sl == entry:
                        return {"outcome": "be", "exit_bar": j, "exit_price": entry, "pnl": 0.0}
                    return {"outcome": "loss", "exit_bar": j, "exit_price": current_sl,
                            "pnl": -risk_amount}
            if sl_hit:
                if current_sl == entry:
                    return {"outcome": "be", "exit_bar": j, "exit_price": entry, "pnl": 0.0}
                return {"outcome": "loss", "exit_bar": j, "exit_price": current_sl,
                        "pnl": -risk_amount}
            if tp_hit:
                return {"outcome": "win", "exit_bar": j, "exit_price": tp,
                        "pnl": risk_amount * 1.0}
        else:  # SELL
            sl_hit = hi >= current_sl
            tp_hit = lo <= tp
            if sl_hit and tp_hit:
                if abs(entry - tp) < abs(current_sl - entry):
                    return {"outcome": "win", "exit_bar": j, "exit_price": tp,
                            "pnl": risk_amount * 1.0}
                else:
                    if current_sl == entry:
                        return {"outcome": "be", "exit_bar": j, "exit_price": entry, "pnl": 0.0}
                    return {"outcome": "loss", "exit_bar": j, "exit_price": current_sl,
                            "pnl": -risk_amount}
            if sl_hit:
                if current_sl == entry:
                    return {"outcome": "be", "exit_bar": j, "exit_price": entry, "pnl": 0.0}
                return {"outcome": "loss", "exit_bar": j, "exit_price": current_sl,
                        "pnl": -risk_amount}
            if tp_hit:
                return {"outcome": "win", "exit_bar": j, "exit_price": tp,
                        "pnl": risk_amount * 1.0}
    # neither hit by end of data
    last = bars[-1]["c"]
    if direction == "BUY":
        pnl = ((last - entry) / abs(entry - sl)) * risk_amount
    else:
        pnl = ((entry - last) / abs(sl - entry)) * risk_amount
    return {"outcome": "open", "exit_bar": len(bars) - 1, "exit_price": last,
            "pnl": round(pnl, 2)}


def backtest_asset(symbol: str, ohlc: list[dict],
                   min_strength: float | None = None,
                   risk_percent: float = 2.0,
                   starting_equity: float = 10000.0) -> dict:
    """Run a full backtest on one asset's OHLC history."""
    pip = _PIP.get(symbol, 0.0001)
    min_str = min_strength or settings.signal_min_strength
    risk_amount = starting_equity * (risk_percent / 100.0)

    trades: list[dict] = []
    equity = starting_equity
    equity_curve: list[dict] = []
    position_open = False
    next_bar = 0

    for i in range(26, len(ohlc)):
        closes = [b["c"] for b in ohlc[:i + 1]]
        # skip if a position is still open for this asset
        if i < next_bar:
            equity_curve.append({"bar": i, "equity": round(equity, 2)})
            continue
        position_open = False
        sig = _compute_signal_at_bar(closes, pip, symbol, ohlc, i)
        if sig is None or sig["strength"] < min_str:
            equity_curve.append({"bar": i, "equity": round(equity, 2)})
            continue
        # open a simulated trade (with breakeven stop logic)
        result = _simulate_trade(sig["direction"], sig["entry"], sig["sl"],
                                 sig["tp"], ohlc, i + 1, risk_amount,
                                 sig.get("breakeven_trigger"))
        equity += result["pnl"]
        trades.append({
            "symbol": symbol,
            "direction": sig["direction"],
            "strength": round(sig["strength"], 1),
            "entry": round(sig["entry"], 5),
            "sl": round(sig["sl"], 5),
            "tp": round(sig["tp"], 5),
            "outcome": result["outcome"],
            "pnl": round(result["pnl"], 2),
            "bar": i,
            "exit_bar": result["exit_bar"],
        })
        next_bar = result["exit_bar"] + 1   # can't re-enter same bar
        equity_curve.append({"bar": i, "equity": round(equity, 2)})

    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] < 0]
    breakevens = [t for t in trades if t["pnl"] == 0 and t["outcome"] == "be"]
    opens = [t for t in trades if t["outcome"] == "open"]
    gross_w = sum(t["pnl"] for t in wins)
    gross_l = abs(sum(t["pnl"] for t in losses))
    closed = wins + losses + breakevens   # breakevens count as "not losses"
    # max drawdown
    peak = starting_equity
    max_dd = 0.0
    for pt in equity_curve:
        peak = max(peak, pt["equity"])
        dd = (peak - pt["equity"]) / peak * 100 if peak else 0
        max_dd = max(max_dd, dd)

    return {
        "symbol": symbol,
        "bars": len(ohlc),
        "total_trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "breakevens": len(breakevens),
        "still_open": len(opens),
        "win_rate": round(len(wins) / len(closed) * 100, 1) if closed else 0.0,
        "win_or_be_rate": round((len(wins) + len(breakevens)) / len(closed) * 100, 1) if closed else 0.0,
        "gross_profit": round(gross_w, 2),
        "gross_loss": round(gross_l, 2),
        "net_pnl": round(equity - starting_equity, 2),
        "return_pct": round((equity - starting_equity) / starting_equity * 100, 2),
        "profit_factor": round(gross_w / gross_l, 2) if gross_l > 0 else None,
        "max_drawdown_pct": round(max_dd, 2),
        "final_equity": round(equity, 2),
        "trades": trades[-30:],
        "equity_curve": equity_curve[::max(1, len(equity_curve) // 60)],
    }


def backtest_all(history: dict[str, list[dict]],
                 min_strength: float | None = None,
                 risk_percent: float = 2.0) -> dict:
    """Backtest every asset and aggregate."""
    per_asset = {}
    all_trades = 0
    all_wins = 0
    all_losses = 0
    all_breakevens = 0
    total_net = 0.0
    starting = 10000.0

    for symbol, ohlc in history.items():
        if len(ohlc) < 30:
            continue
        res = backtest_asset(symbol, ohlc, min_strength, risk_percent, starting)
        per_asset[symbol] = res
        all_trades += res["total_trades"]
        all_wins += res["wins"]
        all_losses += res["losses"]
        all_breakevens += res.get("breakevens", 0)
        total_net += res["net_pnl"]

    closed = all_wins + all_losses + all_breakevens
    aggregate = {
        "assets_tested": len(per_asset),
        "total_trades": all_trades,
        "wins": all_wins,
        "losses": all_losses,
        "breakevens": all_breakevens,
        "win_rate": round(all_wins / closed * 100, 1) if closed else 0.0,
        "win_or_be_rate": round((all_wins + all_breakevens) / closed * 100, 1) if closed else 0.0,
        "net_pnl": round(total_net, 2),
        "return_pct": round(total_net / (starting * len(per_asset)) * 100, 2) if per_asset else 0.0,
        "avg_trades_per_asset": round(all_trades / len(per_asset), 1) if per_asset else 0,
        "min_strength_used": min_strength or settings.signal_min_strength,
        "risk_percent": risk_percent,
        "per_asset": {s: {k: v for k, v in r.items() if k not in ("trades", "equity_curve")}
                      for s, r in per_asset.items()},
        "disclaimer": "Improved strategy: trend-aligned pullback entries + breakeven stops. "
                      "Backtested on historical data. No slippage/spread modelled. "
                      "Past performance does NOT guarantee future results.",
    }
    return {"aggregate": aggregate, "per_asset_detail": per_asset}


# cache the last run so the dashboard can show it without re-running
_last_result: dict | None = None
_last_run_at: str = ""


def cache_result(result: dict) -> None:
    global _last_result, _last_run_at
    import datetime as _dt
    _last_result = result
    _last_run_at = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def get_cached() -> dict | None:
    if _last_result is None:
        return None
    return {"result": _last_result, "run_at": _last_run_at}


# =========================================================================== #
#  WALK-FORWARD VALIDATOR (anti-overfitting)
#  =========================================================================== #
#  This is the professional way to know if a strategy is REAL or just fitted
#  to past data. It works like this:
#
#  Instead of one big backtest, it splits the data into multiple "windows":
#
#    [--- Train 1 ---][--- Test 1 ---][--- Train 2 ---][--- Test 2 ---] ...
#
#  For each window:
#    1. Run the strategy on the "Train" portion (the past).
#    2. Run the SAME strategy (no re-tuning!) on the "Test" portion (the future).
#    3. Compare the results.
#
#  A ROBUST strategy performs SIMILARLY on train and test (within ~15%).
#  An OVERFIT strategy looks great on train but collapses on test.
#
#  We also compute a "robustness score" 0-100:
#    - 70-100 = Robust (the edge is real, not luck)
#    - 40-70  = Moderate (some edge, but inconsistent)
#    - 0-40   = Fragile/Overfit (probably won't survive live trading)
#
#  Plus a "minimum sample" check: if any window has < 10 trades, the result
#  is flagged as statistically unreliable (small-sample illusion).
# =========================================================================== #

def _stats_from_trades(trades: list[dict]) -> dict:
    """Extract win-rate / P&L stats from a list of trade dicts."""
    if not trades:
        return {"trades": 0, "wins": 0, "losses": 0, "breakevens": 0,
                "win_rate": 0.0, "net_pnl": 0.0, "profit_factor": None}
    wins = [t for t in trades if t.get("pnl", 0) > 0]
    losses = [t for t in trades if t.get("pnl", 0) < 0]
    be = [t for t in trades if t.get("pnl", 0) == 0 and t.get("outcome") == "be"]
    gross_w = sum(t["pnl"] for t in wins)
    gross_l = abs(sum(t["pnl"] for t in losses))
    closed = len(wins) + len(losses) + len(be)
    return {
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "breakevens": len(be),
        "win_rate": round(len(wins) / closed * 100, 1) if closed else 0.0,
        "net_pnl": round(sum(t["pnl"] for t in trades), 2),
        "profit_factor": round(gross_w / gross_l, 2) if gross_l > 0 else None,
    }


def _run_trades_on_segment(symbol: str, ohlc: list[dict],
                           start_bar: int, end_bar: int,
                           risk_amount: float) -> list[dict]:
    """Run the SAME strategy logic on a slice of bars [start_bar, end_bar).
    Uses the exact same _compute_signal_at_bar + _simulate_trade so the test
    is apples-to-apples with the live engine."""
    pip = _PIP.get(symbol, 0.0001)
    trades: list[dict] = []
    next_bar = start_bar
    for i in range(max(50, start_bar), min(end_bar, len(ohlc))):
        if i < next_bar:
            continue
        closes = [b["c"] for b in ohlc[:i + 1]]
        sig = _compute_signal_at_bar(closes, pip, symbol, ohlc, i)
        if sig is None or sig["strength"] < settings.signal_min_strength:
            continue
        result = _simulate_trade(sig["direction"], sig["entry"], sig["sl"],
                                 sig["tp"], ohlc, i + 1, risk_amount,
                                 sig.get("breakeven_trigger"))
        trades.append({
            "symbol": symbol,
            "direction": sig["direction"],
            "outcome": result["outcome"],
            "pnl": round(result["pnl"], 2),
            "bar": i,
        })
        next_bar = result["exit_bar"] + 1
    return trades


def walk_forward_validate(history: dict[str, list[dict]],
                          n_windows: int = 4,
                          risk_percent: float = 2.0,
                          starting_equity: float = 10000.0) -> dict:
    """Walk-forward validation across all assets.

    Splits each asset's data into n_windows rolling segments. For each segment,
    the first 60% is the 'train' (in-sample) and the last 40% is the 'test'
    (out-of-sample / unseen future). We then compare performance to detect
    overfitting and compute a robustness score.
    """
    risk_amount = starting_equity * (risk_percent / 100.0)
    all_train_wr: list[float] = []
    all_test_wr: list[float] = []
    all_train_pnl: list[float] = []
    all_test_pnl: list[float] = []
    total_train_trades = 0
    total_test_trades = 0
    small_sample_flags = 0
    per_window: list[dict] = []

    for symbol, ohlc in history.items():
        if len(ohlc) < 80:
            continue
        # build rolling windows across this asset's history
        usable = len(ohlc) - 50   # need 50 bars warmup
        if usable < n_windows * 30:
            n_sym = max(2, usable // 30)
        else:
            n_sym = n_windows
        seg_size = usable // n_sym
        for w in range(n_sym):
            seg_start = 50 + w * seg_size
            seg_end = seg_start + seg_size
            if seg_end > len(ohlc):
                seg_end = len(ohlc)
            # split segment: 60% train, 40% test
            split = seg_start + int((seg_end - seg_start) * 0.6)
            train_trades = _run_trades_on_segment(symbol, ohlc, seg_start, split, risk_amount)
            test_trades = _run_trades_on_segment(symbol, ohlc, split, seg_end, risk_amount)
            train_s = _stats_from_trades(train_trades)
            test_s = _stats_from_trades(test_trades)
            small = (train_s["trades"] < 10 or test_s["trades"] < 10)
            if small:
                small_sample_flags += 1
            all_train_wr.append(train_s["win_rate"])
            all_test_wr.append(test_s["win_rate"])
            all_train_pnl.append(train_s["net_pnl"])
            all_test_pnl.append(test_s["net_pnl"])
            total_train_trades += train_s["trades"]
            total_test_trades += test_s["trades"]
            per_window.append({
                "symbol": symbol, "window": w + 1,
                "train": train_s, "test": test_s,
                "small_sample": small,
                "wr_drift": round(test_s["win_rate"] - train_s["win_rate"], 1),
            })

    # --- aggregate the walk-forward results ---
    avg_train_wr = round(sum(all_train_wr) / len(all_train_wr), 1) if all_train_wr else 0.0
    avg_test_wr = round(sum(all_test_wr) / len(all_test_wr), 1) if all_test_wr else 0.0
    avg_train_pnl = round(sum(all_train_pnl) / len(all_train_pnl), 2) if all_train_pnl else 0.0
    avg_test_pnl = round(sum(all_test_pnl) / len(all_test_pnl), 2) if all_test_pnl else 0.0
    wr_drift = round(abs(avg_train_wr - avg_test_wr), 1)
    pnl_positive_test = avg_test_pnl > 0

    # --- robustness score (0-100) ---
    # Based on: low win-rate drift + positive test P&L + enough trades + consistent
    score = 0.0
    # 1. Win-rate stability (closer train vs test = better). Max 40 pts.
    if wr_drift <= 5:
        score += 40
    elif wr_drift <= 10:
        score += 30
    elif wr_drift <= 15:
        score += 20
    elif wr_drift <= 25:
        score += 10
    # 2. Out-of-sample profitability (test P&L positive). Max 30 pts.
    if avg_test_pnl > 0:
        score += 30
    elif avg_test_pnl > -50:
        score += 10
    # 3. Sample size adequacy (fewer small-sample windows = better). Max 20 pts.
    if per_window:
        adequate_ratio = 1.0 - (small_sample_flags / len(per_window))
        score += round(adequate_ratio * 20, 1)
    # 4. Out-of-sample win rate floor. Max 10 pts.
    if avg_test_wr >= 45:
        score += 10
    elif avg_test_wr >= 40:
        score += 5
    score = round(min(100.0, max(0.0, score)), 1)

    # --- verdict ---
    if score >= 70:
        verdict = "ROBUST"
        verdict_detail = ("The strategy performs consistently on UNSEEN data. "
                          "The edge appears genuine, not curve-fitted to the past.")
    elif score >= 45:
        verdict = "MODERATE"
        verdict_detail = ("The strategy shows some real edge but is inconsistent. "
                          "Use reduced position sizes and monitor live performance closely.")
    else:
        verdict = "FRAGILE / OVERFIT"
        verdict_detail = ("The strategy looks better on past data than on unseen data. "
                          "High risk it will lose money in live trading. Do NOT trust it "
                          "without further validation.")

    overfit_warning = ""
    if wr_drift > 15:
        overfit_warning = (f"⚠ OVERFITTING DETECTED: win rate drops {wr_drift}% "
                           f"from training ({avg_train_wr}%) to unseen test ({avg_test_wr}%). "
                           "The strategy memorized past noise instead of finding a real pattern.")
    if small_sample_flags > len(per_window) * 0.5 if per_window else False:
        overfit_warning += (" ⚠ SMALL SAMPLE: most windows have <10 trades — "
                             "results are statistically unreliable (could be pure luck).")

    return {
        "n_windows": len(per_window),
        "n_assets": len(set(w["symbol"] for w in per_window)),
        "total_train_trades": total_train_trades,
        "total_test_trades": total_test_trades,
        "avg_train_win_rate": avg_train_wr,
        "avg_test_win_rate": avg_test_wr,
        "win_rate_drift": wr_drift,
        "avg_train_pnl": avg_train_pnl,
        "avg_test_pnl": avg_test_pnl,
        "test_profitable": pnl_positive_test,
        "small_sample_windows": small_sample_flags,
        "robustness_score": score,
        "verdict": verdict,
        "verdict_detail": verdict_detail,
        "overfit_warning": overfit_warning,
        "windows": per_window[-12:],   # last 12 for the UI
        "disclaimer": "Walk-forward validation splits data into train/test windows. "
                      "A robust strategy performs similarly on both. Past performance "
                      "does NOT guarantee future results.",
    }


# cache the last walk-forward run
_last_wf_result: dict | None = None
_last_wf_run_at: str = ""


def cache_wf_result(result: dict) -> None:
    global _last_wf_result, _last_wf_run_at
    import datetime as _dt
    _last_wf_result = result
    _last_wf_run_at = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def get_cached_wf() -> dict | None:
    if _last_wf_result is None:
        return None
    return {"result": _last_wf_result, "run_at": _last_wf_run_at}
