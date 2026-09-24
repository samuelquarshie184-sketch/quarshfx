"""
TELEGRAM TRADE ACTIONS (v127)
==============================
Makes the signal-message buttons actually WORK (execution stays manual on
the broker — this is the discipline + logging layer):

  ✅ I took this trade  →  records a pending trade, enforces the Live Guard
                          loss limits (refuses when locked out), replies with
                          the checklist + lot-size reminder, then offers
                          WIN / LOSS buttons
  ❌ Skip               →  acknowledged (patience is a position too)
  ✅ WIN / ❌ LOSS       →  resolves the pending trade into the manual trade
                          log → feeds the loss limiter AND the challenge
                          tracker, replies with today's limit status

Updates arrive via the webhook endpoint (POST /api/telegram/webhook), which
is registered with Telegram by POST /api/telegram/webhook/setup. Only the
configured owner chat may act — taps from anyone else are ignored.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from .config import get_settings
from .persistence import db

log = logging.getLogger("quarshfx.tg_actions")
settings = get_settings()


async def _tg_api(method: str, payload: dict) -> dict:
    """Call a Telegram Bot API method. No-ops (logged) without a token."""
    token = settings.telegram_bot_token
    if not token:
        return {"ok": False, "no_token": True}
    try:
        import httpx
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.post(f"https://api.telegram.org/bot{token}/{method}", json=payload)
            return {"ok": r.status_code == 200, "status": r.status_code}
    except Exception as exc:
        log.warning("tg api %s failed (non-fatal): %s", method, str(exc)[:50])
        return {"ok": False}


async def _send_followup(text: str, buttons: list[list[dict]] | None = None) -> None:
    payload = {"chat_id": settings.telegram_chat_id, "text": text, "parse_mode": "HTML"}
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    await _tg_api("sendMessage", payload)


def _owner_ok(chat_id: str) -> bool:
    want = str(settings.telegram_chat_id or "")
    return (not want) or (chat_id == want)


async def _handle_take(symbol: str, direction: str) -> None:
    from .live_guard import guard
    st = guard.manual_status()
    if st.get("locked_week"):
        await _send_followup("⛔ <b>WEEKLY LOSS LIMIT HIT</b> — no trades until next week. "
                             "Discipline protects the account.")
        return
    if st.get("locked_day"):
        await _send_followup("⛔ <b>DAILY LOSS LIMIT HIT</b> — no more trades today. "
                             "Close the platform, come back tomorrow.")
        return
    if db.ready:
        db.set_kv("tg_pending_trade", {
            "symbol": symbol, "direction": direction,
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
    await _send_followup(
        f"✅ <b>Logged: {symbol} {direction} taken</b>\n\n"
        f"📋 Before you enter on XM:\n"
        f"• Lot size from the Focus sizer (1% risk)\n"
        f"• Entry at MARKET\n"
        f"• Close at TP1 — no exceptions\n\n"
        f"When the trade closes, tap a button below 👇",
        buttons=[[{"text": "✅ WIN (+1R)", "callback_data": "result_win"},
                  {"text": "❌ LOSS (−1R)", "callback_data": "result_loss"}]])
    log.info("TELEGRAM TAKE: %s %s (pending result)", symbol, direction)


async def _handle_result(win: bool) -> None:
    from .live_guard import guard
    pend = db.get_kv("tg_pending_trade", None) if db.ready else None
    if not pend:
        await _send_followup("No pending Telegram trade found — log the result on the "
                             "Focus tab card (✅/❌ buttons) instead.")
        return
    if db.ready:
        db.set_kv("tg_pending_trade", {})
    st = guard.log_manual(pend.get("symbol", "?"), pend.get("direction", "?"),
                          "win" if win else "loss")
    result_txt = "✅ WIN (+1R)" if win else "❌ LOSS (−1R)"
    reply = (f"{result_txt} logged for <b>{pend.get('symbol')}</b>.\n\n"
             f"Loss limits — today: <b>{st['daily_losses']}/{st['daily_limit']}</b> · "
             f"this week: <b>{st['weekly_losses']}/{st['weekly_limit']}</b>")
    if st.get("locked_day"):
        reply += "\n\n⛔ <b>DAILY LIMIT HIT — STOP TRADING TODAY.</b> Revenge trading is how accounts die."
    elif st.get("daily_limit", 4) - st.get("daily_losses", 0) == 1:
        reply += "\n\n⚠️ One loss left today — after that, stop."
    try:
        from .challenge import status as ch_status
        ch = ch_status()
        if ch.get("configured"):
            reply += f"\n\n🏆 Challenge: {ch['verdict']} · P&L ${ch['total_pnl']} of ${ch['target_amt']}"
    except Exception:
        pass
    await _send_followup(reply)


async def process_update(update: dict) -> None:
    """Handle one Telegram update (callback_query from button taps)."""
    try:
        cb = update.get("callback_query") or {}
        if not cb:
            return                                    # not a button tap
        data = str(cb.get("data") or "")
        cb_id = cb.get("id")
        chat_id = str(((cb.get("message") or {}).get("chat") or {}).get("id") or "")
        # answer the callback (stops the loading spinner on his phone)
        await _tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
        if not _owner_ok(chat_id):
            log.warning("telegram callback from unauthorized chat %s ignored", chat_id)
            return
        if data.startswith("trade_"):
            # format: trade_SYMBOL_DIRECTION  (e.g. trade_AUD/USD_BUY)
            rest = data[len("trade_"):]
            for d in ("BUY", "SELL"):
                if rest.endswith("_" + d):
                    symbol, direction = rest[: -(len(d) + 1)], d
                    await _handle_take(symbol, direction)
                    return
        elif data.startswith("exec_"):
            # v128: EXECUTE ON XM — pull the LIVE signal levels, then queue
            # the command through every safety gate
            rest = data[len("exec_"):]
            for d in ("BUY", "SELL"):
                if rest.endswith("_" + d):
                    symbol, direction = rest[: -(len(d) + 1)], d
                    from .mt5_bridge import queue_command
                    try:
                        from .ledger import ledger
                        sig = next((s for s in ledger.latest_signals
                                    if s.get("symbol") == symbol
                                    and s.get("direction") == direction), None)
                    except Exception:
                        sig = None
                    if not sig or not sig.get("stop_loss") or not sig.get("tp1"):
                        await _send_followup(
                            f"⛔ No live {symbol} {direction} signal found — it may have "
                            f"expired. Check the Focus tab for the current levels.")
                        return
                    ok, reason = queue_command(
                        symbol, direction,
                        float(sig["stop_loss"]), float(sig["tp1"]),
                        market_open=bool(sig.get("market_open", True)),
                        source="telegram")
                    if ok:
                        await _send_followup(
                            f"🚀 <b>EXECUTE queued:</b> {symbol} {direction}\n"
                            f"SL {sig['stop_loss']} · TP {sig['tp1']} (close at TP1)\n"
                            f"The EA places it on XM within ~2 seconds — watch MT5.")
                    else:
                        friendly = {
                            "daily loss limit": "⛔ DAILY LOSS LIMIT — no more trades today",
                            "weekly loss limit": "⛔ WEEKLY LOSS LIMIT — stop for the week",
                            "halted (kill switch)": "⛔ KILL SWITCH active — trading halted",
                            "market closed": "⛔ Market is closed",
                            "bridge disabled": "⛔ The MT5 bridge is not enabled on the server",
                        }.get(reason, f"⛔ Refused: {reason}")
                        await _send_followup(f"{friendly}")
                    return
        elif data == "skip_signal":
            await _send_followup("⏭ Skipped — noted. Patience is a position too. "
                                 "No 🟢 signal = no trade is the rule working.")
            return
        elif data == "result_win":
            await _handle_result(win=True)
            return
        elif data == "result_loss":
            await _handle_result(win=False)
            return
    except Exception as exc:
        log.warning("telegram action failed (non-fatal): %s", str(exc)[:60])
