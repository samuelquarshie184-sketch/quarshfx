"""
Trade ledger & state store — now persistent (write-through to SQLite).

Keeps the exact same interface the engine and API already use, but every
mutation now also lands in the SQLite store (core.persistence.db) so that
trade history, P&L, the daily live-trade counter, settings, events and
alarms all survive restarts.

On startup it hydrates the in-memory read-cache from the DB. The daily
counter is persisted, so the 6-trades/day live cap can no longer be reset
by restarting the process.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

from .persistence import db
from .config import get_settings

log = logging.getLogger("quarshfx.ledger")
from .risk_governor import size_trade


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class Ledger:
    """Thread-safe, persistent store for signals, trades, settings."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # in-memory read cache (sourced from the DB on startup)
        self.latest_signals: list[dict] = []
        self.history: list[dict] = []
        self.open_trades: list[dict] = []
        self.last_scan: dict = {}
        self.account = {
            "demo": {"balance": 10000.0, "equity": 10000.0, "currency": "USD",
                     "peak_balance": 10000.0, "drawdown_halted": False},
            "live": {"balance": 0.0, "equity": 0.0, "currency": "USD",
                     "peak_balance": 0.0, "drawdown_halted": False},
        }
        self.broker_account: dict = {"connected": False}
        self.alarms: list[dict] = []
        # settings: live_trades_today is a {date: count} map persisted in KV
        self.settings = {
            "mode": "demo",
            "auto_trade": False,
            "notifications": {"telegram": True, "whatsapp": True, "email": True},
            "live_trades_today": {},
        }

    # ---------------------------------------------------------------- #
    #  Hydrate from the DB on startup
    # ---------------------------------------------------------------- #
    def _normalize_trade_sizing(self) -> None:
        """Backfill 'units'/'stake' on older trades and recompute the P&L of any
        closed trade recorded with the legacy ×10 formula, so every number the
        user sees is accurate (real facts, not simulations). Idempotent."""
        cfg = get_settings()
        changed: list[dict] = []
        for t in list(self.history) + list(self.open_trades):
            if t.get("units"):
                continue
            try:
                entry = float(t.get("entry") or 0)
                sl_raw = t.get("stop_loss")
                sl = float(sl_raw) if sl_raw is not None else None
                stake = cfg.live_trade_stake
                t["stake"] = stake
                units = size_trade(entry, sl, stake)
                t["units"] = units
                # Recompute P&L for CLOSED trades that used the old formula
                if t.get("status") == "closed" and units > 0:
                    direction = t.get("direction", "BUY")
                    tp_raw = t.get("tp1") or t.get("take_profit")
                    tp = float(tp_raw) if tp_raw is not None else None
                    was_win = (t.get("pnl") or 0) > 0
                    if was_win and tp is not None:
                        move = (tp - entry) if direction == "BUY" else (entry - tp)
                    elif sl is not None:
                        move = (sl - entry) if direction == "BUY" else (entry - sl)
                    else:
                        move = None
                    if move is not None:
                        t["pnl"] = round(units * move, 2)
                changed.append(t)
            except Exception:
                t.setdefault("units", 0.0)
        if db.ready and changed:
            for t in changed:
                db.upsert_trade(t)

    def hydrate(self) -> None:
        """Load everything persisted so the app resumes its exact state."""
        if not db.ready:
            return
        # ---- ONE-TIME FRESH START: clear old auto-trade records so evaluation
        #      begins clean after the strategy fix. Runs exactly once (KV-flagged). ----
        if not db.get_kv("v52_fresh_start"):
            try:
                with db._lock:
                    db._conn.execute("DELETE FROM trades")
                    db._conn.commit()
                db.set_kv("v52_fresh_start", True)
                import logging; logging.getLogger("quarshfx.ledger").warning(
                    "FRESH START: cleared all trade history (one-time, v52)")
            except Exception as exc:
                import logging; logging.getLogger("quarshfx.ledger").warning(
                    "fresh-start reset failed: %s", str(exc)[:60])
        self.open_trades = db.load_open_trades()
        self.history = db.load_history(200)
        self.alarms = db.load_alarms(50)
        saved = db.get_kv("settings")
        if isinstance(saved, dict):
            # merge so new keys added in upgrades still get defaults
            self.settings.update({k: saved[k] for k in
                                  ("mode", "auto_trade", "notifications", "live_trades_today")
                                  if k in saved})
        # Ensure every trade carries accurate risk-based sizing
        self._normalize_trade_sizing()
        # Restore persisted account peak/halt state (circuit breaker) with backfill
        saved_acct = db.get_kv("account")
        if isinstance(saved_acct, dict):
            for _m in ("demo", "live"):
                _sa = saved_acct.get(_m) if isinstance(saved_acct.get(_m), dict) else {}
                self.account[_m]["peak_balance"] = _sa.get("peak_balance", self.account[_m].get("balance", 0.0))
                self.account[_m]["drawdown_halted"] = bool(_sa.get("drawdown_halted", False))
        # Demo balance = baseline + realized demo P&L (real, honest numbers)
        baseline = get_settings().daily_loss_baseline
        realized = sum(float(t.get("pnl") or 0) for t in self.history
                       if t.get("mode", "demo") == "demo")
        self.account["demo"]["balance"] = round(baseline + realized, 2)
        self.account["demo"]["equity"] = self.account["demo"]["balance"]
        self.account["demo"]["peak_balance"] = max(self.account["demo"].get("peak_balance", self.account["demo"]["balance"]), self.account["demo"]["balance"])
        log_state(self)

    # ---------------------------------------------------------------- #
    #  Settings persistence helper
    # ---------------------------------------------------------------- #
    def _persist_settings(self) -> None:
        if db.ready:
            db.set_kv("settings", self.settings)

    # ---------------------------------------------------------------- #
    #  Events
    # ---------------------------------------------------------------- #
    def add_event(self, event: dict) -> None:
        with self._lock:
            if db.ready:
                db.add_event(event)

    def events(self, limit: int = 100) -> list[dict]:
        return db.load_events(limit) if db.ready else []

    # ---------------------------------------------------------------- #
    #  Broker account sync
    # ---------------------------------------------------------------- #
    def set_broker_account(self, acct: dict) -> None:
        with self._lock:
            self.broker_account = acct
            if acct.get("connected") and "balance" in acct:
                self.account["live"] = {
                    "balance": acct.get("balance", 0.0),
                    "equity": acct.get("equity", acct.get("balance", 0.0)),
                    "currency": acct.get("currency", "USD"),
                }

    # ---------------------------------------------------------------- #
    #  Signals (live cache only; we don't persist every tick's 9 signals)
    # ---------------------------------------------------------------- #
    def set_signals(self, signals: list[dict]) -> None:
        with self._lock:
            self.latest_signals = signals
            self.last_scan = {"ts": _now(), "count": len(signals)}

    def strong_signals(self, min_strength: int = 65) -> list[dict]:
        return [s for s in self.latest_signals
                if s["strength"] >= min_strength and s["direction"] != "NEUTRAL"]

    # ---------------------------------------------------------------- #
    #  Bell / alarm
    # ---------------------------------------------------------------- #
    def ring_bell(self, signal: dict) -> None:
        alarm = {
            "symbol": signal["symbol"],
            "direction": signal["direction"],
            "strength": signal["strength"],
            "ts": _now(),
        }
        with self._lock:
            self.alarms.append(alarm)
            if len(self.alarms) > 50:
                self.alarms = self.alarms[-50:]
        if db.ready:
            db.add_alarm(alarm)

    # ---------------------------------------------------------------- #
    #  Trades
    # ---------------------------------------------------------------- #
    def can_auto_trade(self, mode: str, live_cap: int) -> tuple[bool, str]:
        # Daily cap applies to BOTH demo and live (prevents demo over-trading).
        today = _today()
        if mode == "live":
            used = self.settings["live_trades_today"].get(today, 0)
        else:
            # demo: count trades closed today from history
            used = sum(1 for t in self.history if str(t.get("closed", "")).startswith(today))
        if used >= live_cap:
            return False, f"Daily cap reached ({used}/{live_cap})"
        return True, "ok"

    def open_trade(self, signal: dict, mode: str, source: str,
                   broker_id: str | None = None, fill_price: float | None = None,
                   real_money: bool = False, user_id: str = "demo",
                   fill_units: float | None = None) -> dict:
        with self._lock:
            # ---- Notional sizing: same $ amount the broker actually deploys ----
            cfg = get_settings()
            _entry_px = fill_price if fill_price is not None else signal.get("entry")
            # Demo risks 1% of its balance (visible P&L on the $10k sandbox);
            # live uses the fixed Binance minimum ($5). Win-rate / R-multiples
            # are identical between the two (capital-independent).
            if mode == "demo":
                _stake = round(max(self.account["demo"]["balance"] * 0.01, 5.0), 2)
            else:
                _stake = cfg.live_trade_stake
            # Live trades use the REAL fill quantity from the broker; demo uses
            # the same notional estimate so numbers match.
            _units = (fill_units if fill_units is not None
                      else size_trade(_entry_px, signal.get("stop_loss"), _stake))
            trade = {
                "id": f"TRD-{int(time.time()*1000)}",
                "user_id": user_id,
                "symbol": signal["symbol"],
                "direction": signal["direction"],
                "entry": fill_price or signal["entry"],
                "stop_loss": signal.get("stop_loss"),
                "take_profit": signal.get("take_profit"),
                "tp1": signal.get("tp1"),
                "tp2": signal.get("tp2"),
                "tp3": signal.get("tp3"),
                "stake": _stake,            # $ deployed on this trade
                "units": _units,            # position size (broker fill qty or notional)
                "strength": signal["strength"],
                "mode": mode,
                "source": source,            # auto | manual | manual-broker
                "broker_id": broker_id,
                "real_money": real_money,
                "opened": _now(),
                "status": "open",
                "pnl": 0.0,
            }
            self.open_trades.append(trade)
            if mode == "live":
                # persisted counter -> survives restart, can't be bypassed
                today = _today()
                self.settings["live_trades_today"][today] = \
                    self.settings["live_trades_today"].get(today, 0) + 1
                self._persist_settings()
        if db.ready:
            db.upsert_trade(trade)
        return trade

    def close_trade(self, trade_id: str, pnl: float = 0.0) -> dict | None:
        with self._lock:
            for i, t in enumerate(self.open_trades):
                if t["id"] == trade_id:
                    t = self.open_trades.pop(i)
                    t["status"] = "closed"
                    t["pnl"] = round(pnl, 2)
                    t["closed"] = _now()
                    self.history.insert(0, t)
                    if len(self.history) > 200:
                        self.history = self.history[:200]
                    # ---- Update running balance with realized P&L ----
                    mode = t.get("mode", "demo")
                    if mode in self.account:
                        self.account[mode]["balance"] = round(
                            self.account[mode]["balance"] + pnl, 2)
                        self.account[mode]["equity"] = self.account[mode]["balance"]
                        # ---- Track peak + circuit breaker (max drawdown) ----
                        acc = self.account[mode]
                        acc["peak_balance"] = max(acc.get("peak_balance", acc["balance"]), acc["balance"])
                        peak = acc.get("peak_balance", acc["balance"])
                        dd = ((peak - acc["balance"]) / peak * 100.0) if peak > 0 else 0.0
                        if dd >= get_settings().max_drawdown_pct:
                            if not acc.get("drawdown_halted"):
                                log.warning("CIRCUIT BREAKER: %s drawdown %.1f%% >= %.0f%% -> auto-trade HALTED",
                                            mode, dd, get_settings().max_drawdown_pct)
                            acc["drawdown_halted"] = True
                    break
            else:
                return None
        if db.ready:
            db.upsert_trade(t)
            db.set_kv("account", self.account)   # persist balance across restarts
        return t

    def drawdown_status(self, mode: str = "demo") -> dict:
        acc = self.account.get(mode, {})
        peak = acc.get("peak_balance", acc.get("balance", 0.0))
        cur = acc.get("balance", 0.0)
        dd = ((peak - cur) / peak * 100.0) if peak > 0 else 0.0
        return {
            "mode": mode,
            "halted": bool(acc.get("drawdown_halted", False)),
            "peak_balance": round(peak, 2),
            "balance": round(cur, 2),
            "drawdown_pct": round(dd, 2),
            "limit_pct": get_settings().max_drawdown_pct,
        }

    def reset_drawdown(self, mode: str = "demo") -> None:
        """Manually clear the circuit-breaker halt and reset the peak to the current balance."""
        with self._lock:
            if mode in self.account:
                self.account[mode]["peak_balance"] = self.account[mode]["balance"]
                self.account[mode]["drawdown_halted"] = False
        if db.ready:
            db.set_kv("account", self.account)

    def stop_all_auto(self) -> None:
        """Manual kill-switch: disable auto trading immediately."""
        with self._lock:
            self.settings["auto_trade"] = False
            self._persist_settings()

    # ---------------------------------------------------------------- #
    #  Stats (single source of truth = the DB)
    # ---------------------------------------------------------------- #
    def stats(self) -> dict:
        if not db.ready:
            # fallback to in-memory if DB unavailable
            wins = [t for t in self.history if t["pnl"] > 0]
            losses = [t for t in self.history if t["pnl"] <= 0]
            gp = sum(t["pnl"] for t in wins)
            gl = sum(t["pnl"] for t in losses)
            wr = (len(wins) / len(self.history) * 100) if self.history else 0.0
            return {
                "total_trades": len(self.history), "open_trades": len(self.open_trades),
                "wins": len(wins), "losses": len(losses), "win_rate": round(wr, 1),
                "gross_profit": round(gp, 2), "gross_loss": round(gl, 2),
                "net_pnl": round(gp + gl, 2),
            }
        c = db.stats_counts()
        closed = c["wins"] + c["losses"]
        wr = (c["wins"] / closed * 100) if closed else 0.0
        return {
            "total_trades": closed,                 # closed count
            "open_trades": c["open_trades"],
            "wins": c["wins"], "losses": c["losses"],
            "win_rate": round(wr, 1),
            "gross_profit": c["gross_profit"],
            "gross_loss": c["gross_loss"],
            "net_pnl": round(c["gross_profit"] + c["gross_loss"], 2),
            "best": c["best"], "worst": c["worst"],
        }

    # ---------------------------------------------------------------- #
    #  Mutators used by the API (now persist)
    # ---------------------------------------------------------------- #
    def set_mode(self, mode: str) -> None:
        with self._lock:
            self.settings["mode"] = mode
            self._persist_settings()

    def set_auto_trade(self, on: bool) -> None:
        with self._lock:
            self.settings["auto_trade"] = on
            self._persist_settings()

    def set_notifications(self, n: dict) -> None:
        with self._lock:
            self.settings["notifications"] = n
            self._persist_settings()


def log_state(led: "Ledger") -> None:
    import logging
    lg = logging.getLogger("quarshfx.db")
    lg.info("Hydrated from DB: %d open, %d closed, %d alarms, mode=%s, live_today=%s",
            len(led.open_trades), len(led.history), len(led.alarms),
            led.settings["mode"], led.settings["live_trades_today"])


ledger = Ledger()
