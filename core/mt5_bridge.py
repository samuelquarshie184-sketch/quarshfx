"""
XM / MT5 AUTO-EXECUTION BRIDGE (v128)
=====================================
Executes focus-pair signals on the owner's XM MT5 account via a polling
Expert Advisor (QUARSHFX_EA.mq5). The server NEVER touches the broker
directly — it queues commands; the EA polls, executes, and reports back.

SAFETY ARCHITECTURE (every layer has a reason):
  1. Disabled by default (MT5_BRIDGE_ENABLED=false) — deliberate opt-in
  2. Server-side gates BEFORE a command is ever queued:
       - Live Guard lockouts (2 losses/day, 4/week) — auto-trading STOPS
       - Focus pairs only (AUD/USD, USD/JPY + tracker-promoted)
       - Market must be open
       - One command per symbol per 4 hours + no open EA position on it
       - Daily command cap
  3. Mode: "confirm" (default) = Telegram button tap required per trade;
           "auto" = fire automatically when all gates pass
  4. EA-side limits: risk % sizing from the REAL account balance, hard max
     lots, symbol allowlist, magic number, HALT = close all + stop
  5. All commands/results persisted (kv) — full audit trail

Protocol (pipe-delimited — trivial to parse in MQL5):
  GET /api/mt5/pending?token=...  ->  "id|SYMBOL|BUY|sl|tp" per line,
                                      "HALT" if halted, else "EMPTY"
  POST /api/mt5/result            ->  "id|ticket|symbol|direction|lots|entry|status|pnl"
                                      status: filled / closed / error
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from .config import get_settings
from .persistence import db

log = logging.getLogger("quarshfx.mt5")
settings = get_settings()

_CMD_TTL = 4 * 3600            # a queued command expires after 4h if never executed
_CMD_PER_SYMBOL_COOLDOWN = 4 * 3600


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ #
#  State helpers (kv-backed)
# ------------------------------------------------------------------ #
def _get_state() -> dict:
    saved = db.get_kv("mt5_state", None) if db.ready else None
    return saved or {
        "queue": [],            # [{id, symbol, direction, sl, tp, ts}]
        "history": [],          # last 50 executed/reported commands
        "ea_open": [],          # open positions reported by the EA
        "last_heartbeat": 0.0,
        "halted": False,
        "daily_count": {},      # {date: n}
    }


def _set_state(st: dict) -> None:
    if db.ready:
        db.set_kv("mt5_state", st)


def status() -> dict:
    st = _get_state()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return {
        "enabled": bool(settings.mt5_bridge_enabled and settings.mt5_bridge_token),
        "mode": settings.auto_execute_mode,
        "halted": st.get("halted", False),
        "queued": len(st.get("queue", [])),
        "today_commands": st.get("daily_count", {}).get(today, 0),
        "ea_connected": (time.time() - st.get("last_heartbeat", 0.0)) < 120,
        "last_heartbeat_age_sec": int(time.time() - st.get("last_heartbeat", 0.0))
        if st.get("last_heartbeat") else None,
        "ea_open": st.get("ea_open", []),
        "history": st.get("history", [])[-10:],
    }


def set_halt(halt: bool) -> None:
    st = _get_state()
    st["halted"] = bool(halt)
    _set_state(st)
    log.warning("MT5 BRIDGE %s", "HALTED" if halt else "resumed")


# ------------------------------------------------------------------ #
#  Gate check + queue
# ------------------------------------------------------------------ #
def can_queue(symbol: str, direction: str, market_open: bool = True) -> tuple[bool, str]:
    """Every reason a command would be refused — checked BEFORE queueing."""
    if not (settings.mt5_bridge_enabled and settings.mt5_bridge_token):
        return False, "bridge disabled"
    if not settings.mt5_bridge_token:
        return False, "no bridge token"
    if direction not in ("BUY", "SELL"):
        return False, "bad direction"
    try:
        from .live_guard import focus_pairs
        if symbol not in focus_pairs():
            return False, f"{symbol} not a focus pair"
    except Exception:
        return False, "focus pairs unavailable"
    if not market_open:
        return False, "market closed"
    st = _get_state()
    if st.get("halted"):
        return False, "halted (kill switch)"
    from .live_guard import guard
    gs = guard.manual_status()
    if gs.get("locked_week"):
        return False, "weekly loss limit"
    if gs.get("locked_day"):
        return False, "daily loss limit"
    # one open EA position per symbol
    if any(p.get("symbol") == symbol for p in st.get("ea_open", [])):
        return False, f"EA already holds {symbol}"
    # cooldown per symbol (avoid re-queuing a persisting signal).
    # v132: commands that ERRORED never traded — they don't count toward cooldown
    for c in st.get("history", []):
        if (c.get("symbol") == symbol and c.get("queued_ts")
                and c.get("state") not in ("error",)
                and time.time() - c.get("queued_ts", 0) < _CMD_PER_SYMBOL_COOLDOWN):
            return False, "symbol cooldown (4h)"
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if st.get("daily_count", {}).get(today, 0) >= settings.mt5_max_daily_commands:
        return False, "daily command cap"
    return True, "ok"


def queue_command(symbol: str, direction: str, sl: float, tp: float,
                  market_open: bool = True, source: str = "auto") -> tuple[bool, str]:
    """Gate-check then queue an execution command for the EA."""
    ok, reason = can_queue(symbol, direction, market_open)
    if not ok:
        log.info("MT5 queue REFUSED %s %s: %s", direction, symbol, reason)
        return False, reason
    st = _get_state()
    cmd = {
        "id": str(int(time.time() * 1000)),
        "symbol": symbol, "direction": direction,
        "sl": float(sl), "tp": float(tp),
        "ts": _now_iso(), "queued_ts": time.time(), "source": source,
    }
    st["queue"].append(cmd)
    st.setdefault("daily_count", {})
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    st["daily_count"][today] = st["daily_count"].get(today, 0) + 1
    st["history"].append({**cmd, "state": "queued"})
    st["history"] = st["history"][-50:]
    _set_state(st)
    log.info("MT5 QUEUED %s %s sl=%s tp=%s (%s)", direction, symbol, sl, tp, source)
    return True, "queued"


def pending_commands(token: str) -> str:
    """EA poll: returns the pipe protocol (and records the heartbeat)."""
    if token != settings.mt5_bridge_token:
        return "DENIED"
    st = _get_state()
    st["last_heartbeat"] = time.time()
    now = time.time()
    fresh = []
    lines = []
    for c in st.get("queue", []):
        if now - c.get("queued_ts", 0) > _CMD_TTL:
            continue                              # expired — never executed
        if not c.get("delivered"):
            lines.append(f"{c['id']}|{c['symbol']}|{c['direction']}|{c['sl']}|{c['tp']}")
            c["delivered"] = True
        fresh.append(c)
    st["queue"] = fresh
    _set_state(st)
    if st.get("halted"):
        return "HALT"
    if lines:
        return "\n".join(lines)
    return "EMPTY"


def report_result(token: str, body: str) -> dict:
    """EA reports: fills, closures, errors, and its open positions.
    Format (lines): 'open|SYMBOL|ticket' and
    'cmd|id|ticket|symbol|direction|lots|entry|status|pnl'"""
    if token != settings.mt5_bridge_token:
        return {"ok": False, "error": "denied"}
    st = _get_state()
    st["last_heartbeat"] = time.time()
    out = {"ok": True, "logged": 0}
    for line in (body or "").splitlines():
        parts = [p.strip() for p in line.split("|")]
        if not parts:
            continue
        if parts[0] == "open" and len(parts) >= 3:
            st.setdefault("ea_open", [])
            if not any(p.get("ticket") == parts[2] for p in st["ea_open"]):
                st["ea_open"].append({"symbol": parts[1], "ticket": parts[2]})
            continue
        if parts[0] != "cmd" or len(parts) < 8:
            continue
        # protocol: cmd|id|ticket|symbol|direction|lots|[entry]|status|pnl
        # (entry optional — parse from the end so both 8- and 9-field lines work)
        cid, ticket, symbol, direction, lots = parts[1], parts[2], parts[3], parts[4], parts[5]
        entry = parts[6] if len(parts) >= 9 else ""
        state, pnl = parts[-2], parts[-1]
        try:
            pnl_f = float(pnl)
        except Exception:
            pnl_f = 0.0
        for h in st.get("history", []):
            if h.get("id") == cid:
                h["state"] = state
                h["ticket"] = ticket
                h["lots"] = lots
                h["fill"] = entry
                h["pnl"] = pnl_f
                h["reported_ts"] = time.time()
        if state == "error":
            # keep the EA's error text for diagnosis (it rides the last field)
            for h in st.get("history", []):
                if h.get("id") == cid:
                    h["error_msg"] = str(pnl)
        if state == "closed":
            # position closed (TP1 or SL) -> log to the manual ledger
            try:
                from .live_guard import guard
                guard.log_manual(symbol, direction, "win" if pnl_f > 0 else "loss", pnl=pnl_f)
                # remove from ea_open
                st["ea_open"] = [p for p in st.get("ea_open", []) if p.get("ticket") != ticket]
                log.info("MT5 CLOSED %s %s pnl=%.2f", symbol, direction, pnl_f)
            except Exception as exc:
                log.warning("mt5 close logging failed: %s", str(exc)[:50])
        out["logged"] += 1
    st["history"] = st["history"][-50:]
    _set_state(st)
    return out
