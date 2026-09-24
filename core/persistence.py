"""
Persistence layer — SQLite, write-through.

Stores trade history, settings, the daily live-trade counter, events, signal
log and alarms so everything survives restarts. Critically, this means the
LIVE daily-trade cap (6/day) cannot be bypassed by simply restarting the app.

Design:
  - stdlib sqlite3 only (no extra dependency) → deploys cleanly on free tiers.
  - WAL journaling + a single connection guarded by a lock → safe across the
    background scheduler thread and the async request handlers.
  - Idempotent schema bootstrap on init.
  - The Ledger keeps its in-memory structures as a fast read cache and writes
    through to here on every mutation, then hydrates from here on startup.

Swap-in path: to move to Postgres for real concurrency, implement the same
method signatures against an async driver — the Ledger and API won't change.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .config import get_settings, BASE_DIR

log = logging.getLogger("quarshfx.db")
settings = get_settings()

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id           TEXT PRIMARY KEY,
    symbol       TEXT,
    direction    TEXT,
    entry        REAL,
    stop_loss    REAL,
    take_profit  REAL,
    strength     REAL,
    mode         TEXT,
    source       TEXT,
    broker_id    TEXT,
    real_money   INTEGER DEFAULT 0,
    opened       TEXT,
    closed       TEXT,
    status       TEXT,
    pnl          REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status);
CREATE INDEX IF NOT EXISTS idx_trades_opened ON trades(opened);

CREATE TABLE IF NOT EXISTS events (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    payload TEXT,
    ts      TEXT
);

CREATE TABLE IF NOT EXISTS signals_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol  TEXT,
    payload TEXT,
    logged  TEXT
);

CREATE TABLE IF NOT EXISTS alarms (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol    TEXT,
    direction TEXT,
    strength  REAL,
    ts        TEXT
);

CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- v116 LIVE GUARD: outcome of every emitted signal (auto-tracked) and the
-- manual live-trade log that drives the daily/weekly loss lockout banner.
CREATE TABLE IF NOT EXISTS signal_outcomes (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol       TEXT,
    kind         TEXT,
    direction    TEXT,
    entry        REAL,
    sl           REAL,
    tp1          REAL,
    grade        TEXT,
    strength     REAL,
    entry_mode   TEXT,
    ts           TEXT,
    epoch        REAL,
    status       TEXT DEFAULT 'OPEN',
    resolved_ts  TEXT,
    exit_price   REAL
);
CREATE INDEX IF NOT EXISTS idx_so_status ON signal_outcomes(status);
CREATE INDEX IF NOT EXISTS idx_so_symbol ON signal_outcomes(symbol);

CREATE TABLE IF NOT EXISTS manual_trades (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT,
    date      TEXT,
    symbol    TEXT,
    direction TEXT,
    result    TEXT,
    stake     REAL,
    note      TEXT,
    pnl       REAL
);
CREATE INDEX IF NOT EXISTS idx_mt_date ON manual_trades(date);
"""


def _resolve_db_path() -> Path:
    p = Path(settings.db_path)
    if not p.is_absolute():
        p = BASE_DIR / p
    return p


