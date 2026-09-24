"""
DAILY DIGEST EMAIL (v120)
=========================
One email per weekday evening (after 20:00 UTC, once NY closes) summarizing:
  - signals emitted + resolved today (from the Live Edge tracker)
  - live PF per tracked pair
  - your logged manual trades + loss-limiter status
  - challenge progress (if configured)

Sent automatically by the background scan loop; also triggerable instantly
via POST /api/digest/test. Send-day tracking lives in the KV store so
redeploys never double-send.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from .config import get_settings
from .persistence import db

log = logging.getLogger("quarshfx.digest")
settings = get_settings()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def build_digest() -> dict:
    """Build the digest content (plain + html). Never raises."""
    from .live_guard import guard
    lines: list[str] = []
    html_parts: list[str] = []
    now = datetime.now(timezone.utc)

    # --- signals today (from the tracker) ---
    emitted = resolved = wins = losses = 0
    try:
        if db.ready:
            with db._lock:
                r1 = db._conn.execute(
                    "SELECT COUNT(*) AS n FROM signal_outcomes WHERE date(ts)=?", (_today(),)).fetchone()
                emitted = int(r1["n"] or 0)
                r2 = db._conn.execute(
                    "SELECT SUM(CASE WHEN status='WIN' THEN 1 ELSE 0 END) AS w, "
                    "SUM(CASE WHEN status='LOSS' THEN 1 ELSE 0 END) AS l, COUNT(*) AS n "
                    "FROM signal_outcomes WHERE date(resolved_ts)=?", (_today(),)).fetchone()
                wins, losses, resolved = int(r2["w"] or 0), int(r2["l"] or 0), int(r2["n"] or 0)
    except Exception:
        pass
    lines.append(f"Signals today: {emitted} emitted, {resolved} resolved ({wins}W/{losses}L).")
    html_parts.append(f"<p><b>Signals today:</b> {emitted} emitted · {resolved} resolved "
                      f"(<span style='color:#34D399'>{wins}W</span>/<span style='color:#ff7a8a'>{losses}L</span>)</p>")

    # --- live edge per pair (top movers) ---
    try:
        rep = guard.edge_report()
        rows = [p for p in rep.get("pairs", []) if p.get("resolved", 0) > 0][:5]
        if rows:
            lines.append("Live edge: " + "; ".join(
                f"{p['symbol']} {p['win']}W-{p['loss']}L (PF {p['live_pf']})" for p in rows))
            html_parts.append("<p><b>Live edge:</b> " + "; ".join(
                f"{p['symbol']} <span style='color:#34D399'>{p['win']}W</span>-"
                f"<span style='color:#ff7a8a'>{p['loss']}L</span> (PF {p['live_pf']})" for p in rows) + "</p>")
        else:
            lines.append("Live edge: no resolved signals yet — tracker is collecting.")
            html_parts.append("<p><b>Live edge:</b> no resolved signals yet — tracker is collecting.</p>")
    except Exception:
        pass

    # --- manual trades + guard ---
    try:
        st = guard.manual_status()
        if st.get("daily_trades") or st.get("weekly_trades"):
            lines.append(f"Your live trades today: {st['daily_trades']} "
                         f"({st['daily_losses']}/{st['daily_limit']} losses). "
                         f"Week: {st['weekly_losses']}/{st['weekly_limit']}.")
            html_parts.append(f"<p><b>Your live trades today:</b> {st['daily_trades']} "
                              f"({st['daily_losses']}/{st['daily_limit']} losses) · "
                              f"Week: {st['weekly_losses']}/{st['weekly_limit']}</p>")
            if st.get("locked_day"):
                lines.append("⛔ Daily loss limit hit — do NOT trade tomorrow's session without reviewing.")
                html_parts.append("<p style='color:#ff7a8a'><b>⛔ Daily loss limit hit</b> — review before tomorrow's session.</p>")
        else:
            lines.append("No live trades logged today (discipline held ✅).")
            html_parts.append("<p>No live trades logged today (discipline held ✅)</p>")
    except Exception:
        pass

    # --- challenge ---
    try:
        from .challenge import status as ch_status
        ch = ch_status()
        if ch.get("configured"):
            lines.append(f"Challenge: {ch['verdict']} — P&L ${ch['total_pnl']} of "
                         f"${ch['target_amt']} target, {ch['trading_days']} trading days.")
            html_parts.append(f"<p><b>Challenge:</b> {ch['verdict']} — P&amp;L ${ch['total_pnl']} "
                              f"of ${ch['target_amt']} target · {ch['trading_days']} trading days</p>")
    except Exception:
        pass

    subject = f"QUARSHFX Daily Digest — {now.strftime('%a %d %b')}"
    html = ("<div style='font-family:system-ui,sans-serif;background:#0f1420;color:#e8e8e8;"
            "padding:20px;border-radius:10px;max-width:520px'>"
            f"<h2 style='color:#d4af37;margin:0 0 10px'>QUARSHFX Daily Digest</h2>"
            f"<p style='color:#8a93a6;font-size:12px'>{now.strftime('%A %d %B %Y')} · after NY close</p>"
            + "".join(html_parts) +
            "<p style='color:#8a93a6;font-size:11px;margin-top:14px'>QUARSHFX Intelligence · "
            "Only trade 🟢 verdicts on the Focus tab · 2 losses/day = STOP</p></div>")
    return {"subject": subject, "text": "\n".join(lines), "html": html}


async def maybe_send_daily_digest() -> None:
    """Called from the background scan loop. Sends once per weekday after
    20:00 UTC. Silent no-op when SMTP isn't configured or already sent."""
    try:
        if not (settings.smtp_user and settings.smtp_password):
            return
        now = datetime.now(timezone.utc)
        if now.weekday() >= 5 or now.hour < 20:
            return
        if not db.ready:
            return
        if db.get_kv("last_digest_date", "") == _today():
            return
        from .notifier import send_email
        d = build_digest()
        sent = send_email(d["text"], html=d["html"], subject=d["subject"])
        if sent:
            db.set_kv("last_digest_date", _today())
            log.info("Daily digest sent")
    except Exception as exc:
        log.warning("digest send failed (non-fatal): %s", str(exc)[:60])
