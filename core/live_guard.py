"""
LIVE GUARD — real-account protection + live edge measurement (v116)
====================================================================
Built after the owner lost $100 in one week of manual live trading.
Root causes identified from the post-mortem:
  1. Most losing trades were the owner's OWN calls, not bot signals
  2. Stake was too large ($20+ per trade on a small account)
  3. Market-order entries on a pair whose backtested edge REQUIRES a
     limit-order pullback entry (GBP/USD)

This module provides four things:

  A. SIGNAL VERDICTS — every signal served to the dashboard gets an honest
     "is this safe to copy live" verdict (grade + session + news window +
     entry-style). Signals are never hidden — only labelled (Option B).

  B. LOSS CIRCUIT BREAKER FOR MANUAL TRADING — the trader logs each live
     result with one tap (✅/❌ on the signal card). After N losses in a
     day (default 2) or M in a week (default 4) the dashboard shows a
     hard STOP banner. This is the discipline that saves real accounts.

  C. LIVE EDGE TRACKER — every emitted signal is recorded and its outcome
     resolved automatically against real prices (TP1 = +1R win, SL = -1R
     loss). After ~20+ resolved signals per pair this shows the REAL live
     profit factor vs the backtest — no guesswork, no hoping.

  D. RISK-FIRST POSITION SIZER — balance + risk % + SL distance → lot
     size. Never size a trade by gut feeling again.

All DB access uses the shared persistence connection + lock (same pattern
as the rest of the codebase). Every method is defensive: any failure is
non-fatal and logged, never crashes the scan loop.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone, timedelta

from .config import get_settings
from .persistence import db

log = logging.getLogger("quarshfx.live_guard")
settings = get_settings()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# v116 HONEST EVIDENCE TABLE — cost-adjusted backtests (NET of realistic
# Exness round-trip spreads), run with the live-faithful configuration
# (200-bar lookback exactly like the deployed data engine, MR routing,
# pullback limit fills, next-bar-open entries, one position per pair).
#
#   net_pf_60d : 60-day 15-min window, after costs
#   net_pf_2y  : 2-year 1-hour robustness check, after costs (MR pairs only)
#
# KEY FINDING (2026-09-05): after realistic costs, NO pair currently has a
# robust, time-stable edge. The old "proven pairs" PF 1.2-1.59 figures were
# produced by a backtest config that did NOT match the live engine (full
# expanding history instead of the 200-bar lookback live uses) and charged
# no trading costs. The numbers below are what live copying would actually
# have achieved. The Live Edge Tracker measures this going forward with
# real prices — a pair becomes LIVE-RECOMMENDED only when its tracked live
# PF confirms an edge (>= 1.15 over 20+ resolved signals).
# v119 update: completed honest testing of the ENTIRE universe (EUR/USD, all
# remaining cryptos, all 6 stocks). Everything outside AUD/USD + USD/JPY loses
# after realistic costs. Stock tests used 0.15%-of-price CFD costs (Headway-like).
PAIR_EVIDENCE = {
    "AUD/USD": {"net_pf_60d": 0.79, "net_pf_2y": 2.02, "engine": "MR + EMA-200 + daily EMA-20 (top-down)",
                "status": "v126: MR confirmed by BOTH the 1h EMA-200 and the daily EMA-20 trend. 2y net PF 2.02, split halves 1.83/1.75 — most consistent config tested. The 60d window was an outlier (strong downtrend). Confirming live…"},
    "USD/JPY": {"net_pf_60d": 1.56, "net_pf_2y": 1.15, "engine": "MR + EMA-200 + daily EMA-20 (top-down)",
                "status": "v126: 2y 1.15 (halves mixed 1.35/0.95) — thin, half size at most"},
    "XAU/USD": {"net_pf_60d": None, "net_pf_2y": 1.21, "engine": "D1 RSI(2) dip-buyer + DXY filter",
                "status": "v131 EARNED place: 20-year backtest, 336 trades, 68% WR, net PF 1.21 (halves 1.09/1.38); weak-dollar filter lifts it to 1.30 (1.57/1.05). Long-only, ~1-2 signals/month, exit at the 5-day average"},
    "USD/CAD": {"net_pf_60d": 0.91, "net_pf_2y": None, "engine": "trend",
                "status": "no after-cost edge — paper only"},
    "EUR/USD": {"net_pf_60d": 0.85, "net_pf_2y": None, "engine": "trend",
                "status": "confirmed loser after costs — display only"},
    "GBP/USD": {"net_pf_60d": 0.39, "net_pf_2y": None, "engine": "trend+pullback",
                "status": "no after-cost edge — paper only (market entry: 0.89)"},
    "USD/CHF": {"net_pf_60d": 0.41, "net_pf_2y": None, "engine": "trend+pullback",
                "status": "no after-cost edge — paper only"},
    "XAG/USD": {"net_pf_60d": 0.51, "net_pf_2y": None, "engine": "trend+pullback",
                "status": "no after-cost edge — paper only"},
    "BTC/USD": {"net_pf_60d": 0.31, "net_pf_2y": None, "engine": "trend+pullback",
                "status": "worst pair — spread eats the edge. Display only"},
    "ETH/USD": {"net_pf_60d": 0.30, "net_pf_2y": None, "engine": "trend",
                "status": "worst pair — spread eats the edge. Display only"},
    "SOL/USD": {"net_pf_60d": 0.59, "net_pf_2y": None, "engine": "trend",
                "status": "no after-cost edge — display only"},
    "BNB/USD": {"net_pf_60d": 0.37, "net_pf_2y": None, "engine": "trend",
                "status": "no after-cost edge — display only"},
    "XRP/USD": {"net_pf_60d": 0.46, "net_pf_2y": None, "engine": "trend",
                "status": "no after-cost edge — display only"},
    "DOGE/USD": {"net_pf_60d": 0.23, "net_pf_2y": None, "engine": "trend",
                 "status": "no after-cost edge — display only"},
    "AAPL": {"net_pf_60d": 0.67, "net_pf_2y": 0.48, "engine": "trend (stock)",
             "status": "loses with realistic CFD costs — paper only"},
    "TSLA": {"net_pf_60d": 2.89, "net_pf_2y": 0.56, "engine": "trend (stock)",
             "status": "60d spike was small-sample noise — 2y loses with CFD costs. Paper only"},
    "NVDA": {"net_pf_60d": 0.46, "net_pf_2y": None, "engine": "trend (stock)",
             "status": "no after-cost edge — paper only"},
    "MSFT": {"net_pf_60d": 0.55, "net_pf_2y": None, "engine": "trend (stock)",
             "status": "no after-cost edge — paper only"},
    "AMZN": {"net_pf_60d": 1.31, "net_pf_2y": 0.54, "engine": "trend (stock)",
             "status": "60d spike was small-sample noise — 2y loses with CFD costs. Paper only"},
    "GOOGL": {"net_pf_60d": 1.89, "net_pf_2y": 0.74, "engine": "trend (stock)",
              "status": "60d spike was small-sample noise — 2y loses with CFD costs. Paper only"},
}

# Pairs whose live-tracked PF has CONFIRMED an after-cost edge. A pair is
# auto-added to this recommendation when edge_report sees live_pf >= 1.15
# over 20+ resolved signals. Currently empty — that is the honest truth.
LIVE_RECOMMENDED: set = set()


def focus_pairs() -> set:
    """The tradable set: MR candidates + the Gold D1 Dip-Buyer (v131, earned
    via 20-year backtest) + anything the Live Edge tracker has auto-promoted.
    Single source of truth for the Focus tab AND the alert/auto-exec filter."""
    base = {"AUD/USD", "USD/JPY", "XAU/USD"}
    return base | LIVE_RECOMMENDED

# Typical ROUND-TRIP trading cost per instrument (spread, in price units).
# Exness standard-account ballpark values — the owner should compare with the
# live spread shown in his terminal and we will tune these numbers.
SPREADS = {
    "EUR/USD": 0.00012, "GBP/USD": 0.00014, "USD/JPY": 0.012,
    "USD/CHF": 0.00016, "AUD/USD": 0.00013, "USD/CAD": 0.00017,
    "XAU/USD": 0.25, "XAG/USD": 0.028,
    # crypto: ~0.10% of price (Exchange taker fee + half spread)
    "BTC/USD": -0.001, "ETH/USD": -0.0012, "SOL/USD": -0.0015,
}

_CRYPTO_SYMBOLS = {"BTC/USD", "ETH/USD", "SOL/USD", "BNB/USD", "XRP/USD", "DOGE/USD"}


class LiveGuard:
    """Capital protection for manual live trading + live edge measurement."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._news_cache: dict = {}
        self._news_ts: float = 0.0

    # ================================================================ #
    #  A. SIGNAL VERDICTS (annotation served with /api/signals)
    # ================================================================ #
    async def annotate(self, signals: list[dict]) -> list[dict]:
        """Attach live-verdict fields to COPIES of the signal dicts.

        Adds: live_verdict, live_verdict_color, entry_instruction (pullback
        pairs), guard_lock (when a loss limit is tripped).
        """
        st = self.manual_status()
        news = await self._news_window()
        out: list[dict] = []
        for s in signals:
            try:
                d = dict(s)
            except Exception:
                out.append(s)
                continue
            try:
                sym = str(d.get("symbol") or "")
                grade = str(d.get("grade") or "C")
                direction = str(d.get("direction") or "NEUTRAL")
                kind = str(d.get("kind") or "forex")

                if direction == "NEUTRAL":
                    verdict, color = "⚪ INFO ONLY — no trade", "gray"
                elif grade == "C":
                    verdict, color = "🔴 NOT FOR LIVE — C grade, skip this", "red"
                else:
                    currencies = [c for c in sym.split("/") if c]
                    if kind == "stock":
                        currencies = ["USD"]
                    nmin = None
                    for c in currencies:
                        if c in news:
                            m = news[c]
                            if nmin is None or m < nmin:
                                nmin = m
                    if nmin is not None:
                        verdict, color = f"⛔ HIGH-IMPACT NEWS IN {nmin} MIN — DO NOT ENTER", "red"
                    elif not d.get("market_open", True) and kind != "crypto":
                        verdict, color = "⚪ MARKET CLOSED — reference only", "gray"
                    elif kind in ("forex", "metal") and not self._session_ok():
                        verdict, color = "🟡 OFF-SESSION — higher risk, half size or skip", "amber"
                    elif grade == "A+":
                        verdict, color = "🟢 BEST SETUP — safe to copy", "green"
                    elif grade == "A":
                        verdict, color = "🟢 SAFE TO COPY", "green"
                    else:
                        verdict, color = "🟠 CAUTION — B grade, half size only", "amber"

                if d.get("entry_mode") == "pullback" and direction != "NEUTRAL":
                    d["entry_instruction"] = (
                        "PLACE A LIMIT ORDER at the ⭐ pullback price and WAIT for it to fill. "
                        "Do NOT buy/sell at market on this pair — the backtested edge only "
                        "exists with limit entries (market entry tested much worse)."
                    )
                # honest per-pair evidence line (cost-adjusted backtest)
                if direction != "NEUTRAL":
                    ev = PAIR_EVIDENCE.get(sym)
                    rec = sym in LIVE_RECOMMENDED
                    if ev:
                        d["evidence"] = (
                            f"Evidence: 60d net PF {ev['net_pf_60d']}"
                            + (f" · 2y net PF {ev['net_pf_2y']}" if ev.get("net_pf_2y") is not None else "")
                            + f" — {ev['status']}" + (" · 🟢 LIVE-RECOMMENDED" if rec else "")
                        )
                    elif not rec:
                        d["evidence"] = "Evidence: no cost-adjusted backtest for this pair — treat as paper trade"
                    # honest verdict downgrade when no confirmed live edge
                    if not rec and verdict.startswith("🟢"):
                        verdict = verdict.split("—")[0].rstrip() + " — tiny/paper size (edge unproven)"
                if st.get("locked_week"):
                    d["guard_lock"] = "week"
                elif st.get("locked_day"):
                    d["guard_lock"] = "day"

                d["live_verdict"] = verdict
                d["live_verdict_color"] = color
                out.append(d)
            except Exception:
                out.append(s)
        return out

    @staticmethod
    def _session_ok() -> bool:
        """Best trading window for forex/metals: London session 8-17 UTC
        (same gate the bot's auto-trade layer uses)."""
        now = datetime.now(timezone.utc)
        return now.weekday() < 5 and 8 <= now.hour < 17

    async def _news_window(self) -> dict:
        """{currency: minutes_until_high_impact_event} for events in the
        next 30 minutes. Cached 5 minutes to stay light."""
        now = time.time()
        if self._news_ts and (now - self._news_ts) < 300:
            return self._news_cache
        out: dict = {}
        try:
            from .economic_calendar import upcoming_high_impact
            events = await upcoming_high_impact(hours_ahead=1)
            for e in events or []:
                try:
                    if str(e.get("impact") or "").lower() != "high":
                        continue
                    cur = str(e.get("country") or "").upper()
                    mins = e.get("in")
                    if cur and isinstance(mins, (int, float)) and 0 <= mins <= 30:
                        if cur not in out or mins < out[cur]:
                            out[cur] = int(mins)
                except Exception:
                    continue
        except Exception as exc:
            log.warning("news window fetch failed (non-fatal): %s", str(exc)[:60])
        self._news_cache = out
        self._news_ts = now
        return out

    # ================================================================ #
    #  B. MANUAL TRADE LOG + LOSS CIRCUIT BREAKER
    # ================================================================ #
    def is_enabled(self) -> bool:
        if not db.ready:
            return bool(settings.live_guard_enabled)
        v = db.get_kv("live_guard_enabled", None)
        return bool(v) if v is not None else bool(settings.live_guard_enabled)

    def set_enabled(self, enabled: bool) -> None:
        if db.ready:
            db.set_kv("live_guard_enabled", bool(enabled))

    def log_manual(self, symbol: str, direction: str, result: str,
                   stake: float | None = None, note: str = "",
                   pnl: float | None = None) -> dict:
        """Record the outcome of a manually-copied live trade (one tap)."""
        result = str(result or "").lower().strip()
        if result not in ("win", "loss"):
            return {"error": "result must be 'win' or 'loss'"}
        if db.ready:
            try:
                with db._lock:
                    db._conn.execute(
                        "INSERT INTO manual_trades(ts, date, symbol, direction, result, stake, note, pnl) "
                        "VALUES (?,?,?,?,?,?,?,?)",
                        (_now(), _today(), str(symbol)[:20], str(direction)[:6],
                         result, float(stake) if stake else None, str(note)[:200],
                         float(pnl) if pnl is not None else None),
                    )
                    db._conn.execute(
                        "DELETE FROM manual_trades WHERE id NOT IN "
                        "(SELECT id FROM manual_trades ORDER BY id DESC LIMIT 500)"
                    )
                log.info("MANUAL TRADE LOGGED: %s %s -> %s", symbol, direction, result.upper())
            except Exception as exc:
                log.warning("manual trade insert failed: %s", str(exc)[:60])
        return self.manual_status()

    def delete_manual(self, trade_id: int) -> bool:
        """Delete a mis-logged manual trade (challenge accuracy)."""
        if not db.ready:
            return False
        try:
            with db._lock:
                cur = db._conn.execute("DELETE FROM manual_trades WHERE id=?", (int(trade_id),))
            return bool(cur.rowcount)
        except Exception as exc:
            log.warning("manual delete failed: %s", str(exc)[:60])
            return False

    def manual_list(self, limit: int = 50) -> list[dict]:
        if not db.ready:
            return []
        try:
            with db._lock:
                rows = db._conn.execute(
                    "SELECT id, ts, symbol, direction, result, stake, note, pnl FROM manual_trades "
                    "ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []

    def manual_reset(self) -> None:
        """Clear the manual trade log (owner action after review)."""
        if db.ready:
            try:
                with db._lock:
                    db._conn.execute("DELETE FROM manual_trades")
            except Exception as exc:
                log.warning("manual reset failed: %s", str(exc)[:60])

    def manual_status(self) -> dict:
        """Daily/weekly loss counters + lockout flags for the STOP banner."""
        dl = int(settings.live_guard_daily_loss_limit)
        wl = int(settings.live_guard_weekly_loss_limit)
        daily_losses = weekly_losses = daily_trades = weekly_trades = 0
        recent: list[dict] = []
        if db.ready:
            try:
                week_start = (datetime.now(timezone.utc) - timedelta(days=6)).strftime("%Y-%m-%d")
                with db._lock:
                    row = db._conn.execute(
                        "SELECT COUNT(*) AS n FROM manual_trades "
                        "WHERE date=? AND result='loss'", (_today(),)).fetchone()
                    daily_losses = int(row["n"] or 0)
                    row = db._conn.execute(
                        "SELECT COUNT(*) AS n FROM manual_trades "
                        "WHERE date>=? AND result='loss'", (week_start,)).fetchone()
                    weekly_losses = int(row["n"] or 0)
                    row = db._conn.execute(
                        "SELECT COUNT(*) AS n FROM manual_trades WHERE date=?", (_today(),)).fetchone()
                    daily_trades = int(row["n"] or 0)
                    row = db._conn.execute(
                        "SELECT COUNT(*) AS n FROM manual_trades WHERE date>=?", (week_start,)).fetchone()
                    weekly_trades = int(row["n"] or 0)
                    rows = db._conn.execute(
                        "SELECT id, ts, symbol, direction, result, stake, pnl FROM manual_trades "
                        "ORDER BY id DESC LIMIT 10").fetchall()
                recent = [dict(r) for r in rows]
            except Exception as exc:
                log.warning("manual status failed: %s", str(exc)[:60])
        enabled = self.is_enabled()
        return {
            "enabled": enabled,
            "daily_losses": daily_losses, "daily_limit": dl,
            "weekly_losses": weekly_losses, "weekly_limit": wl,
            "daily_trades": daily_trades, "weekly_trades": weekly_trades,
            "locked_day": enabled and daily_losses >= dl,
            "locked_week": enabled and weekly_losses >= wl,
            "recent": recent,
        }

    def full_status(self) -> dict:
        st = self.manual_status()
        return {
            "status": st,
            "trades": st.pop("recent", []),
            "limits": {
                "daily_loss_limit": int(settings.live_guard_daily_loss_limit),
                "weekly_loss_limit": int(settings.live_guard_weekly_loss_limit),
                "risk_pct_per_trade": float(settings.live_guard_risk_pct),
            },
            "spreads": SPREADS,
            "evidence": {sym: {"net_pf_60d": ev["net_pf_60d"],
                               "net_pf_2y": ev.get("net_pf_2y"),
                               "status": ev["status"]}
                         for sym, ev in PAIR_EVIDENCE.items()},
        }

    # ================================================================ #
    #  C. LIVE EDGE TRACKER (signal outcome measurement)
    # ================================================================ #
    def record_signals(self, signals: list[dict]) -> None:
        """Record every emitted signal (one OPEN row per symbol). Same
        direction = dedupe; direction flip = expire the old row."""
        if not db.ready or not signals:
            return
        try:
            open_by_sym = {r["symbol"]: r for r in self._open_rows()}
            inserted = 0
            for s in signals:
                try:
                    d = str(s.get("direction") or "")
                    if d not in ("BUY", "SELL"):
                        continue
                    entry = s.get("entry")
                    sl = s.get("stop_loss")
                    tp1 = s.get("tp1")
                    if not entry or not sl or not tp1:
                        continue
                    sym = str(s.get("symbol") or "")
                    if not sym:
                        continue
                    cur = open_by_sym.get(sym)
                    if cur is not None:
                        if cur["direction"] == d:
                            continue  # same live signal — already tracked
                        # direction flipped → the old call did not play out
                        self._close_row(cur["id"], "FLIP", s.get("price") or entry)
                    with db._lock:
                        db._conn.execute(
                            "INSERT INTO signal_outcomes(symbol, kind, direction, entry, sl, tp1, "
                            "grade, strength, entry_mode, ts, epoch, status) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?,?, 'OPEN')",
                            (sym, str(s.get("kind") or "forex"), d, float(entry),
                             float(sl), float(tp1), str(s.get("grade") or "C"),
                             float(s.get("strength") or 0),
                             str(s.get("entry_mode") or "market"),
                             str(s.get("ts") or _now()), time.time()))
                        db._conn.execute(
                            "DELETE FROM signal_outcomes WHERE id NOT IN "
                            "(SELECT id FROM signal_outcomes ORDER BY id DESC LIMIT 3000)")
                    inserted += 1
                    # refresh local view so later symbols see the insert
                    open_by_sym[sym] = {"symbol": sym, "direction": d, "id": -1}
                except Exception:
                    continue
            if inserted:
                log.info("live-edge: recorded %d new signal(s)", inserted)
        except Exception as exc:
            log.warning("record_signals failed (non-fatal): %s", str(exc)[:60])

    def resolve(self, prices: dict) -> None:
        """Resolve OPEN signal rows against live prices.
        BUY: price >= tp1 → WIN (+1R), price <= sl → LOSS (-1R). SELL mirrored.
        Expiry: 72h forex/metals/stocks (survives weekends), 48h crypto."""
        if not db.ready or not prices:
            return
        try:
            rows = self._open_rows()
            now = time.time()
            for r in rows:
                p = prices.get(r["symbol"])
                if not p:
                    continue
                try:
                    d = r["direction"]
                    sl, tp1 = r["sl"], r["tp1"]
                    if not sl or not tp1:
                        self._close_row(r["id"], "EXPIRED", p)
                        continue
                    win = (d == "BUY" and p >= tp1) or (d == "SELL" and p <= tp1)
                    loss = (d == "BUY" and p <= sl) or (d == "SELL" and p >= sl)
                    if win and loss:
                        self._close_row(r["id"], "LOSS", sl)   # worst case on a gap
                    elif win:
                        self._close_row(r["id"], "WIN", tp1)
                    elif loss:
                        self._close_row(r["id"], "LOSS", sl)
                    else:
                        # v131: gold D1 holds run days-weeks — 30-day TTL
                        ttl = (48 * 3600 if r["kind"] == "crypto"
                               else 30 * 86400 if r["symbol"] == "XAU/USD"
                               else 72 * 3600)
                        if now - (r["epoch"] or now) > ttl:
                            self._close_row(r["id"], "EXPIRED", p)
                except Exception:
                    continue
        except Exception as exc:
            log.warning("resolve failed (non-fatal): %s", str(exc)[:60])

    @staticmethod
    def _open_rows() -> list[dict]:
        with db._lock:
            rows = db._conn.execute(
                "SELECT id, symbol, kind, direction, entry, sl, tp1, epoch "
                "FROM signal_outcomes WHERE status='OPEN'").fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _close_row(row_id: int, status: str, exit_price: float | None) -> None:
        with db._lock:
            db._conn.execute(
                "UPDATE signal_outcomes SET status=?, resolved_ts=?, exit_price=? WHERE id=? AND status='OPEN'",
                (status, _now(), float(exit_price) if exit_price else None, row_id))

    def edge_report(self) -> dict:
        """REAL live edge per symbol: every tracked signal resolved against
        actual prices. Compare live_pf with the backtest PF — if they diverge,
        the pair gets paused for live trading. No guesswork."""
        if not db.ready:
            return {"pairs": [], "note": "database not ready"}
        try:
            with db._lock:
                rows = db._conn.execute(
                    "SELECT symbol, grade, status FROM signal_outcomes").fetchall()
        except Exception:
            return {"pairs": [], "note": "query failed"}
        per: dict = {}
        tot = {"emitted": 0, "win": 0, "loss": 0, "open": 0, "expired": 0, "flip": 0}
        for r in rows:
            sym = r["symbol"]
            p = per.setdefault(sym, {"symbol": sym, "emitted": 0, "win": 0, "loss": 0,
                                     "open": 0, "expired": 0, "flip": 0})
            st = str(r["status"] or "OPEN").upper()
            key = {"WIN": "win", "LOSS": "loss", "OPEN": "open",
                   "FLIP": "flip"}.get(st, "expired")
            p[key] += 1
            p["emitted"] += 1
            tot[key] += 1
            tot["emitted"] += 1
        out = []
        for p in per.values():
            resolved = p["win"] + p["loss"]
            pf = round(p["win"] / p["loss"], 2) if p["loss"] > 0 else (None if p["win"] == 0 else 99.0)
            wr = round(p["win"] / resolved * 100, 1) if resolved else None
            ev = PAIR_EVIDENCE.get(p["symbol"]) or {}
            ref = ev.get("net_pf_60d")
            # v129: a pair with a PROVEN 2-year losing record can never be
            # auto-promoted off a lucky live window — the long evidence wins.
            _not_proven_loser = (ev.get("net_pf_2y") is None) or (ev.get("net_pf_2y") >= 0.9)
            verdict = "collecting data…"
            if resolved >= 20 and pf is not None:
                if pf < 1.0:
                    verdict = "⛔ LOSING LIVE — pause this pair"
                elif (pf >= 1.15 and resolved >= 30 and p["win"] >= 15
                      and _not_proven_loser):
                    verdict = "✅ profitable live — LIVE-RECOMMENDED"
                elif pf >= 1.15:
                    verdict = "⏳ profitable so far — promotion needs 30+ resolved, 15+ wins, non-losing 2y & 14+ days tracked"
                else:
                    verdict = "⚠️ marginal — keep collecting"
            elif resolved >= 8 and pf is not None and pf < 0.8:
                verdict = "⚠️ early warning — watch closely"
            out.append({**p, "resolved": resolved, "live_pf": pf, "live_wr": wr,
                        "backtest_pf": ref,
                        "net_pf_2y": ev.get("net_pf_2y"),
                        "evidence_status": ev.get("status", "no backtest data"),
                        "live_recommended": p["symbol"] in LIVE_RECOMMENDED,
                        "verdict": verdict})
        out.sort(key=lambda x: -(x["win"] + x["loss"]))
        # v129/v130 STATELESS PROMOTION: the recommended set is REBUILT from
        # the database on every call. It can never get stuck, never carry a
        # stale or wrongly-added pair past the next poll. Promotion needs:
        # 30+ resolved signals, 15+ wins, live PF >= 1.15, a 2-year record
        # that is not a proven loser, AND (v130) at least 14 days of live
        # tracking — a 3-day hot streak can never promote a pair, no matter
        # how many signals it churns through.
        try:
            first_seen: dict = {}
            if db.ready:
                with db._lock:
                    frows = db._conn.execute(
                        "SELECT symbol, MIN(epoch) AS fe FROM signal_outcomes GROUP BY symbol"
                    ).fetchall()
                first_seen = {r["symbol"]: (r["fe"] or 0.0) for r in frows}
            _now = time.time()
            LIVE_RECOMMENDED.clear()
            for p in out:
                ev2 = PAIR_EVIDENCE.get(p["symbol"]) or {}
                ok2y = (ev2.get("net_pf_2y") is None) or (ev2.get("net_pf_2y") >= 0.9)
                ok_time = (_now - first_seen.get(p["symbol"], 0.0)) >= 14 * 86400
                if (p.get("live_pf") is not None and p["live_pf"] >= 1.15
                        and p["resolved"] >= 30 and p["win"] >= 15
                        and ok2y and ok_time):
                    LIVE_RECOMMENDED.add(p["symbol"])
            if LIVE_RECOMMENDED:
                log.info("LIVE-RECOMMENDED (recomputed): %s", sorted(LIVE_RECOMMENDED))
        except Exception:
            pass
        return {
            "pairs": out,
            "total": {**tot, "resolved": tot["win"] + tot["loss"],
                      "live_pf": (round(tot["win"] / tot["loss"], 2) if tot["loss"] else None)},
            "note": "Every signal is auto-tracked: TP1 hit = WIN (+1R), SL hit = LOSS (-1R). "
                    "After ~20 resolved signals per pair this is your REAL live edge. "
                    "A pair becomes LIVE-RECOMMENDED only at live PF ≥ 1.15 over 20+ signals — "
                    "until then treat everything as paper trading (reference: 60d net-of-cost backtest PF).",
        }

    # ================================================================ #
    #  D. RISK-FIRST POSITION SIZER
    # ================================================================ #
    @staticmethod
    def position_size(balance: float, risk_pct: float, symbol: str,
                      entry: float, sl: float) -> dict:
        """Balance + risk% + SL distance → position size (lots/units).
        This replaces gut-feeling sizing — the #2 cause of the $100 loss."""
        try:
            balance = float(balance or 0)
            risk_pct = float(risk_pct or 0)
            entry = float(entry or 0)
            sl = float(sl or 0)
        except Exception:
            return {"error": "invalid numbers"}
        if balance <= 0 or risk_pct <= 0 or entry <= 0 or sl <= 0 or entry == sl:
            return {"error": "enter balance, risk %, entry and SL"}
        risk_amt = balance * risk_pct / 100.0
        dist = abs(entry - sl)
        sym = str(symbol or "").upper()
        base, quote = (sym.split("/") + [""])[:2] if "/" in sym else (sym[:3], sym[3:6])

        units = risk_amt / dist                     # default: units of the asset
        lots: float | None = None
        lot_label = "units (coins/shares/oz)"
        min_lot_risk: float | None = None           # $ risk of the 0.01 minimum lot
        if sym in _CRYPTO_SYMBOLS:
            lot_label = "units (coins)"             # crypto: raw units, no lots
        elif sym == "XAU/USD":
            lots = round(units / 100.0, 2)          # 1 lot = 100 oz
            lot_label = "lots (100 oz each)"
            min_lot_risk = dist * 1.0               # 0.01 lot = 1 oz
        elif sym == "XAG/USD":
            lots = round(units / 5000.0, 2)         # 1 lot = 5000 oz
            lot_label = "lots (5000 oz each)"
            min_lot_risk = dist * 50.0              # 0.01 lot = 50 oz
        elif "/" in sym and quote == "USD":         # EUR/USD, GBP/USD…
            lots = round(units / 100000.0, 2)
            lot_label = "lots (100k units)"
            min_lot_risk = dist * 1000.0            # 0.01 lot = 1000 units
        elif "/" in sym and base == "USD":          # USD/JPY, USD/CHF, USD/CAD…
            units = risk_amt * entry / dist
            lots = round(units / 100000.0, 2)
            lot_label = "lots (100k units)"
            min_lot_risk = dist * 1000.0 / entry
        # crypto & stocks stay in raw units (no standard lot)

        out = {
            "symbol": sym, "balance": round(balance, 2),
            "risk_pct": risk_pct, "risk_amount": round(risk_amt, 2),
            "entry": entry, "sl": sl, "sl_distance": round(dist, 6),
            "units": round(units, 4),
        }
        if lots is not None:
            out["lots"] = lots
            out["lot_label"] = lot_label
            if lots < 0.01 and min_lot_risk is not None:
                out["warning"] = (
                    f"⚠️ Planned risk ${risk_amt:.2f} needs {lots} lots — BELOW the 0.01 minimum. "
                    f"Trading minimum 0.01 lot would risk ~${min_lot_risk:.2f} "
                    f"({min_lot_risk / balance * 100:.1f}% of balance). On a small account "
                    f"SKIP this trade — or copy a pair with a tighter SL."
                )
        return out


guard = LiveGuard()
