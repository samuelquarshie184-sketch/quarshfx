"""
Risk Governor — Feature 1: Daily Loss Limit.

Tracks realized P&L for the current trading day per user. If losses exceed
DAILY_LOSS_LIMIT_PCT of the balance baseline, auto-trade is HARD BLOCKED for
the rest of the day (until midnight UTC or a manual reset).

Also includes:
  - Consecutive Loss Circuit Breaker (3 losses = halt)
  - Position Scaling rules (scale into winners)
  - Loss Cooldown per symbol (block re-entries after stop-out)
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

from .config import get_settings
from .persistence import db

log = logging.getLogger("quarshfx.risk")
settings = get_settings()

# Symbol cooldown tracker: {symbol: timestamp_of_last_loss}
_symbol_cooldowns: dict[str, float] = {}


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def daily_realized_pnl(user_id: str = "demo") -> float:
    """Sum of P&L from trades closed TODAY for this user."""
    if not db.ready:
        return 0.0
    today_prefix = _today()
    with db._lock:
        row = db._conn.execute(
            """SELECT COALESCE(SUM(pnl), 0) AS total
               FROM trades
               WHERE status='closed' AND user_id=? AND closed LIKE ?""",
            (user_id, today_prefix + "%"),
        ).fetchone()
    return float(row["total"]) if row else 0.0


def daily_trade_count(user_id: str = "demo") -> int:
    if not db.ready:
        return 0
    today_prefix = _today()
    with db._lock:
        row = db._conn.execute(
            """SELECT COUNT(*) AS n FROM trades
               WHERE status='closed' AND user_id=? AND closed LIKE ?""",
            (user_id, today_prefix + "%"),
        ).fetchone()
    return int(row["n"]) if row else 0


def status(user_id: str = "demo", baseline: float | None = None) -> dict:
    """Return the daily risk status. is_halted=True means auto-trade is blocked."""
    base = baseline or settings.daily_loss_baseline
    pnl = daily_realized_pnl(user_id)
    loss_pct = (pnl / base * 100.0) if base > 0 else 0.0  # negative = loss
    limit = settings.daily_loss_limit_pct
    halted = loss_pct <= -limit   # loss hit the negative limit
    remaining_pct = limit + loss_pct  # how much more we can lose
    # Pro Feature: Consecutive Loss Circuit Breaker
    consecutive_losses = 0
    if db.ready:
        today_prefix = _today()
        with db._lock:
            rows = db._conn.execute(
                """SELECT pnl FROM trades WHERE status='closed' AND user_id=? ORDER BY closed DESC LIMIT 5""",
                (user_id,)
            ).fetchall()
        for row in rows:
            if float(row["pnl"]) < 0:
                consecutive_losses += 1
            else:
                break # stop counting if we hit a winner

    is_circuit_halted = consecutive_losses >= 3
    if is_circuit_halted and not halted:
        halted = True
        reason = f"HALTED: Circuit breaker triggered ({consecutive_losses} consecutive losses)"

    return {
        "user_id": user_id,
        "date": _today(),
        "baseline": round(base, 2),
        "daily_pnl": round(pnl, 2),
        "daily_pnl_pct": round(loss_pct, 2),
        "loss_limit_pct": limit,
        "remaining_pct": round(max(0.0, remaining_pct), 2),
        "remaining_amount": round(max(0.0, remaining_pct / 100.0 * base), 2),
        "is_halted": halted,
        "trades_today": daily_trade_count(user_id),
        "consecutive_losses": consecutive_losses,
        "reason": (
            f"HALTED: daily loss {abs(round(loss_pct,2))}% hit the {limit}% limit"
            if halted and not is_circuit_halted else reason if halted else "ok"
        ),
    }


def can_trade(user_id: str = "demo", baseline: float | None = None) -> tuple[bool, str]:
    """Check used by the engine before any auto-trade. Returns (allowed, reason)."""
    s = status(user_id, baseline)
    if s["is_halted"]:
        return False, s["reason"]
    return True, "ok"


def record_loss_cooldown(symbol: str) -> None:
    """Record that a symbol just hit its stop loss. Blocks re-entries for N bars."""
    _symbol_cooldowns[symbol] = time.time()
    log.info("⏸ Loss cooldown started for %s (%d bars)", symbol, settings.loss_cooldown_bars)


def is_symbol_in_cooldown(symbol: str, bar_seconds: int = 3600) -> bool:
    """Check if a symbol is still in loss cooldown.
    bar_seconds defaults to 3600 (1H chart). Cooldown = loss_cooldown_bars * bar_seconds."""
    last = _symbol_cooldowns.get(symbol)
    if not last:
        return False
    cooldown_sec = settings.loss_cooldown_bars * bar_seconds
    if (time.time() - last) >= cooldown_sec:
        del _symbol_cooldowns[symbol]
        return False
    return True


def get_position_scale_plan() -> list[dict]:
    """Return the position scaling plan: list of {step, pct, r_multiple}.
    Example: [{step:1, pct:50, r:0}, {step:2, pct:30, r:1}, {step:3, pct:20, r:2}]
    This means: enter 50% at start, add 30% at +1R profit, add 20% at +2R profit.
    """
    if not settings.position_scaling_enabled:
        return [{"step": 1, "pct": 100, "r": 0}]  # single entry, no scaling
    try:
        pcts = [float(x) for x in settings.position_scale_steps.split(",")]
        rs = [float(x) for x in settings.position_scale_r_multiples.split(",")]
        plan = []
        for i, (p, r) in enumerate(zip(pcts, rs)):
            plan.append({"step": i + 1, "pct": p, "r": r})
        return plan
    except Exception:
        return [{"step": 1, "pct": 100, "r": 0}]


def size_trade(entry: float | None, stop_loss: float | None = None,
               stake: float | None = None) -> float:
    """Notional position sizing: deploy a fixed $ stake worth of the asset.

        units = stake / entry

    This is EXACTLY what the Binance spot bridge does for live orders (it buys
    $stake worth of the coin), so a trade's demo P&L equals its live P&L — and
    it works for any account size, including Binance's ~$5 minimum order.

    `stop_loss` is accepted for signature compatibility but not used.
    Returns 0.0 when entry is missing or zero.
    """
    notional = stake if stake is not None else settings.live_trade_stake
    try:
        e = float(entry) if entry is not None else 0.0
    except (TypeError, ValueError):
        return 0.0
    if not e or e <= 0:
        return 0.0
    return notional / e