class Database:
    """Thread-safe write-through SQLite store."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._path = _resolve_db_path()
        self._conn: sqlite3.Connection | None = None

    # ----- lifecycle -----
    def connect(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            str(self._path), check_same_thread=False, isolation_level=None
        )
        self._conn.row_factory = sqlite3.Row
        # Rollback journal (DELETE) + FULL synchronous: every commit writes
        # directly to the main db file and fsyncs. This GUARANTEES committed
        # trades survive even a hard kill -9 / sudden redeploy — critical for a
        # trading ledger. We intentionally avoid WAL here because an abrupt
        # crash can leave an un-checkpointed WAL that a restart fails to see.
        # Write frequency is tiny (a few trades/day) so speed is irrelevant.
        self._conn.execute("PRAGMA journal_mode=DELETE;")
        self._conn.execute("PRAGMA synchronous=FULL;")
        self._conn.executescript(SCHEMA)
        # Idempotent column migrations for the trades table (so the journal is complete)
        for _col, _type in (("grade", "TEXT"), ("stake", "REAL"), ("units", "REAL"),
                            ("tp1", "REAL"), ("tp2", "REAL")):
            try:
                self._conn.execute(f"ALTER TABLE trades ADD COLUMN {_col} {_type}")
            except Exception:
                pass  # column already exists
        # v120: challenge tracker stores explicit P&L on manual trades
        try:
            self._conn.execute("ALTER TABLE manual_trades ADD COLUMN pnl REAL")
        except Exception:
            pass  # column already exists
        self._conn.commit()
        log.info("SQLite ready at %s (rollback journal + FULL synchronous)", self._path)

    def checkpoint(self) -> None:
        """Flush the WAL into the main db file (called on graceful shutdown)."""
        with self._lock:
            if self._conn:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")

    def close(self) -> None:
        with self._lock:
            if self._conn:
                self._conn.close()
                self._conn = None

    @property
    def ready(self) -> bool:
        return self._conn is not None

    # ------------------------------------------------------------------ #
    #  Trades
    # ------------------------------------------------------------------ #
    def upsert_trade(self, t: dict) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO trades (id,user_id,symbol,direction,entry,stop_loss,take_profit,
                       strength,mode,source,broker_id,real_money,opened,closed,status,pnl,
                       grade,stake,units,tp1,tp2)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     status=excluded.status, pnl=excluded.pnl, closed=excluded.closed,
                     broker_id=excluded.broker_id, real_money=excluded.real_money,
                     entry=excluded.entry, stop_loss=excluded.stop_loss,
                     take_profit=excluded.take_profit, grade=excluded.grade,
                     stake=excluded.stake, units=excluded.units, tp1=excluded.tp1, tp2=excluded.tp2""",
                (t["id"], t.get("user_id", "demo"), t["symbol"], t["direction"], t["entry"],
                 t.get("stop_loss"), t.get("take_profit"), t["strength"], t["mode"], t["source"],
                 t.get("broker_id"), int(t.get("real_money", False)), t["opened"],
                 t.get("closed"), t["status"], t.get("pnl", 0.0),
                 t.get("grade"), t.get("stake"), t.get("units"), t.get("tp1"), t.get("tp2")),
            )

    def load_open_trades(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM trades WHERE status='open' ORDER BY opened"
            ).fetchall()
        return [dict(r) for r in rows]

    def load_open_trades_for_user(self, user_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM trades WHERE status='open' AND user_id=? ORDER BY opened",
                (user_id,)).fetchall()
        return [dict(r) for r in rows]

    def load_history(self, limit: int = 200) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM trades WHERE status='closed' ORDER BY closed DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def load_history_for_user(self, user_id: str, limit: int = 200) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM trades WHERE status='closed' AND user_id=? "
                "ORDER BY closed DESC LIMIT ?", (user_id, limit)).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ #
    #  KV store (settings, daily counters, account state)
    # ------------------------------------------------------------------ #
    def set_kv(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value)),
            )

    def get_kv(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return default

    # ------------------------------------------------------------------ #
    #  Events / signals log / alarms
    # ------------------------------------------------------------------ #
    def add_event(self, event: dict) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO events(payload, ts) VALUES(?,?)",
                (json.dumps(event), event.get("ts", "")),
            )
            self._conn.execute("DELETE FROM events WHERE id NOT IN "
                               "(SELECT id FROM events ORDER BY id DESC LIMIT 200)")

    def load_events(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for r in rows:
            try:
                out.append(json.loads(r["payload"]))
            except Exception:
                pass
        return out

    def add_alarm(self, alarm: dict) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO alarms(symbol,direction,strength,ts) VALUES(?,?,?,?)",
                (alarm["symbol"], alarm["direction"], alarm["strength"], alarm["ts"]),
            )
            self._conn.execute("DELETE FROM alarms WHERE id NOT IN "
                               "(SELECT id FROM alarms ORDER BY id DESC LIMIT 100)")

    def load_alarms(self, limit: int = 50) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT symbol,direction,strength,ts FROM alarms ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def add_signal(self, signal: dict, logged: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO signals_log(symbol, payload, logged) VALUES(?,?,?)",
                (signal.get("symbol", "?"), json.dumps(signal), logged),
            )
            self._conn.execute("DELETE FROM signals_log WHERE id NOT IN "
                               "(SELECT id FROM signals_log ORDER BY id DESC LIMIT 500)")

    def stats_counts(self) -> dict:
        """Aggregate trade stats straight from SQL (single source of truth)."""
        with self._lock:
            row = self._conn.execute(
                """SELECT
                     COUNT(*)                                   AS total,
                     SUM(CASE WHEN status='open' THEN 1 END)    AS open_n,
                     SUM(CASE WHEN status='closed' AND pnl>0 THEN 1 END)  AS wins,
                     SUM(CASE WHEN status='closed' AND pnl<=0 THEN 1 END) AS losses,
                     SUM(CASE WHEN status='closed' AND pnl>0 THEN pnl END)  AS gp,
                     SUM(CASE WHEN status='closed' AND pnl<=0 THEN pnl END) AS gl,
                     MAX(pnl) AS best, MIN(pnl) AS worst
                   FROM trades"""
            ).fetchone()
        d = dict(row)
        return {
            "total_trades": d["total"] or 0,
            "open_trades": d["open_n"] or 0,
            "wins": d["wins"] or 0,
            "losses": d["losses"] or 0,
            "gross_profit": round(d["gp"] or 0.0, 2),
            "gross_loss": round(d["gl"] or 0.0, 2),
            "best": round(d["best"] or 0.0, 2),
            "worst": round(d["worst"] or 0.0, 2),
        }

    def stats_counts_for_user(self, user_id: str) -> dict:
        """User-scoped aggregate trade stats."""
        with self._lock:
            row = self._conn.execute(
                """SELECT
                     SUM(CASE WHEN status='open' THEN 1 ELSE 0 END)    AS open_n,
                     SUM(CASE WHEN status='closed' AND pnl>0 THEN 1 ELSE 0 END)  AS wins,
                     SUM(CASE WHEN status='closed' AND pnl<=0 THEN 1 ELSE 0 END) AS losses,
                     SUM(CASE WHEN status='closed' AND pnl>0 THEN pnl ELSE 0 END)  AS gp,
                     SUM(CASE WHEN status='closed' AND pnl<=0 THEN pnl ELSE 0 END) AS gl,
                     COALESCE(MAX(CASE WHEN status='closed' THEN pnl END), 0) AS best,
                     COALESCE(MIN(CASE WHEN status='closed' THEN pnl END), 0) AS worst
                   FROM trades WHERE user_id=?""", (user_id,)).fetchone()
        d = dict(row)
        return {
            "open_trades": d["open_n"] or 0,
            "wins": d["wins"] or 0,
            "losses": d["losses"] or 0,
            "gross_profit": round(d["gp"] or 0.0, 2),
            "gross_loss": round(d["gl"] or 0.0, 2),
            "best": round(d["best"] or 0.0, 2),
            "worst": round(d["worst"] or 0.0, 2),
        }


db = Database()
