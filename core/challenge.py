"""
PROP FIRM CHALLENGE TRACKER (v120)
===================================
Protects a paid challenge account (Funding Pips / FTMO / etc.) by tracking
every logged live trade against the challenge rules:

  - Profit target progress (green bar)
  - Max daily loss limit with early-warning at 80%
  - Max total loss with breach detection
  - Minimum trading days requirement
  - One-click setup with known-provider defaults

Data source: the manual trade log (✅/❌ taps on signal cards). Each win/loss
is valued at the configured risk-per-trade (the platform trades a pure 1:1
R:R — a win ≈ +1R, a loss ≈ −1R), or an explicit P&L if provided.

All state lives in the KV store + manual_trades table (survives redeploys).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone, timedelta

from .config import get_settings
from .persistence import db

log = logging.getLogger("quarshfx.challenge")
settings = get_settings()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# Known provider defaults (challenge phase 1). Everything is editable —
# providers change rules, so the trader should verify against their own terms.
PROVIDER_PRESETS = {
    "funding_pips": {"name": "Funding Pips (2-step Phase 1)",
                     "profit_target_pct": 8.0, "max_daily_loss_pct": 5.0,
                     "max_total_loss_pct": 10.0, "min_trading_days": 0},
    "ftmo": {"name": "FTMO (Phase 1)",
             "profit_target_pct": 10.0, "max_daily_loss_pct": 5.0,
             "max_total_loss_pct": 10.0, "min_trading_days": 0},
    "custom": {"name": "Custom",
               "profit_target_pct": 8.0, "max_daily_loss_pct": 5.0,
               "max_total_loss_pct": 10.0, "min_trading_days": 0},
}


def get_config() -> dict:
    cfg = db.get_kv("challenge_config", None) if db.ready else None
    if not cfg:
        return {}
    return cfg


def set_config(cfg: dict) -> dict:
    """Validate + persist the challenge configuration."""
    clean = {
        "provider": str(cfg.get("provider") or "custom")[:30],
        "account_size": max(0.0, float(cfg.get("account_size") or 0)),
        "profit_target_pct": max(0.0, float(cfg.get("profit_target_pct") or 8.0)),
        "max_daily_loss_pct": max(0.0, float(cfg.get("max_daily_loss_pct") or 5.0)),
        "max_total_loss_pct": max(0.0, float(cfg.get("max_total_loss_pct") or 10.0)),
        "min_trading_days": max(0, int(cfg.get("min_trading_days") or 0)),
        "risk_per_trade_pct": min(10.0, max(0.1, float(cfg.get("risk_per_trade_pct") or 1.0))),
        "start_date": str(cfg.get("start_date") or _today())[:10],
        "phase": str(cfg.get("phase") or "Phase 1")[:20],
        "active": bool(cfg.get("active", True)),
    }
    if clean["account_size"] <= 0:
        return {"error": "account size must be greater than 0"}
    if db.ready:
        db.set_kv("challenge_config", clean)
    log.info("Challenge configured: %s $%.0f target %.1f%% daily %.1f%% total %.1f%%",
             clean["provider"], clean["account_size"], clean["profit_target_pct"],
             clean["max_daily_loss_pct"], clean["max_total_loss_pct"])
    return clean


def reset() -> None:
    """Clear the challenge config AND the manual trade log (fresh start)."""
    if db.ready:
        with db._lock:
            db._conn.execute("DELETE FROM manual_trades")
        db.set_kv("challenge_config", {})


def _trades() -> list[dict]:
    if not db.ready:
        return []
    try:
        with db._lock:
            rows = db._conn.execute(
                "SELECT id, ts, date, symbol, direction, result, pnl FROM manual_trades "
                "ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def status() -> dict:
    """Full challenge status computed from the manual trade log."""
    cfg = get_config()
    if not cfg or not cfg.get("account_size"):
        return {"configured": False, "note": "Set up your challenge to start tracking."}
    acct = float(cfg["account_size"])
    risk = acct * float(cfg.get("risk_per_trade_pct", 1.0)) / 100.0
    start = str(cfg.get("start_date") or "")[:10]

    trades = [t for t in _trades() if not start or (t.get("date") or "") >= start]
    def _pnl(t: dict) -> float:
        if t.get("pnl") is not None:
            return float(t["pnl"])
        return risk if t.get("result") == "win" else -risk

    today = _today()
    today_trades = [t for t in trades if t.get("date") == today]
    today_pnl = round(sum(_pnl(t) for t in today_trades), 2)
    total_pnl = round(sum(_pnl(t) for t in trades), 2)
    wins = sum(1 for t in trades if t.get("result") == "win")
    losses = sum(1 for t in trades if t.get("result") == "loss")
    trading_days = sorted({t.get("date") for t in trades if t.get("date")})

    target_amt = round(acct * float(cfg.get("profit_target_pct", 8.0)) / 100.0, 2)
    daily_limit = round(acct * float(cfg.get("max_daily_loss_pct", 5.0)) / 100.0, 2)
    total_limit = round(acct * float(cfg.get("max_total_loss_pct", 10.0)) / 100.0, 2)

    # --- verdict chain (most severe first) ---
    if total_pnl <= -total_limit:
        verdict, vcolor = "⛔ CHALLENGE BREACHED — max total loss hit", "red"
    elif today_pnl <= -daily_limit:
        verdict, vcolor = "⛔ DAILY LOSS BREACHED — stop trading today", "red"
    elif total_pnl >= target_amt:
        if len(trading_days) >= int(cfg.get("min_trading_days", 0)):
            verdict, vcolor = "🎉 PROFIT TARGET HIT — challenge passed!", "green"
        else:
            verdict, vcolor = (f"🎯 Target hit — need {int(cfg.get('min_trading_days', 0)) - len(trading_days)}"
                               f" more trading day(s)"), "green"
    elif today_pnl <= -0.8 * daily_limit:
        verdict, vcolor = "⚠️ NEAR DAILY LIMIT — stop trading for today", "amber"
    elif total_pnl <= -0.8 * total_limit:
        verdict, vcolor = "⚠️ NEAR MAX TOTAL LOSS — one bad trade from breach", "amber"
    elif not trades:
        verdict, vcolor = "🟢 Challenge started — no trades logged yet", "gray"
    else:
        verdict, vcolor = "🟢 ON TRACK", "green"

    return {
        "configured": True,
        "config": cfg,
        "trades": [{
            "id": t["id"], "ts": t["ts"], "symbol": t["symbol"],
            "direction": t["direction"], "result": t["result"],
            "pnl": round(_pnl(t), 2),
        } for t in reversed(trades[-30:])],
        "today_pnl": today_pnl, "today_trades": len(today_trades),
        "total_pnl": total_pnl, "wins": wins, "losses": losses,
        "equity": round(acct + total_pnl, 2),
        "target_amt": target_amt,
        "target_progress_pct": round(min(100.0, total_pnl / target_amt * 100), 1) if target_amt else 0,
        "daily_limit": daily_limit,
        "daily_used_pct": round(min(100.0, max(0.0, -today_pnl) / daily_limit * 100), 1) if daily_limit else 0,
        "total_limit": total_limit,
        "loss_used_pct": round(min(100.0, max(0.0, -total_pnl) / total_limit * 100), 1) if total_limit else 0,
        "trading_days": len(trading_days),
        "min_trading_days": int(cfg.get("min_trading_days", 0)),
        "risk_per_trade": round(risk, 2),
        "verdict": verdict, "verdict_color": vcolor,
    }
