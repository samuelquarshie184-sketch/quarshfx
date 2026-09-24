"""
Outbound notification layer (Telegram / Email / WhatsApp).

When credentials are present in the environment, messages are ACTUALLY sent.
Email uses real SMTP (Gmail with an App Password). Telegram uses the Bot API.
WhatsApp uses Twilio. Each channel toggles independently from the dashboard.

A persistent notification log records every dispatch attempt + result so the
trader can see, on the dashboard, that messages really went out.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
import time
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from threading import Lock

import httpx

from .config import get_settings

log = logging.getLogger("quarshfx.notifier")
settings = get_settings()

# ---- notification log (capped ring buffer) ----
_log_lock = Lock()
_notification_log: list[dict] = []
_LOG_CAP = 100


def _record(channel: str, subject: str, ok: bool, detail: str = "") -> None:
    with _log_lock:
        _notification_log.append({
            "channel": channel, "subject": subject, "ok": ok,
            "detail": detail[:160], "ts": int(time.time()),
        })
        if len(_notification_log) > _LOG_CAP:
            del _notification_log[: len(_notification_log) - _LOG_CAP]


def notification_log() -> list[dict]:
    with _log_lock:
        return list(reversed(_notification_log))


# --------------------------------------------------------------------------- #
#  Formatting
# --------------------------------------------------------------------------- #
def _fmt_signal_text(s: dict) -> str:
    tp1 = s.get("tp1", s.get("take_profit"))
    tp2 = s.get("tp2")
    tp3 = s.get("tp3")
    return "\n".join([
        f"QUARSHFX SIGNAL — {s['symbol']} ({s['direction']})",
        f"Strength: {s['strength']}%   RSI: {s['rsi']} ({s['rsi_state']})",
        f"Entry : {s.get('entry')}",
        f"SL    : {s.get('stop_loss')}",
        f"TP1   : {tp1}  (1R — bot closes here)",
        f"TP2   : {tp2}  (2R — manual target)" if tp2 else "",
        f"TP3   : {tp3}  (3R — runner)" if tp3 else "",
    ])


def _fmt_signal_html(s: dict) -> str:
    color = "#1FB57A" if s["direction"] == "BUY" else "#F24B5A"
    tp1 = s.get("tp1", s.get("take_profit"))
    tp2 = s.get("tp2", "N/A")
    tp3 = s.get("tp3", "N/A")
    return f"""
    <div style="font-family:Segoe UI,Arial,sans-serif;background:#0A1322;color:#E8EDF6;
                padding:22px;border-radius:12px;border:1px solid #1c2c4a;max-width:520px">
      <div style="color:#F7D774;font-weight:800;font-size:15px;letter-spacing:1px">QUARSHFX INTELLIGENCE</div>
      <div style="font-size:22px;font-weight:800;margin:8px 0">
        {s['symbol']}
        <span style="background:{color};color:#fff;padding:3px 10px;border-radius:7px;
                     font-size:13px;margin-left:8px">{s['direction']}</span>
      </div>
      <table style="font-size:14px;color:#9FB0CC;width:100%">
        <tr><td>Strength</td><td style="color:#F7D774;font-weight:700">{s['strength']}%</td></tr>
        <tr><td>RSI</td><td style="color:#fff">{s['rsi']} ({s['rsi_state']})</td></tr>
        <tr><td>Entry</td><td style="color:#fff">{s.get('entry')}</td></tr>
        <tr><td>Stop-Loss</td><td style="color:#ff6675">{s.get('stop_loss')}</td></tr>
        <tr><td>Take-Profit 1</td><td style="color:#34D399">{tp1} (1R — bot close)</td></tr>
        <tr><td>Take-Profit 2</td><td style="color:#34D399">{tp2} (2R — manual)</td></tr>
        <tr><td>Take-Profit 3</td><td style="color:#34D399">{tp3} (3R — runner)</td></tr>
      </table>
      <p style="font-size:11px;color:#5E6F8C;margin-top:14px;border-top:1px solid #1c2c4a;padding-top:10px">
        Decision support, not financial advice. Trading carries risk of loss.
      </p>
    </div>"""


# --------------------------------------------------------------------------- #
#  Channels
# --------------------------------------------------------------------------- #
async def send_telegram(message: str, signal: dict = None) -> bool:
    token, chat_id = settings.telegram_bot_token, settings.telegram_chat_id
    if not token or not chat_id:
        _record("telegram", message.splitlines()[0], False, "no credentials")
        return False
    try:
        payload = {"chat_id": chat_id, "text": message, "parse_mode": "HTML"}
        
        # Pro Feature: Add Interactive Buttons if a signal is provided
        if signal:
            sym, direction = signal.get("symbol", ""), signal.get("direction", "")
            row1 = [
                {"text": "✅ I took this trade", "callback_data": f"trade_{sym}_{direction}"},
                {"text": "❌ Skip", "callback_data": "skip_signal"}
            ]
            # v128: XM auto-execution button when the bridge is enabled
            try:
                from core.config import get_settings as _gs
                _s = _gs()
                if _s.mt5_bridge_enabled and _s.mt5_bridge_token:
                    try:
                        from core.live_guard import focus_pairs
                        _focus = sym in focus_pairs()
                    except Exception:
                        _focus = False
                    if _focus:
                        row1.insert(0, {"text": "🚀 EXECUTE ON XM",
                                        "callback_data": f"exec_{sym}_{direction}"})
            except Exception:
                pass
            payload["reply_markup"] = {
                "inline_keyboard": [
                    row1,
                    [{"text": "📊 View Dashboard", "url": "https://quarshfx-intelligence.onrender.com"}]
                ]
            }
            
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.post(f"https://api.telegram.org/bot{token}/sendMessage", json=payload)
        ok = r.status_code == 200
        _record("telegram", message.splitlines()[0], ok, "" if ok else f"HTTP {r.status_code}")
        return ok
    except Exception as exc:
        _record("telegram", message.splitlines()[0], False, str(exc))
        log.warning("[telegram] error: %s", exc)
        return False


async def send_whatsapp(message: str) -> bool:
    sid, token = settings.twilio_account_sid, settings.twilio_auth_token
    frm = settings.twilio_whatsapp_from
    if not sid or not token or not frm:
        _record("whatsapp", message.splitlines()[0], False, "no credentials")
        return False
    try:
        from twilio.rest import Client
        client = Client(sid, token)
        log.info("[whatsapp] configured but destination routing pending")
        _record("whatsapp", message.splitlines()[0], False, "destination not set")
        return False
    except Exception as exc:
        _record("whatsapp", message.splitlines()[0], False, str(exc))
        return False


def send_email(message: str, html: str = "", subject: str = "QUARSHFX Signal Alert", to: str = "") -> bool:
    """Real SMTP send. With Gmail you must use an App Password (see README).
    If `to` is given, sends to that specific address; otherwise to the default EMAIL_TO."""
    user, pwd = settings.smtp_user, settings.smtp_password
    if not user or not pwd:
        _record("email", subject, False, "no SMTP credentials")
        return False
    try:
        if html:
            msg = MIMEMultipart("alternative")
            msg.attach(MIMEText(message, "plain"))
            msg.attach(MIMEText(html, "html"))
        else:
            msg = MIMEText(message)
        msg["Subject"] = subject
        msg["From"] = settings.email_from
        msg["To"] = to or settings.email_to or settings.email_from
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as srv:
            srv.ehlo()
            srv.starttls()
            srv.ehlo()
            srv.login(user, pwd)
            srv.send_message(msg)
        _record("email", subject, True, f"sent to {msg['To']}")
        log.info("[email] sent '%s' to %s", subject, msg["To"])
        return True
    except Exception as exc:
        _record("email", subject, False, str(exc))
        log.warning("[email] error: %s", exc)
        return False


# --------------------------------------------------------------------------- #
#  MULTI-RECIPIENT BROADCAST (owner newsletter / announcement feature)
#  Sends ONE email to MULTIPLE recipients at once. Used for welcoming new
#  subscribers, announcing new features, or sending market updates.
#  Gmail allows up to 100 recipients per message via SMTP.
# --------------------------------------------------------------------------- #
def send_email_multi(
    recipients: list[str],
    message: str,
    html: str = "",
    subject: str = "QUARSHFX Announcement",
    sender_name: str = "QUARSHFX Intelligence",
) -> dict:
    """Send one email to multiple recipients via SMTP.

    Returns a dict with per-recipient results:
      {ok: bool, sent: int, failed: int, details: [...]}

    Gmail SMTP accepts comma-separated recipients in the To header (up to ~100).
    We send in batches to stay within limits. Each batch is one SMTP connection.
    """
    user, pwd = settings.smtp_user, settings.smtp_password
    if not user or not pwd:
        _record("email", subject, False, "no SMTP credentials")
        return {"ok": False, "error": "no SMTP credentials", "sent": 0, "failed": len(recipients)}

    # clean + dedupe recipients
    clean = []
    seen = set()
    for r in recipients:
        r = (r or "").strip().lower()
        if "@" in r and r not in seen:
            clean.append(r)
            seen.add(r)
    if not clean:
        return {"ok": False, "error": "no valid recipients", "sent": 0, "failed": 0}

    # build the message body once (reuse for all batches)
    batch_size = 50   # Gmail SMTP allows up to 100; we use 50 to be safe
    sent_count = 0
    fail_count = 0
    details = []

    for batch_start in range(0, len(clean), batch_size):
        batch = clean[batch_start:batch_start + batch_size]
        to_header = ", ".join(batch)
        try:
            if html:
                msg = MIMEMultipart("alternative")
                msg.attach(MIMEText(message, "plain"))
                msg.attach(MIMEText(html, "html"))
            else:
                msg = MIMEText(message)
            msg["Subject"] = subject
            msg["From"] = f"{sender_name} <{settings.email_from}>"
            msg["To"] = to_header
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as srv:
                srv.ehlo()
                srv.starttls()
                srv.ehlo()
                srv.login(user, pwd)
                srv.send_message(msg)
            sent_count += len(batch)
            details.append({"batch": len(batch), "ok": True})
        except Exception as exc:
            fail_count += len(batch)
            details.append({"batch": len(batch), "ok": False, "error": str(exc)[:120]})
            log.warning("[email-multi] batch error: %s", str(exc)[:80])

    ok = sent_count > 0
    _record("email", subject, ok,
            f"sent {sent_count}/{len(clean)} recipients")
    log.info("[email-multi] '%s' sent to %d/%d recipients", subject, sent_count, len(clean))
    return {
        "ok": ok,
        "sent": sent_count,
        "failed": fail_count,
        "total": len(clean),
        "details": details,
    }


async def broadcast_signal(signal: dict, channels: dict) -> dict:
    """Broadcast a strong signal on every enabled channel. Returns per-channel results."""
    text = _fmt_signal_text(signal)
    html = _fmt_signal_html(signal)
    subject = f"{signal['symbol']} {signal['direction']} · {signal['strength']}% — QUARSHFX"
    results: dict = {}
    if channels.get("telegram"):
        results["telegram"] = await send_telegram(text, signal)
    if channels.get("whatsapp"):
        results["whatsapp"] = await send_whatsapp(text)
    if channels.get("email"):
        results["email"] = await asyncio.to_thread(send_email, text, html, subject)
    return results
