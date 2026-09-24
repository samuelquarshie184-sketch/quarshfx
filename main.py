"""
QUARSHFX Intelligence — main application.

FastAPI app serving the professional dashboard + a JSON API that the frontend
polls every few seconds. The background scan engine keeps the ledger fresh.
Phase 6 adds user accounts + per-user trade isolation via the auth router.
"""
from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core.config import get_settings, ASSETS, subscription_plans
from core import engine
from core.ledger import ledger
from core.market_sessions import market_status
from core.deriv_bridge import deriv_broker
from core.binance_bridge import binance_broker
from core.notifier import notification_log, send_email, _fmt_signal_html, _fmt_signal_text
from core.auth_routes import router as auth_router, current_user, bearer_token

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(name)s  %(levelname)s  %(message)s")
log = logging.getLogger("quarshfx")
settings = get_settings()

# Auto-select broker: Deriv (primary) if token set, else Binance if keys set,
# else Deriv (shows "not connected" until configured). Both share the same interface.
if deriv_broker.connected:
    broker = deriv_broker
    log.info("Broker: Deriv (%s)", settings.deriv_account_type)
elif binance_broker.connected:
    broker = binance_broker
    log.info("Broker: Binance (crypto spot)")
else:
    broker = deriv_broker
    log.info("Broker: none configured")

app = FastAPI(title="QUARSHFX Intelligence", version="1.0.0")
app.include_router(auth_router)

@app.middleware("http")
async def security_middleware(request, call_next):
    """Combined security middleware:
       - rate-limit SENSITIVE endpoints only (auth/payments/POST)
       - read-only GET polling endpoints are NOT rate-limited (they're safe)
       - add security headers to every response
       - never cache HTML/JS/CSS (fixes stale dashboard)"""
    from fastapi.responses import JSONResponse
    from core.security import rate_limiter, client_ip, SECURITY_HEADERS
    path = request.url.path
    method = request.method

    # ---- Rate limiting ONLY on sensitive endpoints ----
    # Auth and payments: always rate-limited (brute force protection)
    if path.startswith("/api/auth/") or path.startswith("/api/payments/"):
        ip = client_ip(request)
        if path.startswith("/api/auth/"):
            maxc, label = settings.rate_limit_max_auth, "auth"
        else:
            maxc, label = settings.rate_limit_max_pay, "payments"
        if not rate_limiter.allow(ip + ":" + label, maxc, settings.rate_limit_window_sec):
            return JSONResponse(
                {"detail": "Too many requests. Please slow down and try again shortly."},
                status_code=429,
                headers={"Retry-After": str(settings.rate_limit_window_sec), **SECURITY_HEADERS},
            )
    # POST/DELETE operations (trades, config changes): moderate rate limit
    elif method in ("POST", "DELETE", "PUT") and path.startswith("/api/"):
        ip = client_ip(request)
        if not rate_limiter.allow(ip + ":write", 30, settings.rate_limit_window_sec):
            return JSONResponse({"detail": "Rate limit exceeded."}, status_code=429,
                                headers={"Retry-After": str(settings.rate_limit_window_sec)})
    # GET requests to read-only endpoints: NO rate limiting (safe polling)

    response = await call_next(request)

    # ---- No-cache for everything except health ----
    if "api/health" not in path:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"

    # ---- Security headers on every response ----
    for k, v in SECURITY_HEADERS.items():
        response.headers[k] = v
    return response

BASE = engine.__file__.rsplit("/", 1)[0].rsplit("/", 1)[0]
app.mount("/static", StaticFiles(directory=f"{BASE}/static"), name="static")
templates = Jinja2Templates(directory=f"{BASE}/templates")

OWNER = {
    "name": "Samuel Kwame Quarshie",
    "email": "Samuelquarshie184@gmail.com",
    "phone": "+233 558 103 988",
    "location": "Accra, Ghana",
}


@app.on_event("startup")
async def _startup() -> None:
    from core.persistence import db
    db.connect()
    ledger.hydrate()
    log.info("Persistence ready — trade history & daily counter restored")
    from core import auth
    auth.ensure_schema()
    log.info("Auth ready — %d registered users", auth.user_count())
    import asyncio as _aio
    _aio.ensure_future(engine.bootstrap_model())
    _aio.ensure_future(engine._background_scan_loop())   # unattended-safe continuous scanner
    try:
        await engine.scan_once()
    except Exception as exc:
        log.warning("warmup scan failed (continuing): %s", exc)
    engine.start()
    # Email diagnostic — show clearly if email alerts are configured
    if settings.email_ready:
        log.info("📧 Email alerts READY — SMTP user: %s, sending to: %s", settings.smtp_user, settings.email_to)
    else:
        log.warning("📧 Email alerts DISABLED — SMTP_PASSWORD not set. Set it on Render to enable email alerts.")


@app.on_event("shutdown")
async def _shutdown() -> None:
    engine.stop()
    from core.persistence import db
    db.checkpoint()
    db.close()


# --------------------------------------------------------------------------- #
#  Pages
# --------------------------------------------------------------------------- #
@app.get("/", response_class=HTMLResponse)
async def landing(request: Request):
    """Public landing / monetization page (separate from the dashboard)."""
    return templates.TemplateResponse(
        request, "landing.html",
        {"app_name": settings.app_name, "owner": OWNER},
    )


@app.get("/app", response_class=HTMLResponse)
async def dashboard(request: Request):
    user = current_user(request)
    return templates.TemplateResponse(
        request, "dashboard.html",
        {"app_name": settings.app_name, "owner": OWNER,
         "assets": [a["symbol"] for a in ASSETS],
         "user": user, "is_demo": user.get("is_demo", 1) if user else True},
    )


@app.get("/training", response_class=HTMLResponse)
async def training(request: Request):
    return templates.TemplateResponse(
        request, "training.html",
        {"app_name": settings.app_name, "owner": OWNER},
    )


@app.get("/manifest.json")
async def manifest():
    from fastapi.responses import Response
    return Response(content=open(f"{BASE}/static/manifest.json").read(),
                    media_type="application/manifest+json")


@app.get("/sw.js")
async def service_worker():
    return FileResponse(f"{BASE}/static/sw.js", media_type="application/javascript")


@app.get("/offline")
async def offline():
    return HTMLResponse('<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{font-family:Segoe UI,Arial;background:#05080F;color:#E8EDF6;display:flex;align-items:center;justify-content:center;height:100vh;text-align:center}.c{max-width:360px;padding:30px}h1{color:#F7D774;font-size:22px}p{color:#9FB0CC;font-size:14px;line-height:1.6}b{color:#E0A92E}</style></head><body><div class="c"><h1>📶 You\'re offline</h1><p>QUARSHFX needs a connection for live market data. Your last cached signals will reappear once you reconnect.</p><p style="margin-top:16px;color:#5E6F8C;font-size:12px"><b>QUARSHFX Intelligence</b></p></div></body></html>')


# --------------------------------------------------------------------------- #
#  API
# --------------------------------------------------------------------------- #
@app.get("/api/health")
async def health():
    from core.engine import _last_scan_epoch
    import time as _time
    scan_age = int(_time.time() - _last_scan_epoch) if _last_scan_epoch else -1
    return {
        "status": "ok", "app": settings.app_name, "env": settings.app_env, "phase": 7,
        "scheduler_running": engine.scheduler.running,
        "last_scan_age_sec": scan_age,
        "scan_fresh": scan_age >= 0 and scan_age < 60,
    }


@app.get("/api/server-ip")
async def server_ip():
    """Returns the server's outbound IP address.
    Use this to add to Binance API IP restriction list."""
    import httpx
    try:
        async with httpx.AsyncClient(timeout=5.0) as c:
            r = await c.get("https://api.ipify.org?format=json")
            ip = r.json().get("ip", "unknown")
        return {"ip": ip, "note": "Add this IP to your Binance API IP restriction list"}
    except Exception:
        return {"ip": "unknown", "error": "could not determine server IP"}


@app.get("/api/market-status")
async def api_market_status():
    return market_status()


@app.get("/api/signals")
async def api_signals(quality: str = "pro"):
    """Return signals. quality=pro (default) shows only CLEAN A+/A grade signals
    (overbought/oversold RSI extremes are excluded). quality=all shows everything
    including B/C grade and RSI-extreme signals (flagged AUTO-SKIPPED)."""
    # SELF-HEALING: check scheduler on every poll. If it died, restart + scan.
    try:
        await engine.heartbeat()
    except Exception as exc:
        log.warning("heartbeat check failed (non-fatal): %s", str(exc)[:60])

    raw_signals = ledger.latest_signals
    if quality == "all":
        filtered = raw_signals
    else:
        # PRO MODE: clean A+/A only (excludes overbought/oversold RSI extremes
        # that are auto_trade_blocked). Only show signals the bot would trade.
        a_plus = [s for s in raw_signals if s.get("grade", "C") in ("A+", "A") and s.get("direction") != "NEUTRAL" and not s.get("auto_trade_blocked")]
        if a_plus:
            filtered = a_plus
        else:
            # No clean A+ signals right now — show best clean B grade available
            b_grade = [s for s in raw_signals if s.get("grade", "C") == "B" and s.get("direction") != "NEUTRAL" and not s.get("auto_trade_blocked")]
            if b_grade:
                filtered = b_grade
            else:
                # Market completely dead — show NEUTRAL placeholders
                filtered = [s for s in raw_signals if s.get("direction") == "NEUTRAL"][:3]

    # v116 LIVE GUARD: attach honest live-verdict fields to copies of the
    # signals (🟢 SAFE / 🟠 CAUTION / 🔴 NOT FOR LIVE / ⛔ NEWS RISK etc).
    # Never hides signals — only labels them (Option B philosophy).
    try:
        from core.live_guard import guard
        filtered = await guard.annotate(filtered)
    except Exception as exc:
        log.warning("live-guard annotate failed (non-fatal): %s", str(exc)[:60])

    return {
        "signals": filtered,
        "last_scan": ledger.last_scan,
        "server": market_status(),
        "quality_mode": quality,
        "total_scanned": len(raw_signals),
        "pro_signals": len([s for s in raw_signals if s.get("grade", "C") in ("A+", "A") and s.get("direction") != "NEUTRAL"]),
    }


@app.get("/api/signals/timeframe/{tf}")
async def api_signals_timeframe(tf: str):
    """Get signals computed at a specific timeframe (5m, 15m, 1h, 4h, 1d).
    Fetches fresh candle data at that interval per asset, then runs the V2 engine
    so each timeframe produces genuinely different signals (not cosmetic)."""
    from core.data_engine import fetch_all, fetch_timeframe
    from core.signal_engine_v2 import build_signal_v2
    from core.config import ASSETS
    valid_tfs = {"5m", "15m", "30m", "1h", "4h", "1d"}
    if tf not in valid_tfs:
        return {"error": "invalid timeframe", "valid": list(valid_tfs)}
    try:
        quotes = await fetch_all()
        qmap = {q["symbol"]: q for q in quotes}
        out = []
        for a in ASSETS:
            sym, kind, provider = a["symbol"], a["kind"], a["provider"]
            base = qmap.get(sym, {"symbol": sym, "kind": kind, "price": 0,
                                  "pip": a.get("pip", 0.0001)})
            try:
                closes = await fetch_timeframe(sym, provider, tf)
            except Exception:
                closes = []
            if not closes or len(closes) < 50:
                closes = base.get("candles", [])   # graceful fallback to live series
            q = dict(base)
            q["candles"] = closes
            q["kind"] = kind
            out.append(build_signal_v2(q))
        return {"signals": out, "timeframe": tf, "count": len(out)}
    except Exception as exc:
        return {"error": str(exc)[:100], "signals": []}


# ------------------------------------------------------------------ #
#  LIVE GUARD (v116) — real-account protection + live edge tracking
# ------------------------------------------------------------------ #
@app.get("/api/live-guard")
async def api_live_guard():
    """Live Guard status: loss counters, lockout flags, limits, spreads,
    recent manual trades. Drives the STOP banner + Tools panel."""
    from core.live_guard import guard
    return guard.full_status()


@app.post("/api/live-guard/toggle")
async def api_live_guard_toggle(request: Request):
    from core.live_guard import guard
    try:
        body = await request.json()
    except Exception:
        body = {}
    enabled = bool(body.get("enabled", not guard.is_enabled()))
    guard.set_enabled(enabled)
    log.info("Live Guard toggled: %s", enabled)
    return guard.full_status()


@app.post("/api/manual-trade")
async def api_manual_trade(request: Request):
    """Log the result of a manually-copied live trade (one tap: win/loss).
    Feeds the daily/weekly loss circuit breaker."""
    from core.live_guard import guard
    try:
        body = await request.json()
    except Exception:
        return {"error": "invalid JSON body"}
    res = guard.log_manual(
        symbol=str(body.get("symbol") or "?"),
        direction=str(body.get("direction") or "?"),
        result=str(body.get("result") or ""),
        stake=body.get("stake"),
        note=str(body.get("note") or ""),
    )
    return res if "error" in res else {"ok": True, "status": res}


@app.get("/api/manual-trades")
async def api_manual_trades(limit: int = 50):
    from core.live_guard import guard
    return {"trades": guard.manual_list(limit), "status": guard.manual_status()}


@app.post("/api/manual-trades/reset")
async def api_manual_trades_reset(request: Request):
    """OWNER: clear the manual trade log after review."""
    from core.live_guard import guard
    guard.manual_reset()
    return {"ok": True, "status": guard.manual_status()}


@app.get("/api/live-edge")
async def api_live_edge():
    """REAL live edge: every emitted signal auto-resolved against actual
    prices (TP1 = +1R win, SL = -1R loss). Per-pair live PF vs backtest PF."""
    from core.live_guard import guard
    return guard.edge_report()


# ------------------------------------------------------------------ #
#  v120 PROP FIRM PACK — challenge tracker, trade delete, digest
# ------------------------------------------------------------------ #
@app.get("/api/challenge")
async def api_challenge_get():
    """Prop firm challenge status: config + computed limits/progress/verdict."""
    from core.challenge import status, PROVIDER_PRESETS
    return {"status": status(), "presets": PROVIDER_PRESETS}


@app.post("/api/challenge")
async def api_challenge_set(request: Request):
    """Set or update the challenge configuration."""
    from core.challenge import set_config, status
    try:
        body = await request.json()
    except Exception:
        return {"error": "invalid JSON body"}
    res = set_config(body)
    if "error" in res:
        return res
    return {"ok": True, "status": status()}


@app.post("/api/challenge/reset")
async def api_challenge_reset(request: Request):
    """OWNER: clear the challenge AND the manual trade log (fresh start)."""
    from core.challenge import reset, status
    reset()
    return {"ok": True, "status": status()}


@app.delete("/api/manual-trade/{trade_id}")
async def api_manual_trade_delete(trade_id: int):
    """Delete a mis-logged manual trade (keeps the challenge accurate)."""
    from core.live_guard import guard
    from core.challenge import status
    ok = guard.delete_manual(trade_id)
    return {"ok": ok, "status": guard.manual_status(), "challenge": status() if ok else None}


# ------------------------------------------------------------------ #
#  v128 XM/MT5 AUTO-EXECUTION BRIDGE (EA polls these)
# ------------------------------------------------------------------ #
@app.get("/api/mt5/pending")
async def mt5_pending(token: str = ""):
    """EA poll (every 2s): pending commands, HALT, or EMPTY. Plain text."""
    from core.mt5_bridge import pending_commands
    return PlainTextResponse(pending_commands(token))


@app.post("/api/mt5/result")
async def mt5_result(request: Request):
    """EA reports fills/closures/open positions (pipe protocol in body)."""
    from core.mt5_bridge import report_result
    try:
        body = (await request.body()).decode("utf-8", "ignore")
    except Exception:
        body = ""
    token = request.query_params.get("token", "")
    return report_result(token, body)


@app.post("/api/mt5/halt")
async def mt5_halt(request: Request):
    """OWNER: kill switch — EA closes all its positions and stops trading."""
    from core.mt5_bridge import set_halt, status
    try:
        body = await request.json()
    except Exception:
        body = {}
    set_halt(bool(body.get("halt", True)))
    return {"ok": True, "status": status()}


@app.post("/api/mt5/test-trade")
async def mt5_test_trade(request: Request):
    """OWNER: queue a minimal TEST command to verify the full auto-execution
    chain end-to-end (server -> EA -> order on the demo chart). Runs through
    every normal gate; 40-pip SL/TP so it resolves quickly."""
    from core.mt5_bridge import queue_command
    from core.ledger import ledger
    try:
        body = await request.json()
    except Exception:
        body = {}
    sym = str(body.get("symbol") or "AUD/USD")
    if sym not in ("AUD/USD", "USD/JPY", "XAU/USD"):
        return {"ok": False, "reason": "test symbol must be AUD/USD, USD/JPY or XAU/USD"}
    sig = next((s for s in ledger.latest_signals if s.get("symbol") == sym), None)
    price = (sig or {}).get("price") or 0.0
    if not price:
        return {"ok": False, "reason": f"no {sym} price available yet — wait for the first scan"}
    if sym == "XAU/USD":
        sl = round(price - 20.0, 2)     # $20 test stop on gold
        tp = round(price + 20.0, 2)
    elif sym == "USD/JPY":
        sl = round(price - 0.60, 3)     # 60-pip test stop on JPY
        tp = round(price + 0.60, 3)
    else:
        sl = round(price - 0.0040, 5)   # 40-pip test stop on AUD
        tp = round(price + 0.0040, 5)
    ok, reason = queue_command(sym, "BUY", sl, tp, market_open=True, source="test")
    return {"ok": ok, "reason": reason,
            "detail": (f"TEST BUY {sym} queued (SL {sl} / TP {tp}) — watch MT5, "
                       "the order appears within ~2 seconds") if ok else None}


@app.get("/api/mt5/status")
async def mt5_status():
    """Bridge status: enabled, mode, halted, EA heartbeat, recent commands."""
    from core.mt5_bridge import status
    return status()


@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request):
    """v127: receives Telegram button-tap updates (signal buttons -> trade
    logging + loss-limit enforcement). Register with Telegram via
    POST /api/telegram/webhook/setup after deploying."""
    secret = request.headers.get("x-telegram-bot-api-secret-token", "")
    if settings.telegram_webhook_secret and secret != settings.telegram_webhook_secret:
        raise HTTPException(403, "bad secret token")
    try:
        update = await request.json()
    except Exception:
        return {"ok": True}
    try:
        from core.telegram_actions import process_update
        await process_update(update)
    except Exception as exc:
        log.warning("telegram webhook processing failed (non-fatal): %s", str(exc)[:60])
    return {"ok": True}


@app.post("/api/telegram/webhook/setup")
async def telegram_webhook_setup(request: Request):
    """OWNER: register the webhook with Telegram so the signal buttons work.
    NOTE: after this, the getUpdates link will return empty — that's expected."""
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return {"configured": False, "error": "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set on Render"}
    import httpx
    base = str(request.base_url).rstrip("/")
    url = f"{base}/api/telegram/webhook"
    payload = {"url": url, "allowed_updates": ["callback_query"]}
    if settings.telegram_webhook_secret:
        payload["secret_token"] = settings.telegram_webhook_secret
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.post(f"https://api.telegram.org/bot{settings.telegram_bot_token}/setWebhook", json=payload)
    try:
        ok = r.json().get("ok", False)
    except Exception:
        ok = False
    return {"configured": ok, "webhook_url": url,
            "hint": "Tap ✅ on your latest signal message to test" if ok else f"Telegram refused: {r.text[:100]}"}


@app.post("/api/digest/test")
async def api_digest_test():
    """Send the daily digest email right now (verification)."""
    from core.digest import build_digest
    from core.notifier import send_email
    d = build_digest()
    sent = send_email(d["text"], html=d["html"], subject=d["subject"])
    return {"sent": sent, "preview": d["text"]}


@app.get("/api/focus-signals")
async def api_focus_signals():
    """FOCUS TAB (v118): only the tradable pairs — the mean-reversion
    candidates with the only positive after-cost edge (AUD/USD, USD/JPY)
    PLUS any pair the Live Edge tracker auto-promotes (live PF >= 1.15 over
    20+ resolved signals). Everything else stays on the other tabs."""
    from core.live_guard import guard, PAIR_EVIDENCE, focus_pairs, LIVE_RECOMMENDED
    focus_syms = sorted(focus_pairs())
    raw = {s.get("symbol"): s for s in ledger.latest_signals if s.get("symbol") in focus_syms}
    sigs = [dict(raw[sym]) for sym in focus_syms if sym in raw]
    try:
        sigs = await guard.annotate(sigs)
    except Exception:
        pass
    edge: dict = {}
    try:
        for p in guard.edge_report().get("pairs", []):
            edge[p["symbol"]] = p
    except Exception:
        pass
    out = []
    for s in sigs:
        sym = s.get("symbol")
        ev = PAIR_EVIDENCE.get(sym, {})
        try:
            _r = s.get("rsi")
            rsi = round(float(_r) if _r is not None else 50.0, 1)   # 0.0 is a REAL value
        except Exception:
            rsi = 50.0
        _dxy_txt = {"weak": "dollar WEAK — buys allowed",
                    "strong": "dollar STRONG — DXY filter BLOCKS buys",
                    "unknown": ""}.get(str(s.get("dxy_regime") or "unknown"), "")
        if s.get("strategy") == "gold_d1":
            # v131: gold uses DAILY RSI(2) zones (fires under 10, not 32)
            _blk = {"trend": " · gold BELOW its 200-day average — stand aside",
                    "dxy": " · DXY filter blocks buys"}.get(str(s.get("blocked_by") or ""), "")
            if rsi <= 10:
                zone, zone_note = "buy_active", (f"RSI(2) D1 {rsi} — DEEP DIP · Dip-Buyer trigger ACTIVE"
                                                 + (f" · {_dxy_txt}" if _dxy_txt else "") + _blk)
            elif rsi <= 25:
                zone, zone_note = "near_buy", (f"RSI(2) D1 {rsi} — approaching the <10 dip-buy trigger"
                                               + (f" · {_dxy_txt}" if _dxy_txt else ""))
            else:
                zone, zone_note = "wait", (f"RSI(2) D1 {rsi} — no dip setup. Fires under 10 with the dollar weak"
                                           + (f" · {_dxy_txt}" if _dxy_txt else ""))
        elif rsi <= 32:
            zone, zone_note = "buy_active", f"RSI {rsi} — OVERSOLD · MR BUY zone ACTIVE"
        elif rsi >= 68:
            zone, zone_note = "sell_active", f"RSI {rsi} — OVERBOUGHT · MR SELL zone ACTIVE"
        elif rsi <= 42:
            zone, zone_note = "near_buy", f"RSI {rsi} — approaching BUY zone (signal fires under 32)"
        elif rsi >= 58:
            zone, zone_note = "near_sell", f"RSI {rsi} — approaching SELL zone (signal fires over 68)"
        else:
            zone, zone_note = "wait", f"RSI {rsi} — mid-range · no MR edge here. WAIT."
        e = edge.get(sym, {})
        # v125 SESSION INTELLIGENCE: current session + the pair's historical
        # best hours (from the 60d hour-of-day MR analysis — informational,
        # not a hard filter; hard session filters tested WORSE)
        try:
            from datetime import datetime as _dt, timezone as _tz
            _h = _dt.now(_tz.utc).hour
            _wd = _dt.now(_tz.utc).weekday()
            if _wd >= 5:
                _sess = "Weekend — forex closed"
            elif _h < 8:
                _sess = "Asian session (00-08 UTC)"
            elif _h < 16:
                _sess = "London session (08-16 UTC)"
            elif _h < 21:
                _sess = "New York session (16-21 UTC)"
            else:
                _sess = "Late Sydney (21-24 UTC)"
        except Exception:
            _sess = ""
        _best = {
            "AUD/USD": "Best hours: Asia + London (00-16 UTC) — Asia strongest historically; NY weakest",
            "USD/JPY": "Best hours: Asia (00-08 UTC); London/NY historically flat",
        }.get(sym, "Best hours: London + NY (08-21 UTC)")
        out.append({
            "symbol": sym, "kind": s.get("kind"),
            "engine": "mean-reversion" if s.get("strategy") == "mean_reversion" else ev.get("engine", "trend"),
            "signal": s, "rsi": rsi, "zone": zone, "zone_note": zone_note,
            "market_open": s.get("market_open", True),
            "session_now": _sess, "best_hours": _best,
            "net_pf_60d": ev.get("net_pf_60d"), "net_pf_2y": ev.get("net_pf_2y"),
            "evidence_status": ev.get("status", ""),
            "live_edge": {"win": e.get("win", 0), "loss": e.get("loss", 0),
                          "open": e.get("open", 0), "live_pf": e.get("live_pf")},
            "auto_promoted": sym in LIVE_RECOMMENDED,
        })
    watch = [{"symbol": sym, "net_pf_60d": ev["net_pf_60d"], "status": ev["status"]}
             for sym, ev in PAIR_EVIDENCE.items() if sym not in focus_syms]
    # v120 CORRELATION GUARD: both MR pairs are USD-driven — if both signal
    # together it's often ONE dollar move with two tickets. Warn, don't block.
    correlation = None
    active_syms = [p["symbol"] for p in out
                   if (p.get("signal") or {}).get("direction") in ("BUY", "SELL")]
    if "AUD/USD" in active_syms and "USD/JPY" in active_syms:
        correlation = ("⚠️ AUD/USD and USD/JPY are BOTH signaling — both are USD-driven, "
                       "so this is often ONE move with two tickets. Professional rule: take "
                       "only the stronger signal (higher grade/strength), skip the other.")
    return {
        "pairs": out,
        "rules": [
            "Only trade pairs shown on this tab",
            "Market entry is correct for these pairs (no limit orders needed)",
            "Risk max 1% per trade — use the sizer below the cards",
            "Close at TP1 — no holding for bigger profit",
            "2 losses in a day or 4 in a week = STOP (the banner enforces it)",
            "No own trades — no 🟢 signal on this tab = NO trade today",
        ],
        "watchlist": watch,
        "correlation": correlation,
        "note": "Pairs earn a place on this tab automatically when the Live Edge tracker "
                "confirms live PF >= 1.15 over 20+ resolved signals.",
    }


@app.post("/api/position-size")
async def api_position_size(request: Request):
    """Risk-first position sizer: balance + risk% + SL distance → lot size."""
    from core.live_guard import guard
    try:
        b = await request.json()
        return guard.position_size(
            balance=float(b.get("balance") or 0),
            risk_pct=float(b.get("risk_pct") or 1.0),
            symbol=str(b.get("symbol") or "GBP/USD"),
            entry=float(b.get("entry") or 0),
            sl=float(b.get("sl") or 0),
        )
    except Exception as exc:
        return {"error": str(exc)[:80]}


@app.get("/api/proven-pairs")
async def proven_pairs():
    """Proven-pairs live performance vs their cost-adjusted backtest reference.
    v116: reference PF figures are NET of realistic Exness spreads, from the
    live-faithful 60-day backtest (see core/live_guard.py PAIR_EVIDENCE). The
    old gross PF 1.2-1.6 figures were not cost-adjusted and did not match the
    live engine's lookback — they overstated the edge."""
    PROVEN = [
        {"symbol": "AUD/USD", "bt_wr": 62.3, "bt_pf": 2.16, "bt_net_r": 10.6, "verdict": "MR engine — best candidate (2y: 0.98, confirming live)"},
        {"symbol": "USD/JPY", "bt_wr": 50.1, "bt_pf": 1.15, "bt_net_r": 1.8, "verdict": "MR engine — thin 60d (2y: 0.66, unproven)"},
        {"symbol": "USD/CAD", "bt_wr": 50.4, "bt_pf": 0.91, "bt_net_r": -1.7, "verdict": "No after-cost edge — paper only"},
        {"symbol": "GBP/USD", "bt_wr": 45.4, "bt_pf": 0.39, "bt_net_r": -12.4, "verdict": "No after-cost edge — paper only (market entry: 0.89)"},
        {"symbol": "USD/CHF", "bt_wr": 50.3, "bt_pf": 0.41, "bt_net_r": -19.4, "verdict": "No after-cost edge — paper only"},
        {"symbol": "XAG/USD", "bt_wr": 48.4, "bt_pf": 0.51, "bt_net_r": -13.4, "verdict": "No after-cost edge — paper only"},
        {"symbol": "BTC/USD", "bt_wr": 49.4, "bt_pf": 0.31, "bt_net_r": -28.0, "verdict": "No after-cost edge — paper only"},
    ]
    out = []
    for p in PROVEN:
        sym = p["symbol"]
        trades = [t for t in ledger.history if t.get("symbol") == sym]
        wins = [t for t in trades if (t.get("pnl") or 0) > 0]
        live_wr = round(len(wins) / len(trades) * 100, 1) if trades else None
        live_pnl = round(sum((t.get("pnl") or 0) for t in trades), 2)
        cur = next((s for s in ledger.latest_signals if s.get("symbol") == sym), {})
        out.append({
            "symbol": sym, "verdict": p["verdict"],
            "backtest_wr": p["bt_wr"], "backtest_pf": p["bt_pf"], "backtest_net_r": p["bt_net_r"],
            "live_trades": len(trades), "live_wins": len(wins),
            "live_wr": live_wr, "live_net_pnl": live_pnl,
            "current_direction": cur.get("direction", "NEUTRAL"),
            "current_strength": cur.get("strength", 0),
            "market_open": cur.get("market_open", True),
        })
    return {"pairs": out, "mode": ledger.settings["mode"]}


@app.get("/api/propfirm-signals")
async def propfirm_signals():
    """Prop firm trading signals — top 3 proven pairs only (GBP/USD, USD/JPY, XAG/USD).
    Includes entry triggers, limit-order advice, session timing, and professional guidance."""
    from datetime import datetime, timezone
    from datetime import datetime, timezone
    _h = datetime.now(timezone.utc).hour
    _is_summer = 3 <= datetime.now(timezone.utc).month <= 10
    _london_start = 7 if _is_summer else 8   # DST-adjusted (Accra = UTC+0)
    _ny_start = 12 if _is_summer else 13
    _london_ny = f"{_ny_start}:00-{_ny_start+4}:00 Accra (London+NY)"
    _london_only = f"{_london_start}:00 AM-{_london_start+9}:00 PM Accra (London)"
    PROP = [
        {"symbol": "GBP/USD", "engine": "trend", "entry_mode": "pullback", "best_time": _london_ny},
        {"symbol": "USD/JPY", "engine": "mean-reversion", "entry_mode": "market", "best_time": "Any time (RSI extremes)"},
        {"symbol": "XAG/USD", "engine": "trend", "entry_mode": "pullback", "best_time": _london_only},
        {"symbol": "BTC/USD", "engine": "trend", "entry_mode": "pullback", "best_time": "24/7 — any time"},
    ]
    ms = market_status()
    forex_open = ms.get("forex_open", False)
    # Check for imminent high-impact news (within 30 min)
    upcoming_news = 0
    try:
        from core.economic_calendar import upcoming_high_impact
        events = await upcoming_high_impact(1)
        upcoming_news = events[0].get("in", 0) if events else 0
    except Exception:
        pass
    out = []
    for p in PROP:
        sym = p["symbol"]
        sig = next((s for s in ledger.latest_signals if s.get("symbol") == sym), None)
        if not sig:
            out.append({**p, "direction": "NEUTRAL", "strength": 0, "grade": "C",
                        "trigger": "NO_SIGNAL", "advice": "No active signal", "market_open": False})
            continue
        d = sig.get("direction", "NEUTRAL")
        st = sig.get("strength", 0)
        gr = sig.get("grade", "C")
        mo = sig.get("market_open", True)
        pb = sig.get("pullback_entry")
        pb_rr = sig.get("pullback_rr")
        if not mo:
            trigger, advice = "MARKET_CLOSED", f"Market CLOSED. Wait for {p['best_time']}."
        elif d == "NEUTRAL" or st < 50:
            trigger, advice = "WAIT", "No strong signal. Wait for A+/A grade."
        elif gr == "A+" and st >= 70:
            # Prop Firm: A+ ONLY + hard news suppression
            if upcoming_news:
                trigger, advice = "NEWS_BLOCK", f"🔴 HIGH-IMPACT NEWS — DO NOT TRADE (wait {upcoming_news} min)"
            elif pb:
                trigger, advice = "LIMIT_READY", f"STRONG A+! Place LIMIT at {pb} (1:{pb_rr} R:R)"
            else:
                trigger, advice = "ENTER_NOW", "STRONG A+! Enter at MARKET. Close at TP1."
        elif gr == "A" and st >= 65:
            trigger, advice = "WATCH", "Grade A (not A+) — Prop Firm requires A+ only. Watch for upgrade."
        elif gr == "B" and st >= 55:
            trigger, advice = "WATCH", "Moderate (B). Wait for A+ grade."
        else:
            trigger, advice = "WAIT", "Signal too weak. Only A+/A grade."
        out.append({**p, "direction": d, "strength": st, "grade": gr,
                    "entry": sig.get("entry"), "stop_loss": sig.get("stop_loss"),
                    "tp1": sig.get("tp1"), "tp2": sig.get("tp2"), "tp3": sig.get("tp3"),
                    "pullback_entry": pb, "pullback_rr": pb_rr,
                    "market_open": mo, "rsi": sig.get("rsi"), "regime": sig.get("regime"),
                    "price": sig.get("price"), "strategy": sig.get("strategy", "trend"),
                    "trigger": trigger, "advice": advice, "decimals": sig.get("decimals", 2),
                    "rsi_detail": f"RSI {sig.get('rsi', 0)} — MR fires <32 or >68" if p["engine"] == "mean-reversion" else f"RSI {sig.get('rsi', 0)} — trend confluence",
                    "entry_mode": p["entry_mode"]})
    active = [p for p in out if p.get("trigger") in ("LIMIT_READY", "ENTER_NOW")]
    overall = ("Forex CLOSED - wait for markets" if not forex_open else
               f"{len(active)} STRONG signal(s) active!" if active else
               "No strong signals - wait for A+/A setups")
    # News advisory
    try:
        from core.news_feed import fetch_news
        from core.economic_calendar import upcoming_high_impact
        upcoming = await upcoming_high_impact(4)
        news = await fetch_news()
        bearish_kw = ['crash','fall','drop','bear','pessimistic','slump','plunge','tumble','decline','loss','fear','warning','risk']
        bullish_kw = ['rally','surge','gain','rise','bull','optimistic','soar','jump','climb','rebound']
        bear = sum(1 for n in news[:15] if any(w in (n.get('title') or '').lower() for w in bearish_kw))
        bull = sum(1 for n in news[:15] if any(w in (n.get('title') or '').lower() for w in bullish_kw))
        if upcoming:
            news_adv = f"🔴 HIGH-IMPACT NEWS ({len(upcoming)} events in 4h) — DO NOT TRADE"
        elif bear >= 3 and bear > bull:
            news_adv = f"🟡 News BEARISH — avoid BUY signals"
        elif bull >= 3 and bull > bear:
            news_adv = f"🟡 News BULLISH — avoid SELL signals"
        else:
            news_adv = "🟢 News balanced — safe to trade"
    except Exception:
        news_adv = ""
    return {"pairs": out, "overall": overall, "forex_open": forex_open,
            "session": ms.get("notes", ""), "server_time": ms.get("server_time_utc", ""),
            "news_advisory": news_adv}


@app.get("/api/stocks")
async def stocks_signals():
    """Stock signals — filtered from the live scan. Stocks (AAPL, TSLA, NVDA, MSFT,
    AMZN, GOOGL) are scanned by the same V2 engine with stock-adaptive params."""
    stocks = [s for s in ledger.latest_signals if s.get("kind") == "stock"]
    return {"signals": stocks, "count": len(stocks)}


@app.get("/api/scan-chart")
async def scan_chart(symbol: str, tf: str = "1h"):
    """Multi-TF Chart Scanner — scans 3 timeframes at once, shows alignment."""
    from core.data_engine import fetch_timeframe
    from core.signal_engine_v2 import build_signal_v2, mean_reversion_signal, MR_PAIRS
    import httpx as _hx
    asset = next((a for a in ASSETS if a["symbol"] == symbol), None)
    if not asset:
        return {"error": f"unknown symbol {symbol}"}
    if tf not in {"5m", "15m", "30m", "1h", "4h", "1d"}:
        return {"error": "invalid tf"}
    tf_chain = {"5m": ["5m", "15m", "1h"], "15m": ["15m", "1h", "4h"], "30m": ["30m", "1h", "4h"],
                "1h": ["15m", "1h", "4h"], "4h": ["1h", "4h", "1d"], "1d": ["4h", "1d"]}
    tfs = tf_chain.get(tf, ["15m", "1h", "4h"])

    async def _fetch(interval):
        try:
            return await fetch_timeframe(symbol, asset["provider"], interval)
        except Exception:
            return []

    results = []
    for t in tfs:
        closes = await _fetch(t)
        if not closes or len(closes) < 50:
            results.append({"tf": t, "direction": "NO_DATA", "strength": 0})
            continue
        quote = {"symbol": symbol, "kind": asset["kind"], "price": closes[-1],
                 "pip": asset.get("pip", 0.01), "candles": closes, "ts": 1, "live": True}
        sig = mean_reversion_signal(quote) if symbol in MR_PAIRS else build_signal_v2(quote)
        results.append({
            "tf": t, "direction": sig["direction"], "strength": sig["strength"],
            "grade": sig["grade"], "rsi": sig.get("rsi", 50),
            "entry": sig.get("entry"), "stop_loss": sig.get("stop_loss"),
            "tp1": sig.get("tp1"), "pullback_entry": sig.get("pullback_entry"),
            "pullback_rr": sig.get("pullback_rr"), "regime": sig.get("regime", ""),
            "candles": len(closes), "decimals": sig.get("decimals", 2),
        })
    primary = next((r for r in results if r.get("tf") == tf), results[0] if results else {})
    pd_ = primary.get("direction", "NEUTRAL")
    aligned = sum(1 for r in results if r.get("direction") == pd_ and pd_ != "NEUTRAL")
    if pd_ == "NEUTRAL" or pd_ == "NO_DATA":
        alignment = "no_signal"
    elif aligned == len([r for r in results if r.get("direction") != "NO_DATA"]):
        alignment = "full"
    elif aligned >= 2:
        alignment = "partial"
    else:
        alignment = "conflict"
    # News advisory for this scan
    news_note = ""
    try:
        from core.news_feed import fetch_news
        from core.economic_calendar import upcoming_high_impact
        upcoming = await upcoming_high_impact(4)
        news = await fetch_news()
        bearish_kw = ['crash','fall','drop','bear','pessimistic','slump','plunge','tumble','decline','loss','fear','warning','risk']
        bullish_kw = ['rally','surge','gain','rise','bull','optimistic','soar','jump','climb','rebound']
        bear = sum(1 for n in news[:15] if any(w in (n.get('title') or '').lower() for w in bearish_kw))
        bull = sum(1 for n in news[:15] if any(w in (n.get('title') or '').lower() for w in bullish_kw))
        if upcoming:
            news_note = f"🔴 HIGH-IMPACT NEWS IMMINENT ({len(upcoming)} events in 4h) — DO NOT TRADE"
        elif bear >= 3 and bear > bull:
            news_note = f"🟡 NEWS BEARISH ({bear} bearish vs {bull} bullish) — avoid BUY signals"
        elif bull >= 3 and bull > bear:
            news_note = f"🟡 NEWS BULLISH ({bull} bullish vs {bear} bearish) — avoid SELL signals"
        else:
            news_note = "🟢 News balanced — safe to follow technical signal"
    except Exception:
        news_note = ""
    return {"symbol": symbol, "timeframe": tf, "results": results,
            "primary": primary, "alignment": alignment, "aligned_count": aligned,
            "news_note": news_note}


@app.get("/api/news-advisory")
async def news_advisory():
    """Professional news-based trading advisory — reads trending news sentiment,
    checks upcoming high-impact events, and tells you whether to TRADE or WAIT."""
    from core.news_feed import fetch_news
    from core.economic_calendar import upcoming_high_impact
    news = await fetch_news()
    bullish, bearish = [], []
    crypto_bull, crypto_bear, stock_bull, stock_bear = [], [], [], []
    for n in news[:30]:
        t = (n.get('title') or '').lower()
        ntype = n.get('type', '')
        title = n.get('title', '')[:65]
        is_bull = any(w in t for w in ['rally', 'surge', 'gain', 'rise', 'bull', 'optimistic', 'soar', 'jump', 'climb', 'rebound'])
        is_bear = any(w in t for w in ['crash', 'fall', 'drop', 'bear', 'pessimistic', 'slump', 'plunge', 'tumble', 'decline', 'loss', 'fear', 'warning', 'risk'])
        if is_bull:
            bullish.append(title)
            if ntype == 'crypto': crypto_bull.append(title)
            elif ntype == 'stocks': stock_bull.append(title)
        elif is_bear:
            bearish.append(title)
            if ntype == 'crypto': crypto_bear.append(title)
            elif ntype == 'stocks': stock_bear.append(title)
    try:
        upcoming = await upcoming_high_impact(4)
    except Exception:
        upcoming = []
    if upcoming:
        advisory = "🔴 WAIT — High-impact news imminent. Do NOT open new trades until it passes."
        status = "wait"
        reason = f"{len(upcoming)} high-impact event(s) in the next 4 hours"
    elif len(bearish) >= 3 and len(bearish) > len(bullish):
        advisory = "🟡 CAUTION — News sentiment is BEARISH. Avoid BUY signals; news may push price down."
        status = "caution"
        reason = f"{len(bearish)} bearish vs {len(bullish)} bullish headlines"
    elif len(bullish) >= 3 and len(bullish) > len(bearish):
        advisory = "🟡 CAUTION — News sentiment is BULLISH. Avoid SELL signals; news may push price up."
        status = "caution"
        reason = f"{len(bullish)} bullish vs {len(bearish)} bearish headlines"
    else:
        advisory = "🟢 TRADE — News sentiment is balanced. Safe to follow your technical signals."
        status = "trade"
        reason = "No major news conflicts detected"
    # Crypto + stock specific sentiment
    crypto_note = ""
    if len(crypto_bear) > len(crypto_bull) + 1:
        crypto_note = f"🟡 Crypto news BEARISH ({len(crypto_bear)} vs {len(crypto_bull)}) — avoid crypto BUY"
    elif len(crypto_bull) > len(crypto_bear) + 1:
        crypto_note = f"🟡 Crypto news BULLISH ({len(crypto_bull)} vs {len(crypto_bear)}) — avoid crypto SELL"
    stock_note = ""
    if len(stock_bear) > len(stock_bull) + 1:
        stock_note = f"🟡 Stock news BEARISH ({len(stock_bear)} vs {len(stock_bull)}) — avoid stock BUY"
    elif len(stock_bull) > len(stock_bear) + 1:
        stock_note = f"🟡 Stock news BULLISH ({len(stock_bull)} vs {len(stock_bear)}) — avoid stock SELL"
    return {"advisory": advisory, "status": status, "reason": reason,
            "sentiment": {"bullish": len(bullish), "bearish": len(bearish)},
            "crypto_sentiment": {"bullish": len(crypto_bull), "bearish": len(crypto_bear), "note": crypto_note},
            "stock_sentiment": {"bullish": len(stock_bull), "bearish": len(stock_bear), "note": stock_note},
            "bullish_headlines": bullish[:3], "bearish_headlines": bearish[:3],
            "crypto_headlines": (crypto_bull + crypto_bear)[:3],
            "stock_headlines": (stock_bull + stock_bear)[:3],
            "upcoming_events": [{"title": e.get("title", ""), "country": e.get("country", ""),
                                 "impact": e.get("impact", ""), "in_min": e.get("in", 0)} for e in upcoming[:3]]}



@app.get("/api/news-trading")
async def news_trading():
    """News Trading Intelligence — combines news sentiment + fundamentals + V2 technical signals.
    Only shows trades where news ALIGNMENT agrees with the technical direction.
    Also shows upcoming events and per-currency news sentiment."""
    from core.news_feed import fetch_news
    from core.economic_calendar import upcoming_high_impact
    from datetime import datetime, timezone

    # 1. Get news sentiment per currency
    news = await fetch_news()
    currency_sentiment = {}
    currency_map = {
        'USD': ['us dollar', 'dollar', 'fed', 'federal reserve', 'us ', 'united states', 'america', 'treasury', 'nfp', 'cpi', 'gdp'],
        'EUR': ['euro', 'ecb', 'european central bank', 'eurozone', 'germany', 'france', 'eu '],
        'GBP': ['pound', 'sterling', 'boe', 'bank of england', 'uk ', 'britain', 'british'],
        'JPY': ['yen', 'boj', 'bank of japan', 'japan', 'japanese'],
        'CHF': ['franc', 'swiss', 'snb', 'switzerland'],
        'AUD': ['aussie', 'australian dollar', 'rba', 'australia'],
        'CAD': ['loonie', 'canadian dollar', 'boc', 'canada', 'canadian'],
        'XAU': ['gold', 'xau', 'comex gold', 'bullion'],
        'XAG': ['silver', 'xag', 'comex silver'],
        'BTC': ['bitcoin', 'btc', 'crypto'],
        'ETH': ['ethereum', 'eth', 'ether'],
        'STOCKS': ['stock', 'equity', 'shares', 'nasdaq', 's&p', 'dow', 'aapl', 'tsla', 'nvda', 'msft', 'amzn', 'googl'],
    }
    bullish_kw = ['rally', 'surge', 'gain', 'rise', 'bull', 'optimistic', 'soar', 'jump', 'climb', 'rebound', 'strength', 'strong', 'upbeat', 'boost', 'rally']
    bearish_kw = ['crash', 'fall', 'drop', 'bear', 'pessimistic', 'slump', 'plunge', 'tumble', 'decline', 'loss', 'fear', 'warning', 'risk', 'weak', 'selloff', 'concern', 'doubt']

    for n in news[:30]:
        title = (n.get('title') or '').lower()
        is_bull = any(w in title for w in bullish_kw)
        is_bear = any(w in title for w in bearish_kw)
        if not (is_bull or is_bear):
            continue
        for curr, keywords in currency_map.items():
            if any(k in title for k in keywords):
                if curr not in currency_sentiment:
                    currency_sentiment[curr] = {'bullish': 0, 'bearish': 0, 'headlines': []}
                if is_bull:
                    currency_sentiment[curr]['bullish'] += 1
                elif is_bear:
                    currency_sentiment[curr]['bearish'] += 1
                if len(currency_sentiment[curr]['headlines']) < 3:
                    currency_sentiment[curr]['headlines'].append(n.get('title', '')[:60])

    # Derive sentiment direction per currency
    for curr, s in currency_sentiment.items():
        total = s['bullish'] + s['bearish']
        if total == 0:
            s['direction'] = 'NEUTRAL'
        elif s['bullish'] > s['bearish']:
            s['direction'] = 'BULLISH'
            s['strength'] = round(s['bullish'] / total * 100)
        else:
            s['direction'] = 'BEARISH'
            s['strength'] = round(s['bearish'] / total * 100)

    # 2. Get upcoming high-impact events
    try:
        upcoming = await upcoming_high_impact(4)
    except Exception:
        upcoming = []
    events = [{"title": e.get("title",""), "country": e.get("country",""),
               "impact": e.get("impact",""), "in_min": e.get("in",0)} for e in upcoming[:5]]

    # 3. Combine with V2 technical signals — check alignment
    _allow = {a.strip() for a in (get_settings().auto_trade_assets or "").split(",") if a.strip()}
    aligned_signals = []
    conflicting_signals = []

    for s in ledger.latest_signals:
        sym = s.get("symbol", "")
        d = s.get("direction", "NEUTRAL")
        if d == "NEUTRAL" or s.get("strength", 0) < 50:
            continue
        # Determine which currencies this pair involves
        base_currencies = []
        if "/" in sym:
            base, quote = sym.split("/")
            base_currencies = [base[:3], quote[:3]]
        elif s.get("kind") == "stock":
            base_currencies = ["STOCKS"]
        elif s.get("kind") == "crypto":
            base_currencies = [sym.split("/")[0][:3] if "/" in sym else "BTC"]

        # Check news alignment
        news_dir = "NEUTRAL"
        news_strength = 0
        for curr in base_currencies:
            if curr in currency_sentiment:
                cs = currency_sentiment[curr]
                if cs.get('direction') == 'BULLISH':
                    if news_dir == 'NEUTRAL' or cs.get('strength',0) > news_strength:
                        news_dir = 'BULLISH'; news_strength = cs.get('strength',0)
                elif cs.get('direction') == 'BEARISH':
                    if news_dir == 'NEUTRAL' or cs.get('strength',0) > news_strength:
                        news_dir = 'BEARISH'; news_strength = cs.get('strength',0)

        # Alignment check
        aligned = (d == "BUY" and news_dir == "BULLISH") or (d == "SELL" and news_dir == "BEARISH")
        conflict = (d == "BUY" and news_dir == "BEARISH") or (d == "SELL" and news_dir == "BULLISH")

        entry_data = {
            "symbol": sym, "direction": d, "strength": s.get("strength",0),
            "grade": s.get("grade","C"), "entry": s.get("entry"),
            "stop_loss": s.get("stop_loss"), "tp1": s.get("tp1"),
            "tp2": s.get("tp2"), "tp3": s.get("tp3"),
            "pullback_entry": s.get("pullback_entry"),
            "pullback_rr": s.get("pullback_rr"),
            "decimals": s.get("decimals", 2),
            "news_direction": news_dir, "news_strength": news_strength,
            "alignment": "ALIGNED" if aligned else ("CONFLICT" if conflict else "NEUTRAL"),
            "market_open": s.get("market_open", True),
            "proven": sym in _allow,
        }
        if aligned:
            aligned_signals.append(entry_data)
        elif conflict:
            conflicting_signals.append(entry_data)

    # Sort aligned by strength
    aligned_signals.sort(key=lambda x: x["strength"], reverse=True)
    conflicting_signals.sort(key=lambda x: x["strength"], reverse=True)

    # Overall advisory
    news_event_block = bool(events)
    overall = "🔴 NEWS EVENT — DO NOT TRADE" if news_event_block else \
              f"🟢 {len(aligned_signals)} ALIGNED signals — news + technicals agree" if aligned_signals else \
              "🟡 No aligned signals — news and technicals not in agreement"

    return {
        "currency_sentiment": currency_sentiment,
        "upcoming_events": events,
        "aligned_signals": aligned_signals[:6],
        "conflicting_signals": conflicting_signals[:4],
        "overall": overall,
        "news_event_block": news_event_block,
        "server_time": datetime.now(timezone.utc).strftime("%H:%M UTC"),
    }


@app.get("/api/finnhub/test")
async def finnhub_test():
    """Verify Finnhub API key works for stock real-time quotes."""
    import os, httpx
    key = os.getenv("FINNHUB_API_KEY", "")
    if not key:
        return {"ok": False, "error": "FINNHUB_API_KEY not set"}
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"https://finnhub.io/api/v1/quote?symbol=AAPL&token={key}")
        body = r.json()
        if r.status_code == 200 and body.get("c", 0) > 0:
            return {"ok": True, "aapl_price": body["c"],
                    "message": "Finnhub WORKING — stock prices get real-time overlay"}
        return {"ok": False, "status": r.status_code, "response": str(body)[:150]}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:100]}


@app.get("/api/strong-signals")
async def api_strong():
    return {"signals": ledger.strong_signals(settings.auto_trade_min_strength)}


@app.get("/api/signals/csv")
async def api_signals_csv(symbol: str = ""):
    """Export current signals as a CSV file for manual trading on FTMO/MT4/MT5."""
    import csv, io
    from fastapi.responses import Response
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Symbol", "Kind", "Direction", "Entry", "StopLoss", "TP1", "TP2", "TP3",
        "Strength", "RSI", "RSI_State", "Trend", "Divergence",
        "AutoTradeBlocked", "MarketOpen", "RiskReward", "Notes",
    ])
    signals = ledger.latest_signals
    if symbol:
        signals = [s for s in signals if s.get("symbol") == symbol]
    for s in signals:
        notes = []
        if s.get("auto_trade_blocked"):
            notes.append("Hybrid: manual-only (RSI extreme)")
        if s.get("trend_conflict"):
            notes.append("Against trend")
        if s.get("divergence"):
            notes.append(s["divergence"] + " divergence")

        def _pf(v):   # format price to the pair's broker-standard decimals
            if v is None or v == "":
                return ""
            d = s.get("decimals", 6)
            try:
                return f"{float(v):.{d}f}"
            except Exception:
                return v

        writer.writerow([
            s.get("symbol", ""), s.get("kind", ""), s.get("direction", ""),
            _pf(s.get("entry")), _pf(s.get("stop_loss")),
            _pf(s.get("tp1")), _pf(s.get("tp2")), _pf(s.get("tp3")),
            s.get("strength", ""), s.get("rsi", ""), s.get("rsi_state", ""),
            s.get("trend_regime", ""), s.get("divergence", ""),
            "YES" if s.get("auto_trade_blocked") else "NO",
            "YES" if s.get("market_open", True) else "NO",
            s.get("risk_reward", ""), "; ".join(notes),
        ])
    fname = "quarshfx_signals_" + _now_csv() + ".csv"
    return Response(
        content="\ufeff" + output.getvalue(),   # BOM so Excel reads UTF-8
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


def _now_csv() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


@app.get("/api/alarms")
async def api_alarms():
    return {"alarms": ledger.alarms[-10:]}


@app.get("/api/stats")
async def api_stats(request: Request):
    """User-scoped stats. Logged-in users see only THEIR trades; demo sees all."""
    user = current_user(request) or {"id": "demo", "is_demo": 1}
    uid = user["id"]
    from core.auth_routes import _is_owner
    # The OWNER (and demo visitors) see the bot's FULL aggregate performance —
    # auto-trades are recorded under user_id="demo", so without this the owner's
    # own P&L / win-rate / history would look empty while the balance reflects them.
    # Regular logged-in clients see only their own trades.
    if user.get("is_demo") or _is_owner(user):
        # demo or owner: full aggregate view
        stats = ledger.stats()
        open_trades = ledger.open_trades
        history = ledger.history[-50:]
    else:
        from core.persistence import db
        if db.ready:
            c = db.stats_counts_for_user(uid)
            closed = c["wins"] + c["losses"]
            wr = (c["wins"] / closed * 100) if closed else 0.0
            stats = {
                "total_trades": closed, "open_trades": c["open_trades"],
                "wins": c["wins"], "losses": c["losses"], "win_rate": round(wr, 1),
                "gross_profit": c["gross_profit"], "gross_loss": c["gross_loss"],
                "net_pnl": round(c["gross_profit"] + c["gross_loss"], 2),
                "best": c["best"], "worst": c["worst"],
            }
            open_trades = db.load_open_trades_for_user(uid)
            history = db.load_history_for_user(uid, 50)
        else:
            stats = ledger.stats()
            open_trades = []
            history = []
    return {
        "stats": stats,
        "account": ledger.account,
        "open_trades": open_trades,
        "history": history,
        "user": {"id": uid, "username": user.get("username", "demo"),
                 "is_demo": user.get("is_demo", 1)},
        "settings": {
            "mode": ledger.settings["mode"],
            "auto_trade": ledger.settings["auto_trade"],
            "notifications": ledger.settings["notifications"],
            "live_cap": settings.live_max_trades_per_day,
            "auto_min_strength": settings.auto_trade_min_strength,
            "signal_min_strength": settings.signal_min_strength,
            "live_trades_today": dict(ledger.settings["live_trades_today"]),
        },
    }


# ---- controls ----
@app.post("/api/toggle-auto")
async def toggle_auto(enabled: bool = True):
    ledger.set_auto_trade(enabled)
    return {"auto_trade": ledger.settings["auto_trade"]}


@app.post("/api/kill-switch")
async def kill_switch():
    ledger.stop_all_auto()
    return {"auto_trade": False, "message": "Automatic trading stopped by trader"}


@app.post("/api/reset-demo")
async def reset_demo(request: Request):
    """OWNER ONLY: clear all trade history and reset the demo balance. Use after
    strategy/sizing changes to evaluate performance from a clean slate."""
    from core.auth_routes import _is_owner
    from core.persistence import db
    user = current_user(request) or {"id": "demo", "is_demo": 1}
    if not (user.get("is_demo") or _is_owner(user)):
        raise HTTPException(403, "admin only")
    if db.ready:
        with db._lock:
            db._conn.execute("DELETE FROM trades")
            db._conn.commit()
    ledger.open_trades.clear()
    ledger.history.clear()
    ledger.account["demo"]["balance"] = settings.daily_loss_baseline
    ledger.account["demo"]["equity"] = settings.daily_loss_baseline
    ledger.account["demo"]["peak_balance"] = settings.daily_loss_baseline
    ledger.account["demo"]["drawdown_halted"] = False
    if db.ready:
        db.set_kv("account", ledger.account)
    log.info("Demo trade history reset by owner")
    return {"ok": True, "message": "Demo history cleared, balance reset to $%.0f" % settings.daily_loss_baseline}


@app.get("/api/drawdown/status")
async def drawdown_status(mode: str = "demo"):
    """Max-drawdown circuit-breaker status for the dashboard."""
    return ledger.drawdown_status(mode)


@app.post("/api/drawdown/reset")
async def drawdown_reset(mode: str = "demo", request: Request = None):
    """OWNER ONLY: clear the circuit-breaker halt and reset the peak to current balance."""
    from core.auth_routes import _is_owner
    user = current_user(request) or {"id": "demo", "is_demo": 1} if request else {"is_demo": 1}
    if request and not (user.get("is_demo") or _is_owner(user)):
        raise HTTPException(403, "admin only")
    ledger.reset_drawdown(mode)
    return {"ok": True, **ledger.drawdown_status(mode)}


@app.get("/api/trades/csv")
async def trades_csv():
    """Export the full trade journal as CSV (open + closed) for review."""
    import csv as _csv
    import io as _io
    from core.persistence import db
    out = _io.StringIO()
    w = _csv.writer(out)
    w.writerow(["id", "opened", "closed", "symbol", "direction", "grade", "mode", "source",
                "entry", "stop_loss", "tp1", "tp2", "stake", "units", "strength",
                "status", "pnl", "real_money"])
    rows = []
    if db.ready:
        with db._lock:
            try:
                rows = db._conn.execute(
                    "SELECT id,opened,closed,symbol,direction,grade,mode,source,entry,"
                    "stop_loss,tp1,tp2,stake,units,strength,status,pnl,real_money "
                    "FROM trades ORDER BY opened DESC").fetchall()
            except Exception:
                rows = []
    for r in rows:
        d = dict(r)
        w.writerow([d.get("id"), d.get("opened"), d.get("closed"), d.get("symbol"),
                    d.get("direction"), d.get("grade"), d.get("mode"), d.get("source"),
                    d.get("entry"), d.get("stop_loss"), d.get("tp1"), d.get("tp2"),
                    d.get("stake"), d.get("units"), d.get("strength"), d.get("status"),
                    d.get("pnl"), d.get("real_money")])
    return PlainTextResponse(
        out.getvalue(),
        headers={"Content-Disposition": "attachment; filename=quarshfx_trades.csv"})


@app.get("/api/trades/report")
async def trades_report():
    """Print-friendly trade journal (open positions + closed history + summary).
    Open this page and use your browser's Print -> Save as PDF."""
    from core.persistence import db
    import html as _h
    from datetime import datetime as _dt
    rows = []
    if db.ready:
        with db._lock:
            try:
                rows = db._conn.execute(
                    "SELECT id,opened,closed,symbol,direction,grade,mode,source,entry,"
                    "stop_loss,tp1,tp2,stake,units,strength,status,pnl,real_money "
                    "FROM trades ORDER BY opened DESC").fetchall()
            except Exception:
                rows = []
    closed = [dict(r) for r in rows if r["status"] == "closed"]
    open_t = [dict(r) for r in rows if r["status"] == "open"]
    wins = [r for r in closed if (r.get("pnl") or 0) > 0]
    losses = [r for r in closed if (r.get("pnl") or 0) <= 0]
    net = round(sum((r.get("pnl") or 0) for r in closed), 2)
    gp = round(sum((r.get("pnl") or 0) for r in wins), 2)
    gl = round(abs(sum((r.get("pnl") or 0) for r in losses)), 2)
    wr = round(len(wins) / len(closed) * 100, 1) if closed else 0
    pf = round(gp / gl, 2) if gl else 0
    gen = _dt.utcnow().strftime("%Y-%m-%d %H:%M UTC")

    def row(r):
        return ("<tr><td>" + _h.escape(str(r.get("symbol", ""))) + "</td><td>" + _h.escape(str(r.get("direction", ""))) +
                "</td><td>" + str(r.get("grade", "")) + "</td><td>" + _h.escape(str(r.get("entry", ""))) +
                "</td><td>" + _h.escape(str(r.get("stop_loss", ""))) + "</td><td>" + _h.escape(str(r.get("tp1", ""))) +
                "</td><td>" + str(r.get("mode", "")) + "</td><td>" +
                ("OPEN" if r.get("status") == "open" else str(round(r.get("pnl") or 0, 2))) +
                "</td><td>" + str(r.get("opened", ""))[:19] + "</td></tr>")
    open_rows = "".join(row(r) for r in open_t) or "<tr><td colspan=9>None</td></tr>"
    closed_rows = "".join(row(r) for r in closed[:80]) or "<tr><td colspan=9>No closed trades yet</td></tr>"
    pcls = "pos" if net >= 0 else "neg"
    body = ("<!DOCTYPE html><html><head><meta charset=utf-8><title>QUARSHFX Trade Report</title>"
            "<style>@page{size:landscape}body{font-family:'Segoe UI',Arial;background:#fff;color:#111;margin:24px}"
            "h1{color:#B8860B}.sum{display:flex;gap:18px;margin:14px 0;flex-wrap:wrap}"
            ".s{border:1px solid #ccc;border-radius:8px;padding:10px 16px}.s b{display:block;font-size:20px}"
            "table{border-collapse:collapse;width:100%;font-size:12px;margin-top:8px}"
            "th,td{border:1px solid #ddd;padding:5px 7px}th{background:#f4f1e8}.pos{color:#1a7f4b}.neg{color:#c0392b}"
            "button{background:#E0A92E;color:#1a1205;border:none;padding:10px 18px;border-radius:8px;font-weight:700;cursor:pointer;margin:10px 0}"
            "@media print{button{display:none}}</style></head><body>"
            "<h1>QUARSHFX Intelligence — Trade Report</h1>"
            "<div style='color:#555;font-size:13px'>Owner: Samuel Kwame Quarshie · Generated " + gen + "</div>"
            "<div class='sum'>"
            "<div class='s'>Closed Trades<b>" + str(len(closed)) + "</b></div>"
            "<div class='s'>Wins / Losses<b>" + str(len(wins)) + " / " + str(len(losses)) + "</b></div>"
            "<div class='s'>Win Rate<b>" + str(wr) + "%</b></div>"
            "<div class='s'>Net P&amp;L<b class='" + pcls + "'>$" + str(net) + "</b></div>"
            "<div class='s'>Profit Factor<b>" + str(pf) + "</b></div>"
            "<div class='s'>Open Positions<b>" + str(len(open_t)) + "</b></div></div>"
            "<button onclick='window.print()'>Print / Save as PDF</button>"
            "<h3>Open Positions (" + str(len(open_t)) + ")</h3>"
            "<table><thead><tr><th>Symbol</th><th>Dir</th><th>Grade</th><th>Entry</th><th>SL</th><th>TP1</th><th>Mode</th><th>P&amp;L</th><th>Opened</th></tr></thead><tbody>" + open_rows + "</tbody></table>"
            "<h3>Closed Trade History (" + str(len(closed)) + ")</h3>"
            "<table><thead><tr><th>Symbol</th><th>Dir</th><th>Grade</th><th>Entry</th><th>SL</th><th>TP1</th><th>Mode</th><th>P&amp;L</th><th>Opened</th></tr></thead><tbody>" + closed_rows + "</tbody></table>"
            "<p style='color:#888;font-size:11px;margin-top:18px'>Decision support, not financial advice. Trading carries risk of loss.</p>"
            "</body></html>")
    return HTMLResponse(body)


def _build_pnl(mode: str = "all", date_from: str = "", date_to: str = ""):
    """Build a Profit & Loss ledger from closed trades: opening balance, every
    transaction (credit/debit) with running balance, totals, win rate, PF.
    Banking-style statement data — used by both the dashboard card and the PDF."""
    from core.persistence import db
    BASELINE = 10000.0
    rows = []
    if db.ready:
        with db._lock:
            try:
                rows = db._conn.execute(
                    "SELECT closed,symbol,direction,grade,mode,pnl FROM trades "
                    "WHERE status='closed' ORDER BY closed").fetchall()
            except Exception:
                rows = []
    rows = [dict(r) for r in rows]
    rows = [r for r in rows if r.get("closed")]
    if mode and mode != "all":
        rows = [r for r in rows if r.get("mode") == mode]
    prior = [r for r in rows if date_from and r["closed"] < date_from]
    opening = BASELINE + round(sum((r.get("pnl") or 0) for r in prior), 2)
    in_period = [r for r in rows
                 if (not date_from or r["closed"] >= date_from)
                 and (not date_to or r["closed"] <= date_to + "T23:59:59")]
    credits = round(sum((r.get("pnl") or 0) for r in in_period if (r.get("pnl") or 0) > 0), 2)
    debits = round(sum(abs(r.get("pnl") or 0) for r in in_period if (r.get("pnl") or 0) < 0), 2)
    net = round(credits - debits, 2)
    txns, bal = [], opening
    for r in in_period:
        amt = round(r.get("pnl") or 0, 2)
        bal = round(bal + amt, 2)
        txns.append({"date": str(r.get("closed", ""))[:19], "symbol": r.get("symbol", ""),
                     "direction": r.get("direction", ""), "grade": r.get("grade", ""),
                     "mode": r.get("mode", ""), "amount": amt,
                     "type": "credit" if amt > 0 else ("debit" if amt < 0 else "break-even"),
                     "balance": bal})
    wins = [t for t in txns if t["amount"] > 0]
    losses = [t for t in txns if t["amount"] < 0]
    # daily equity curve — end-of-day closing balance, starting from opening
    from collections import OrderedDict as _OD
    _day = _OD()
    _day["open"] = round(opening, 2)
    for t in txns:
        _day[t["date"][:10]] = t["balance"]
    daily_curve = [{"label": k, "balance": v} for k, v in _day.items()]
    return {
        "mode": mode or "all", "date_from": date_from or "start", "date_to": date_to or "now",
        "opening_balance": round(opening, 2), "closing_balance": round(opening + net, 2),
        "total_credits": credits, "total_debits": debits, "net_pnl": net,
        "trade_count": len(in_period), "wins": len(wins), "losses": len(losses),
        "win_rate": round(len(wins) / len(in_period) * 100, 1) if in_period else 0,
        "profit_factor": round(credits / debits, 2) if debits else 0,
        "transactions": txns,
        "daily_curve": daily_curve,
    }


@app.get("/api/pnl")
async def pnl_statement(mode: str = "all", date_from: str = "", date_to: str = ""):
    """Live Profit & Loss ledger (JSON) for the dashboard card. Filter by mode
    (demo/live/all) and date range. Opening balance → credits/debits → running
    balance → closing balance + net P&L, like a bank statement."""
    return _build_pnl(mode, date_from, date_to)


@app.get("/api/pnl/pdf")
async def pnl_pdf(mode: str = "all", date_from: str = "", date_to: str = ""):
    """Professional banking-style P&L statement (print to PDF)."""
    import html as _h
    from datetime import datetime as _dt
    d = _build_pnl(mode, date_from, date_to)
    gen = _dt.utcnow().strftime("%d %b %Y, %H:%M UTC")
    period = (date_from or "Account opening") + "  to  " + (date_to or "present")

    def trow(t):
        debit = f"{abs(t['amount']):.2f}" if t["amount"] < 0 else ""
        credit = f"{t['amount']:.2f}" if t["amount"] > 0 else ""
        sym = _h.escape(f"{t['symbol']} {t['direction']} ({t['grade']})")
        return ("<tr><td class='d'>" + t["date"][:10] + "</td><td>" + sym + "</td><td>" + t["mode"] +
                "</td><td class='r red'>" + debit + "</td><td class='r green'>" + credit +
                "</td><td class='r b'>" + f"{t['balance']:.2f}" + "</td></tr>")
    rows = "".join(trow(t) for t in d["transactions"]) or \
        "<tr><td colspan=6 class='empty'>No closed transactions in this period</td></tr>"
    ncls = "green" if d["net_pnl"] >= 0 else "red"
    body = (
        "<!DOCTYPE html><html><head><meta charset=utf-8><title>QUARSHFX P&L Statement</title>"
        "<style>@page{size:A4;margin:14mm}body{font-family:'Georgia','Times New Roman',serif;color:#16213a;margin:0}"
        ".sheet{max-width:210mm;margin:0 auto;padding:8px}"
        ".hd{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:3px double #B8860B;padding-bottom:10px}"
        ".brand{font-size:26px;font-weight:bold;color:#B8860B;letter-spacing:1px}.brand small{color:#5a4a1a;font-size:11px;font-weight:normal}"
        ".ttl{font-size:18px;color:#16213a;letter-spacing:2px;text-transform:uppercase}"
        ".meta{font-size:11px;color:#555;margin:10px 0;line-height:1.7}"
        ".box{border:1px solid #B8860B;border-radius:6px;padding:0;margin:14px 0}"
        ".box .bh{background:#B8860B;color:#fff;font-weight:bold;padding:6px 12px;font-size:12px;letter-spacing:1px}"
        ".box .bd{padding:10px 12px}"
        ".grid{display:grid;grid-template-columns:repeat(4,1fr);gap:1px;background:#e0d3a8}"
        ".cell{background:#fff;padding:10px 12px}.cell .l{font-size:10px;color:#888;text-transform:uppercase}.cell .v{font-size:17px;font-weight:bold;margin-top:3px}"
        "table{width:100%;border-collapse:collapse;font-size:11px}th{background:#f4f1e8;text-align:left;padding:6px 8px;border-bottom:2px solid #B8860B;font-size:10px;text-transform:uppercase}"
        "td{padding:5px 8px;border-bottom:1px solid #eee}.d{white-space:nowrap;color:#444}.r{text-align:right}.b{font-weight:bold}.green{color:#1a7f4b}.red{color:#c0392b}.empty{text-align:center;color:#999;padding:16px}"
        ".tot{background:#faf6ea;font-weight:bold}.ft{margin-top:18px;border-top:1px solid #ccc;padding-top:8px;font-size:9px;color:#888;text-align:justify}"
        "@media print{button{display:none}}</style></head><body><div class='sheet'>"
        "<div class='hd'><div class='brand'>QUARSHFX Intelligence<small><br>AI Trading Signal Terminal</small></div>"
        "<div class='ttl'>Statement of Profit &amp; Loss</div></div>"
        "<div class='meta'><b>Account Holder:</b> Samuel Kwame Quarshie &nbsp;|&nbsp; <b>Account:</b> " + d["mode"].upper() +
        " &nbsp;|&nbsp; <b>Period:</b> " + _h.escape(period) + "<br><b>Generated:</b> " + gen +
        " &nbsp;|&nbsp; <b>Base Currency:</b> USD</div>"
        "<button onclick='window.print()' style='background:#B8860B;color:#fff;border:none;padding:10px 20px;border-radius:6px;font-weight:bold;cursor:pointer'>Print / Save as PDF</button>"
        "<div class='box'><div class='bh'>Account Summary</div><div class='bd'>"
        "<div class='grid'>"
        "<div class='cell'><div class='l'>Opening Balance</div><div class='v'>$" + f"{d['opening_balance']:.2f}" + "</div></div>"
        "<div class='cell'><div class='l'>Total Credits (Wins)</div><div class='v green'>$" + f"{d['total_credits']:.2f}" + "</div></div>"
        "<div class='cell'><div class='l'>Total Debits (Losses)</div><div class='v red'>$" + f"{d['total_debits']:.2f}" + "</div></div>"
        "<div class='cell'><div class='l'>Closing Balance</div><div class='v'>$" + f"{d['closing_balance']:.2f}" + "</div></div>"
        "</div></div></div>"
        "<div class='box'><div class='bh'>Transaction Ledger &nbsp;(" + str(d["trade_count"]) + " transactions)</div><div class='bd' style='padding:0'>"
        "<table><thead><tr><th>Date</th><th>Description</th><th>Mode</th><th class='r'>Debit</th><th class='r'>Credit</th><th class='r'>Balance</th></tr></thead><tbody>"
        + rows +
        "</tbody><tfoot><tr class='tot'><td colspan='3'>PERIOD NET PROFIT / (LOSS)</td><td class='r red'>$" + f"{d['total_debits']:.2f}" + "</td><td class='r green'>$" + f"{d['total_credits']:.2f}" + "</td><td class='r " + ncls + "'>$" + f"{d['net_pnl']:.2f}" + "</td></tr></tfoot></table>"
        "</div></div>"
        "<div class='grid' style='grid-template-columns:repeat(4,1fr);margin-top:10px'>"
        "<div class='cell'><div class='l'>Net P&amp;L</div><div class='v " + ncls + "'>$" + f"{d['net_pnl']:.2f}" + "</div></div>"
        "<div class='cell'><div class='l'>Win Rate</div><div class='v'>" + str(d["win_rate"]) + "%</div></div>"
        "<div class='cell'><div class='l'>Profit Factor</div><div class='v'>" + str(d["profit_factor"]) + "</div></div>"
        "<div class='cell'><div class='l'>Trades (W/L)</div><div class='v'>" + str(d["wins"]) + "/" + str(d["losses"]) + "</div></div>"
        "</div>"
        "<div class='ft'>This Profit &amp; Loss statement is generated by QUARSHFX Intelligence from the recorded trade ledger and is provided for the account holder's records. "
        "It is decision-support information, not financial advice or a regulated bank statement. Trading in forex, metals and cryptocurrencies carries substantial risk of loss. "
        "Past performance does not guarantee future results. © QUARSHFX Intelligence · Samuel Kwame Quarshie.</div>"
        "</div></body></html>")
    return HTMLResponse(body)


@app.get("/api/twelvedata/test")
async def twelvedata_test():
    """Diagnose TwelveData — shows if the key works for spot metals."""
    from core.data_engine import TWELVEDATA_API_KEY
    key = TWELVEDATA_API_KEY
    if not key:
        return {"ok": False, "error": "TWELVEDATA_API_KEY not set",
                "fix": "Add TWELVEDATA_API_KEY on Render Environment"}
    import httpx
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"https://api.twelvedata.com/price?symbol=XAU/USD&apikey={key}")
        body = r.json()
        if r.status_code == 200 and "price" in body:
            return {"ok": True, "xau_spot_price": body["price"],
                    "message": "TwelveData WORKING — metals use spot prices"}
        return {"ok": False, "status": r.status_code, "response": str(body)[:200],
                "fix": "Key invalid/expired — verify at twelvedata.com"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:100]}


@app.post("/api/mode")
async def set_mode(mode: str):
    if mode not in ("demo", "live"):
        raise HTTPException(400, "mode must be demo or live")
    ledger.set_mode(mode)
    return {"mode": ledger.settings["mode"]}


@app.post("/api/notifications")
async def set_notifications(telegram: bool = True, whatsapp: bool = True, email: bool = True):
    ledger.set_notifications({"telegram": telegram, "whatsapp": whatsapp, "email": email})
    return ledger.settings["notifications"]


@app.post("/api/trade/manual")
async def manual_trade(symbol: str, request: Request):
    """Copy-to-trade: open a position from a shown signal (user-scoped)."""
    sig = next((s for s in ledger.latest_signals if s["symbol"] == symbol), None)
    if not sig:
        raise HTTPException(404, "no current signal for " + symbol)
    user = current_user(request) or {"id": "demo"}
    trade = ledger.open_trade(sig, ledger.settings["mode"], source="manual",
                              user_id=user["id"])
    return {"trade": trade}


@app.post("/api/trade/{trade_id}/close")
async def close_trade(trade_id: str, pnl: float = 0.0):
    closed = ledger.close_trade(trade_id, pnl)
    if not closed:
        raise HTTPException(404, "trade not found")
    from core.ml_model import ml_model
    sig = next((s for s in ledger.latest_signals if s["symbol"] == closed["symbol"]), None)
    if sig:
        feats = {
            "rsi_norm": (sig.get("rsi", 50) - 50) / 50.0,
            "macd_norm": 0.0, "ema_diff_norm": 0.0, "vol_norm": 0.0,
            "momentum_norm": sig.get("change_pct", 0) / 100.0, "mean_revert_norm": 0.0,
        }
        ml_model.record_outcome(feats, pnl > 0)
    return {"trade": closed}


# --------------------------------------------------------------------------- #
#  ML signal model (Phase 4)
# --------------------------------------------------------------------------- #
@app.get("/api/ml/status")
async def ml_status():
    from core.ml_model import ml_model
    return ml_model.status()


@app.post("/api/ml/train")
async def ml_train():
    from core.ml_model import ml_model, train_async
    if ml_model.training:
        return {"ok": False, "error": "training already in progress"}
    return await train_async()


@app.get("/api/ml/explain")
async def ml_explain():
    from core.ml_model import ml_model
    s = ml_model.status()
    algo = s.get("algorithm", "logistic regression")
    return {
        "what_it_is": f"A {algo} classifier trained on real historical candles. "
                      "Captures non-linear patterns between indicators and price movement.",
        "honest_limits": "Machine learning finds statistical patterns, NOT certainties. "
                         "NOT a profit oracle. Past accuracy does not guarantee future results.",
        "how_it_grows": f"Retrains after every {s['retrain_threshold']} trade outcomes.",
        **s,
    }


@app.post("/api/scan")
async def force_scan():
    return await engine.scan_once()


@app.get("/api/scalps")
async def api_scalps():
    """Get current scalping opportunities from the live engine cache."""
    from core.engine import _latest_scalps
    return {
        "scalps": _latest_scalps,
        "count": len(_latest_scalps),
        "scalping_enabled": settings.scalping_enabled,
        "scalp_duration": settings.scalping_duration,
        "scalp_stake": settings.scalping_stake,
        "deriv_connected": deriv_broker.connected if deriv_broker.connected else False,
    }


# --------------------------------------------------------------------------- #
#  Spot Trading Advisor (professional currency analysis)
# --------------------------------------------------------------------------- #
@app.get("/api/spot-advisor")
async def spot_advisor():
    """Professional spot trading analysis for all instruments."""
    from core.spot_advisor import analyze_all_for_spot
    from core.data_engine import _all_cache
    quotes = _all_cache or []
    analyses = analyze_all_for_spot(quotes)
    buys = [a for a in analyses if "BUY" in a.get("recommendation", "")]
    sells = [a for a in analyses if "SELL" in a.get("recommendation", "")]
    holds = [a for a in analyses if a.get("recommendation") == "HOLD"]
    return {
        "analyses": analyses,
        "count": len(analyses),
        "summary": {
            "strong_buys": sum(1 for a in analyses if a.get("recommendation") == "STRONG BUY"),
            "buys": len(buys),
            "holds": len(holds),
            "sells": len(sells),
            "strong_sells": sum(1 for a in analyses if a.get("recommendation") == "STRONG SELL"),
        },
    }


@app.get("/api/spot-advisor/{symbol}")
async def spot_advisor_symbol(symbol: str):
    """Get detailed spot analysis for one specific instrument."""
    from core.spot_advisor import analyze_for_spot
    from core.data_engine import _all_cache
    quotes = _all_cache or []
    q = next((x for x in quotes if x.get("symbol") == symbol), None)
    if not q:
        return {"error": "symbol " + symbol + " not found"}
    closes = [c for c in q.get("candles", []) if c]
    pip = q.get("pip", 0.0001)
    return analyze_for_spot(closes, symbol, q.get("kind", ""), pip, q.get("change_pct", 0.0))


# --------------------------------------------------------------------------- #
#  Performance Analytics (strategy comparison + pair breakdown)
# --------------------------------------------------------------------------- #
@app.get("/api/analytics/strategy")
async def analytics_strategy(request: Request):
    """Compare performance across strategies (auto vs manual vs scalp)."""
    from core.performance_analytics import strategy_breakdown, pair_performance, monthly_trend
    from core.persistence import db as _db
    user = current_user(request) or {"id": "demo", "is_demo": 1}
    uid = user["id"]
    if _db.ready and not user.get("is_demo"):
        trades = _db.load_history_for_user(uid, 500)
    else:
        trades = ledger.history[:500]
    trades = [dict(t) for t in trades]
    return {
        "strategy": strategy_breakdown(trades),
        "pairs": pair_performance(trades),
        "monthly": monthly_trend(trades),
        "total_trades": len(trades),
    }


@app.get("/api/analytics/leaderboard")
async def analytics_leaderboard():
    """Public leaderboard of top traders (social/copy trading)."""
    from core.performance_analytics import build_leaderboard
    from core import auth
    from core.persistence import db as _db
    all_users = auth.list_users() if _db.ready else []
    all_trades = [dict(t) for t in _db.load_history(500)] if _db.ready else []
    leaderboard = build_leaderboard(all_users, all_trades)
    return {"leaderboard": leaderboard, "count": len(leaderboard)}


@app.get("/api/analytics/social-feed")
async def analytics_social_feed():
    """Public feed of recent shared trade results."""
    from core.performance_analytics import build_shared_trade_card
    from core import auth
    from core.persistence import db as _db
    if not _db.ready:
        return {"feed": [], "count": 0}
    all_trades = [dict(t) for t in _db.load_history(50)]
    all_users = {u["id"]: u for u in auth.list_users()}
    feed = []
    for t in all_trades:
        uid = t.get("user_id", "demo")
        if uid == "demo":
            continue
        username = all_users.get(uid, {}).get("username", "Trader")
        feed.append(build_shared_trade_card(t, username))
    return {"feed": feed[:20], "count": len(feed)}


# --------------------------------------------------------------------------- #
#  Persistence (Phase 3) — now user-scoped
# --------------------------------------------------------------------------- #
@app.get("/api/history")
async def api_history(request: Request, limit: int = 100):
    """Closed-trade history + equity curve (user-scoped)."""
    from core.persistence import db
    user = current_user(request) or {"id": "demo", "is_demo": 1}
    if db.ready and not user.get("is_demo"):
        history = db.load_history_for_user(user["id"], limit)
    elif db.ready:
        history = db.load_history(limit)
    else:
        history = ledger.history[:limit]
    history = list(reversed(history))
    equity = 10000.0
    curve = []
    for t in history:
        equity += t.get("pnl", 0.0)
        curve.append({"ts": t.get("closed") or t.get("opened"),
                      "equity": round(equity, 2), "pnl": t.get("pnl", 0.0),
                      "symbol": t.get("symbol")})
    return {"history": list(reversed(history)), "equity_curve": curve,
            "baseline": 10000.0, "persisted": db.ready}


@app.get("/api/db/status")
async def db_status():
    from core.persistence import db
    info = {"ready": db.ready, "persisted": db.ready}
    if db.ready:
        try:
            info["path"] = str(db._path)
            info["size_kb"] = round(db._path.stat().st_size / 1024, 1)
            info["counts"] = db.stats_counts()
        except Exception as exc:
            info["error"] = str(exc)
    return info


@app.delete("/api/history/reset")
async def reset_history(confirm: bool = False):
    if not confirm:
        raise HTTPException(400, "set confirm=true to reset history")
    from core.persistence import db
    with db._lock:
        db._conn.execute("DELETE FROM trades")
        db._conn.execute("DELETE FROM events")
        db._conn.execute("DELETE FROM signals_log")
    ledger.history.clear()
    ledger.open_trades.clear()
    return {"reset": True}


# --------------------------------------------------------------------------- #
#  Broker bridge (OANDA v20)
# --------------------------------------------------------------------------- #
@app.get("/api/broker/status")
async def broker_status():
    return broker.status()


@app.get("/api/fundamentals")
async def api_fundamentals():
    """Live fundamental & sentiment data — Fear & Greed, Binance OI/long-short, rates.
    Lets the owner verify these sources are populating on Render."""
    import time as _time
    from core import fundamentals as _f
    ts = _f._cache.get("ts", 0.0)
    return {
        "fear_greed": _f._cache.get("fng"),
        "open_interest": _f._cache.get("oi", {}),
        "long_short": _f._cache.get("ls", {}),
        "cb_rates": settings.cb_rates,
        "last_refresh": ts,
        "age_sec": int(_time.time() - ts) if ts else None,
    }


@app.get("/api/trading-advisor")
async def trading_advisor():
    """Live trading-session advisor — tells manual traders WHEN and WHAT to trade,
    with per-pair best-time schedule, live ratings, and next-window countdown."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    hour = now.hour
    # ---- Per-pair best-time schedule (Accra/GMT) ----
    PAIR_SCHEDULE = {
        "EUR/USD":  {"best": "1:00-5:00 PM", "good": "8:00 AM-1:00 PM", "best_hours": (13,17), "good_hours": (8,13)},
        "GBP/USD":  {"best": "1:00-5:00 PM", "good": "8:00 AM-1:00 PM", "best_hours": (13,17), "good_hours": (8,13)},
        "USD/JPY":  {"best": "1:00-5:00 PM", "good": "Midnight-9:00 AM", "best_hours": (13,17), "good_hours": (0,9)},
        "USD/CHF":  {"best": "1:00-5:00 PM", "good": "8:00 AM-1:00 PM", "best_hours": (13,17), "good_hours": (8,13)},
        "AUD/USD":  {"best": "Midnight-9:00 AM", "good": "1:00-5:00 PM", "best_hours": (0,9), "good_hours": (13,17)},
        "USD/CAD":  {"best": "1:00-5:00 PM", "good": "5:00-10:00 PM", "best_hours": (13,17), "good_hours": (17,22)},
        "XAU/USD":  {"best": "8:00 AM-5:00 PM", "good": "All day", "best_hours": (8,17), "good_hours": (0,24)},
        "XAG/USD":  {"best": "8:00 AM-5:00 PM", "good": "All day", "best_hours": (8,17), "good_hours": (0,24)},
    }
    # ---- Rate each pair for the CURRENT hour ----
    pair_ratings = []
    top_picks = []
    for pair, sched in PAIR_SCHEDULE.items():
        bh = sched["best_hours"]; gh = sched["good_hours"]
        if bh[0] <= hour < bh[1]:
            rating = "🟢 BEST"; top_picks.append(pair)
        elif gh[0] <= hour < gh[1]:
            rating = "🟡 GOOD"
        else:
            rating = "🔴 WAIT"
        pair_ratings.append({"pair": pair, "rating": rating, "best_time": sched["best"], "good_time": sched["good"]})
    # ---- REAL session status (weekend-aware via market_status) ----
    ms = market_status()
    forex_open = ms.get("forex_open", False)
    weekday = now.weekday()  # 0=Mon ... 5=Sat, 6=Sun
    _flag = {"Sydney": "🇦🇺", "Tokyo": "🇯🇵", "London": "🇬🇧", "New York": "🇺🇸"}
    sessions = [(_flag.get(s["name"], "") + " " + s["name"]) for s in ms.get("sessions", []) if s.get("is_open")]
    overlap = ""
    if 13 <= hour < 17 and forex_open:
        overlap = "London + New York ⭐"
    elif 8 <= hour < 9 and forex_open:
        overlap = "Tokyo + London"
    # ---- Volatility ----
    if not forex_open:
        vol = "OFF (markets closed)"
    elif 13 <= hour < 17: vol = "HIGH"
    elif 8 <= hour < 13: vol = "MEDIUM-HIGH"
    elif 17 <= hour < 22: vol = "MEDIUM"
    else: vol = "LOW"
    # ---- Next window countdown ----
    if not forex_open:
        if weekday == 5:
            next_window = "🔴 Forex/Metals CLOSED (weekend). Reopen Sunday 22:00 UTC."
        elif weekday == 6 and hour < 22:
            next_window = f"🔴 Forex/Metals CLOSED. Sydney opens 22:00 UTC ({22 - hour}h {60 - now.minute}m)."
        else:
            next_window = "🔴 Markets closed. Crypto is LIVE 24/7."
    elif 13 <= hour < 17:
        next_window = "Best window is NOW (London+NY until 5 PM)"
    elif hour < 13:
        next_window = f"London+NY opens at 1:00 PM ({12 - hour}h {60 - now.minute}m)"
    else:
        next_window = f"London+NY opens tomorrow at 1:00 PM ({24 - hour + 13}h)"
    # ---- Advice ----
    if not forex_open:
        advice, status = "🔴 Forex & Metals CLOSED — only CRYPTO is live (24/7). Trade crypto setups or wait for markets to reopen.", "wait"
    elif 13 <= hour < 17:
        advice, status = "🟢 TRADE NOW — London + New York overlap. Peak volume & volatility.", "trade"
    elif 8 <= hour < 13:
        advice, status = "🟡 GOOD — London session open. Trends forming.", "good"
    elif 17 <= hour < 22:
        advice, status = "🟡 OKAY — New York afternoon. Still active but slowing.", "okay"
    else:
        advice, status = "🔴 WAIT — Low-volatility session. Wait for London (8 AM).", "wait"
    # ---- News ----
    news = []
    try:
        from core.economic_calendar import upcoming_high_impact
        events = await upcoming_high_impact(2)
        news = events[:5]
        if news: advice += " ⚠️ High-impact news imminent."
    except Exception: pass
    # ---- Currency strength ----
    cstrength = {}
    try:
        from core.currency_strength import calculate_currency_strength
        cstrength = calculate_currency_strength(ledger.latest_signals)
    except Exception: pass
    # ---- Fear & Greed ----
    fng = None
    try:
        from core.fundamentals import _cache as _fc
        fng = _fc.get("fng")
    except Exception: pass

    # ================================================================== #
    #  PRO ANALYSIS — live confluence, timeframe, proven-pair focus      #
    # ================================================================== #
    LAYER_NAMES = ["technical", "structure", "smc", "fundamentals", "ml", "advanced"]
    _allow = {a.strip() for a in (get_settings().auto_trade_assets or "").split(",") if a.strip()}

    def _confluence(sig):
        d = sig.get("direction")
        layers = sig.get("layers", {}) or {}
        matched = [n for n in LAYER_NAMES
                   if layers.get(n, {}).get("dir") == d and (layers.get(n, {}).get("conf") or 0) > 5]
        against = [n for n in LAYER_NAMES
                   if layers.get(n, {}).get("dir") in ("BUY", "SELL")
                   and layers.get(n, {}).get("dir") != d and (layers.get(n, {}).get("conf") or 0) > 5]
        return matched, against

    def _timeframe(sig):
        regime = sig.get("regime", "UNKNOWN")
        atrp = sig.get("atr_pct", 1) or 1
        if regime == "TRENDING" and atrp > 1.5:
            tf, why = "4H swing", "Strong trend + high volatility — ride the swing"
        elif regime == "RANGING":
            tf, why = "15M scalp", "Ranging market — fade the range edges"
        elif regime in ("VOLATILE", "BREAKOUT"):
            tf, why = "1H intraday", "Explosive move — catch the momentum"
        elif regime == "TRENDING":
            tf, why = "1H intraday", "Steady trend — follow the path"
        else:
            tf, why = "1H intraday", "Standard intraday timeframe"
        if 13 <= hour < 17:
            why += " · London+NY peak liquidity"
        elif 8 <= hour < 13:
            why += " · London session"
        else:
            why += " · lower liquidity — size down"
        return tf, why

    setups = []
    for s in ledger.latest_signals:
        d = s.get("direction")
        if d not in ("BUY", "SELL"):
            continue
        if not s.get("market_open", True):
            continue   # skip CLOSED/frozen pairs — only show LIVE markets (crypto 24/7)
        matched, against = _confluence(s)
        tf, tfwhy = _timeframe(s)
        n = len(matched)
        strength = s.get("strength", 0)
        proven = s.get("symbol") in _allow
        if n >= 5 and strength >= 70 and proven:
            rating, conviction = "⭐ ELITE SETUP", "ELITE"
        elif n >= 5 and strength >= 65:
            rating, conviction = "🟢 STRONG", "HIGH"
        elif n >= 4 and strength >= 55:
            rating, conviction = "🟢 TRADE", "HIGH"
        elif n >= 3:
            rating, conviction = "🟡 WATCH", "MEDIUM"
        else:
            rating, conviction = "🔴 WAIT", "LOW"
        setups.append({
            "symbol": s.get("symbol"), "direction": d, "strength": strength,
            "grade": s.get("grade", "C"), "proven": proven,
            "confluence_pct": round(n / len(LAYER_NAMES) * 100),
            "matched": n, "total_layers": len(LAYER_NAMES),
            "layers_matched": matched, "layers_against": against,
            "full_confluence": n >= 5,
            "timeframe": tf, "timeframe_reason": tfwhy,
            "rating": rating, "conviction": conviction,
            "regime": s.get("regime", "UNKNOWN"),
            "entry": s.get("entry"), "stop_loss": s.get("stop_loss"),
            "tp1": s.get("tp1"), "tp2": s.get("tp2"),
        })
    setups.sort(key=lambda x: (x["proven"], x["matched"], x["strength"]), reverse=True)
    top_setups = setups[:6]
    proven_focus = [x for x in setups if x["proven"]]
    full_conf = [x for x in setups if x["full_confluence"]]
    elite = [x for x in setups if x["conviction"] == "ELITE"]

    return {
        "utc_time": now.strftime("%H:%M UTC"),
        "accra_time": now.strftime("%H:%M Accra"),
        "sessions_open": sessions,
        "overlap": overlap,
        "volatility": vol,
        "advice": advice,
        "status": status,
        "next_window": next_window,
        "pair_ratings": pair_ratings,
        "top_picks": top_picks,
        "news": news,
        "currency_strength": cstrength,
        "fear_greed": fng,
        "top_setups": top_setups,
        "proven_focus": proven_focus,
        "full_confluence_pairs": full_conf,
        "elite_setups": elite,
        "proven_pairs_list": sorted(_allow),
    }


@app.get("/api/broker/account")
async def broker_account():
    acct = await broker.account_summary()
    ledger.set_broker_account(acct)
    return acct


@app.get("/api/broker/trades")
async def broker_trades():
    return await broker.open_trades()


@app.post("/api/broker/reconfigure")
async def broker_reconfigure():
    broker.reconfigure()
    return broker.status()


@app.post("/api/broker/place-order")
async def broker_place_order(symbol: str, request: Request):
    sig = next((s for s in ledger.latest_signals if s["symbol"] == symbol), None)
    if not sig:
        raise HTTPException(404, "no current signal for " + symbol)
    if not broker.connected:
        raise HTTPException(400, "broker not connected — set DERIV_API_TOKEN or BINANCE_API_KEY+BINANCE_API_SECRET")
    if sig["strength"] < settings.auto_trade_min_strength:
        raise HTTPException(400, f"signal strength {sig['strength']}% below floor")
    ok, reason = ledger.can_auto_trade(ledger.settings["mode"], settings.live_max_trades_per_day)
    if not ok:
        raise HTTPException(400, reason)
    user = current_user(request) or {"id": "demo"}
    acct = await broker.account_summary()
    res = await broker.place_market_order(sig, balance=acct.get("balance") if acct.get("connected") else None)
    if res.get("ok"):
        trade = ledger.open_trade(
            sig, ledger.settings["mode"], source="manual-broker",
            broker_id=res.get("broker_trade_id"), fill_price=res.get("fill_price"),
            real_money=res.get("real_money", False), user_id=user["id"],
        )
        ledger.add_event({"type": "manual_broker_order", "symbol": symbol, "broker": res, "ts": trade["opened"]})
        await _notify_order(sig, res)
        return {"ok": True, "trade": trade, "broker": res}
    raise HTTPException(400, res.get("error", "order failed"))


@app.post("/api/broker/close/{broker_trade_id}")
async def broker_close(broker_trade_id: str):
    return await broker.close_trade(broker_trade_id)


# --------------------------------------------------------------------------- #
#  Email + notification log
# --------------------------------------------------------------------------- #
@app.post("/api/email/test")
async def email_test():
    sig_sample = {"symbol": "TEST", "direction": "BUY", "strength": 99.0,
                  "rsi": 55.0, "rsi_state": "NEUTRAL", "entry": "1.0000",
                  "stop_loss": "0.9950", "take_profit": "1.0100", "risk_reward": "1:2"}
    ok = send_email(
        message=_fmt_signal_text(sig_sample) + "\n\n(Test dispatch from QUARSHFX.)",
        html=_fmt_signal_html(sig_sample),
        subject="✅ QUARSHFX — Email Test (live SMTP)",
    )
    return {"sent": ok, "configured": settings.email_ready,
            "from": settings.email_from, "to": settings.email_to or settings.email_from}


@app.post("/api/telegram/test")
async def telegram_test():
    """Send a test Telegram message so the owner can verify the bot connection
    with one click (mirrors /api/email/test)."""
    from core.notifier import send_telegram
    ok = await send_telegram(
        "📱 <b>QUARSHFX Telegram Test</b>\n\n"
        "If you can read this, Telegram push alerts are working! "
        "A+/A signals and elite-confluence setups will arrive here.")
    return {"sent": bool(ok),
            "configured": bool(settings.telegram_bot_token and settings.telegram_chat_id),
            "chat_id": settings.telegram_chat_id or "(not set)"}


# --------------------------------------------------------------------------- #
#  Multi-recipient Broadcast (owner newsletter / announcements)
# --------------------------------------------------------------------------- #
@app.get("/api/broadcast/subscribers")
async def broadcast_subscribers(request: Request):
    """List all registered users with emails (owner-only). Used for the
    broadcast/multi-recipient email feature."""
    from core import auth
    from core.auth_routes import _is_owner
    caller = auth.verify_token(bearer_token(request))
    if not caller:
        raise HTTPException(401, "login required")
    if not _is_owner(caller):
        raise HTTPException(403, "Only the owner can view the subscriber list")
    users = auth.list_users()
    # filter to real users with emails (exclude demo)
    subscribers = [
        {"id": u["id"], "username": u["username"], "email": u.get("email") or "",
         "tier": u.get("tier", "free"), "created": u.get("created", ""),
         "status": u.get("status", "active")}
        for u in users
        if not u.get("is_demo") and u.get("email")
    ]
    return {
        "subscribers": subscribers,
        "count": len(subscribers),
        "by_tier": {
            "free": sum(1 for s in subscribers if s["tier"] == "free"),
            "pro": sum(1 for s in subscribers if s["tier"] == "pro"),
            "elite": sum(1 for s in subscribers if s["tier"] == "elite"),
        },
        "email_configured": settings.email_ready,
        "email_from": settings.email_from,
    }


@app.post("/api/broadcast/send")
async def broadcast_send(request: Request):
    """Send a custom email to multiple recipients at once (owner-only).
    Body: {subject, message, recipients: [emails], or recipients: 'all'}"""
    from core import auth
    from core.auth_routes import _is_owner
    from core.notifier import send_email_multi
    import asyncio
    caller = auth.verify_token(bearer_token(request))
    if not caller:
        raise HTTPException(401, "login required")
    if not _is_owner(caller):
        raise HTTPException(403, "Only the owner can send broadcasts")
    body = await request.json()
    subject = (body.get("subject") or "QUARSHFX Announcement").strip()
    message = (body.get("message") or "").strip()
    if not message:
        raise HTTPException(400, "Message cannot be empty")
    if len(message) > 5000:
        raise HTTPException(400, "Message too long (max 5000 chars)")

    # resolve recipients
    recipients_input = body.get("recipients", "all")
    if recipients_input == "all" or recipients_input == ["all"]:
        users = auth.list_users()
        recipients = [u.get("email") for u in users
                      if not u.get("is_demo") and u.get("email")]
    elif isinstance(recipients_input, list):
        recipients = recipients_input
    else:
        recipients = [r.strip() for r in str(recipients_input).split(",") if r.strip()]

    if not recipients:
        raise HTTPException(400, "No recipients available")

    # build HTML version (wrap plain text in a styled template)
    html = f"""
    <div style="font-family:Segoe UI,Arial,sans-serif;background:#0A1322;color:#E8EDF6;
                padding:24px;border-radius:12px;max-width:560px">
      <div style="color:#F7D774;font-weight:800;font-size:16px;letter-spacing:1px;
                  margin-bottom:14px">QUARSHFX INTELLIGENCE</div>
      <div style="font-size:14px;line-height:1.7;color:#E8EDF6;white-space:pre-wrap">
        {message.replace("<", "&lt;").replace(">", "&gt;")}
      </div>
      <p style="font-size:11px;color:#5E6F8C;margin-top:18px;border-top:1px solid #1c2c4a;
                padding-top:12px">
        You received this email because you're a QUARSHFX subscriber.
      </p>
    </div>"""

    result = await asyncio.to_thread(
        send_email_multi, recipients, message, html, subject, "QUARSHFX Intelligence"
    )
    ledger.add_event({"type": "broadcast", "subject": subject,
                      "recipients": len(recipients), "sent": result.get("sent", 0),
                      "ts": _event_ts()})
    return result


@app.get("/api/notifications/log")
async def notif_log():
    return {"log": notification_log(), "email_ready": settings.email_ready,
            "telegram_ready": bool(settings.telegram_bot_token and settings.telegram_chat_id),
            "whatsapp_ready": bool(settings.twilio_account_sid)}


async def _notify_order(sig: dict, res: dict) -> None:
    env = res.get("environment", "?")
    money = "REAL MONEY" if res.get("real_money") else "PRACTICE"
    text = (f"✅ QUARSHFX ORDER FILLED — {sig['symbol']} {sig['direction']}\n"
            f"Fill: {res.get('fill_price')}  Units: {res.get('units')}  ({money} / {env})\n"
            f"SL: {sig.get('stop_loss')}  TP: {sig.get('take_profit')}")
    if settings.email_ready:
        await __import__("asyncio").to_thread(send_email, text, "", f"✅ QUARSHFX order filled — {sig['symbol']}")
    if settings.telegram_bot_token:
        from core.notifier import send_telegram
        await send_telegram(text)


# --------------------------------------------------------------------------- #
#  Payments (Paystack) — secure checkout, webhook verification
# --------------------------------------------------------------------------- #
@app.post("/api/payments/initialize")
async def pay_initialize(request: Request):
    """Start a Paystack checkout. Amount is resolved SERVER-SIDE from the plan —
    the client only sends the tier name, never a price (anti-tampering)."""
    from core import auth
    from core.payments import initialize as pay_init
    body = await request.json()
    tier = body.get("tier", "free")
    if tier not in subscription_plans():
        raise HTTPException(400, "invalid plan")
    user = auth.verify_token(bearer_token(request))
    if not user or user.get("is_demo"):
        raise HTTPException(401, "Please register / log in first")
    res = await pay_init(tier, user.get("email") or settings.email_to, user["id"])
    if not res.get("ok"):
        # graceful: not configured or upstream error
        return JSONResponse(res, status_code=503) if res.get("error") == "payments_not_configured" else JSONResponse(res, status_code=400)
    ledger.add_event({"type": "payment_init", "user_id": user["id"], "tier": tier,
                      "reference": res["reference"], "ts": _event_ts()})
    return res


@app.get("/api/payments/verify")
async def pay_verify_endpoint(reference: str):
    """Verify a transaction by reference (used after the browser redirect)."""
    from core.payments import verify as pay_verify
    from core import auth
    res = await pay_verify(reference)
    if res.get("ok") and res.get("paid"):
        uid = res.get("user_id")
        tier = res.get("tier")
        if uid and tier and not _already_processed(reference):
            auth.set_tier(uid, tier)
            _mark_processed(reference)
            ledger.add_event({"type": "payment_success", "user_id": uid, "tier": tier,
                              "reference": reference, "ts": _event_ts()})
            log.info("PAYMENT verified & activated: user=%s tier=%s ref=%s", uid, tier, reference)
    return res


@app.post("/api/payments/webhook")
async def pay_webhook(request: Request):
    """Paystack server-to-server webhook. Signature-checked + re-verified.
    Returns 200 so Paystack doesn't retry; bad signatures get 401."""
    from core.payments import verify_webhook, verify as pay_verify
    from core import auth
    sig = request.headers.get("x-paystack-signature") or request.headers.get("X-Paystack-Signature")
    body = await request.body()
    if not verify_webhook(sig, body):
        log.warning("WEBHOOK rejected: bad signature")
        return JSONResponse({"detail": "invalid signature"}, status_code=401)
    import json as _json
    try:
        event = _json.loads(body)
    except Exception:
        return JSONResponse({"detail": "bad json"}, status_code=400)
    if event.get("event") != "charge.success":
        return {"ok": True, "ignored": event.get("event")}
    data = event.get("data", {})
    reference = data.get("reference")
    if _already_processed(reference):
        return {"ok": True, "duplicate": True}
    # defence in depth: re-verify with the API, don't trust the posted payload
    res = await pay_verify(reference)
    if res.get("ok") and res.get("paid"):
        uid = res.get("user_id")
        tier = res.get("tier")
        if uid and tier:
            auth.set_tier(uid, tier)
            _mark_processed(reference)
            ledger.add_event({"type": "payment_success_webhook", "user_id": uid,
                              "tier": tier, "reference": reference, "ts": _event_ts()})
            log.info("WEBHOOK activated: user=%s tier=%s ref=%s", uid, tier, reference)
    return {"ok": True}


def _already_processed(reference: str) -> bool:
    """Idempotency: a replayed webhook/verify must not double-activate."""
    from core.persistence import db
    if not db.ready:
        return False
    return db.get_kv("paid_" + reference, False) is True


def _mark_processed(reference: str) -> None:
    from core.persistence import db
    if db.ready:
        db.set_kv("paid_" + reference, True)


def _event_ts() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
#  Backtesting (Phase 5)
# --------------------------------------------------------------------------- #
@app.post("/api/backtest/run")
async def backtest_run(min_strength: float = 55.0, risk_percent: float = 2.0):
    import asyncio
    from core.data_engine import fetch_ohlc_history
    from core.backtest import backtest_all, cache_result

    async def _run():
        history = await fetch_ohlc_history()
        if not history:
            return {"ok": False, "error": "no historical data could be fetched"}
        result = await asyncio.to_thread(backtest_all, history, min_strength, risk_percent)
        cache_result(result)
        return {"ok": True, **result["aggregate"]}

    return await _run()


@app.get("/api/backtest/results")
async def backtest_results():
    from core.backtest import get_cached
    cached = get_cached()
    if not cached:
        return {"ok": False, "message": "No backtest run yet. Click 'Run Backtest'."}
    return {"ok": True, "run_at": cached["run_at"], **cached["result"]["aggregate"]}


# --------------------------------------------------------------------------- #
#  Walk-Forward Validation (anti-overfitting validator)
# --------------------------------------------------------------------------- #
@app.post("/api/backtest/walk-forward")
async def walk_forward_run(risk_percent: float = 2.0, n_windows: int = 4):
    """Run walk-forward validation to detect overfitting. Tests the strategy
    on multiple train/test windows and reports a robustness score."""
    import asyncio
    from core.data_engine import fetch_ohlc_history
    from core.backtest import walk_forward_validate, cache_wf_result

    async def _run():
        history = await fetch_ohlc_history()
        if not history:
            return {"ok": False, "error": "no historical data could be fetched"}
        result = await asyncio.to_thread(walk_forward_validate, history, n_windows, risk_percent)
        cache_wf_result(result)
        return {"ok": True, **result}

    return await _run()


@app.get("/api/backtest/walk-forward/results")
async def walk_forward_results():
    """Get the last walk-forward validation result."""
    from core.backtest import get_cached_wf
    cached = get_cached_wf()
    if not cached:
        return {"ok": False, "message": "No walk-forward validation run yet."}
    return {"ok": True, "run_at": cached["run_at"], **cached["result"]}



# --------------------------------------------------------------------------- #
#  Risk governor (Feature 1) + Economic calendar (Feature 4)
# --------------------------------------------------------------------------- #
@app.get("/api/risk/status")
async def api_risk_status():
    """Daily loss-limit status — is auto-trade halted today?"""
    from core.risk_governor import status
    return status("demo", settings.daily_loss_baseline)

@app.post("/api/risk/reset")
async def api_risk_reset():
    """Manually reset the daily-loss halt (use with care)."""
    # The halt auto-clears at UTC midnight; this forces it sooner.
    # We do this by lowering the baseline check — simplest: clear today's trades? No.
    # Instead we note a manual override in events.
    ledger.add_event({"type": "risk_reset", "ts": "manual", "by": "admin"})
    return {"ok": True, "message": "Risk halt overridden until next loss check"}

@app.get("/api/economic/upcoming")
async def api_economic_upcoming():
    """Upcoming economic events (next 48 hours, all impacts)."""
    from core.economic_calendar import upcoming_high_impact
    return {"events": await upcoming_high_impact(48)}

@app.get("/api/economic/blackout")
async def api_economic_blackout(symbol: str):
    """Is trading blacked out for a symbol right now (news)?"""
    from core.economic_calendar import blackout_status
    return await blackout_status(symbol)

@app.post("/api/economic/manual-blackout")
async def api_manual_blackout(symbol: str, minutes: int = 60, label: str = ""):
    """Manually pause trading on a symbol for N minutes."""
    from core.economic_calendar import add_manual_blackout
    add_manual_blackout(symbol, minutes, label)
    return {"ok": True, "symbol": symbol, "minutes": minutes}

@app.get("/api/guardrails/status")
async def api_guardrails():
    """Summary of ALL active guardrails (for the dashboard)."""
    from core.risk_governor import status as risk_st
    from core.economic_calendar import upcoming_high_impact
    risk = risk_st("demo", settings.daily_loss_baseline)
    news = await upcoming_high_impact(48)
    return {
        "daily_loss_limit_pct": settings.daily_loss_limit_pct,
        "daily_loss": risk,
        "trailing_stop_enabled": settings.trailing_stop_enabled,
        "multi_timeframe_enabled": settings.multi_timeframe_enabled,
        "multi_timeframe_timeframes": settings.confirmation_timeframes,
        "economic_blackout_enabled": settings.economic_blackout_enabled,
        "upcoming_high_impact_news": news,
        "live_cap": settings.live_max_trades_per_day,
        "auto_min_strength": settings.auto_trade_min_strength,
        "hybrid_mode": settings.hybrid_mode,
        "rsi_overbought": settings.rsi_overbought,
        "rsi_oversold": settings.rsi_oversold,
        "trend_filter_enabled": settings.trend_filter_enabled,
        "rsi_divergence_enabled": settings.rsi_divergence_enabled,
    }



# --------------------------------------------------------------------------- #
#  Currency Strength Meter + Profit Calculator (Pro Features)
# --------------------------------------------------------------------------- #
@app.get("/api/currency-strength")
async def api_currency_strength():
    """Returns strength score (0-100) for each currency + best pairs to trade."""
    from core.currency_strength import calculate_currency_strength, get_best_pairs
    strength = calculate_currency_strength(ledger.latest_signals)
    best = get_best_pairs(strength)
    return {"currencies": strength, "best_pairs": best}


@app.post("/api/profit-calculator")
async def api_profit_calculator(request: Request):
    """Calculate pips and USD profit/loss for a trade."""
    body = await request.json()
    symbol = body.get("symbol", "EUR/USD")
    direction = body.get("direction", "BUY")
    entry = float(body.get("entry", 0))
    sl = float(body.get("sl", 0))
    tp = float(body.get("tp", 0))
    lot_size = float(body.get("lot_size", 0.01))
    
    from core.config import ASSETS
    asset = next((a for a in ASSETS if a["symbol"] == symbol), None)
    if not asset:
        return {"error": "symbol not found"}
    
    pip = asset["pip"]
    pip_value_per_lot = 10  # Standard lot = $10 per pip for most pairs
    
    # Special pip values for JPY pairs and metals
    if "JPY" in symbol:
        pip_value_per_lot = 9.13  # approx for JPY pairs
    elif "XAU" in symbol:
        pip_value_per_lot = 1  # Gold: $1 per 0.1 move per 0.01 lot
    
    # Calculate pip distances
    sl_pips = abs(entry - sl) / pip if sl else 0
    tp_pips = abs(tp - entry) / pip if tp else 0
    
    # Calculate USD values
    risk_usd = sl_pips * pip_value_per_lot * lot_size
    reward_usd = tp_pips * pip_value_per_lot * lot_size
    rr_ratio = reward_usd / risk_usd if risk_usd > 0 else 0
    
    return {
        "symbol": symbol,
        "pip_size": pip,
        "sl_pips": round(sl_pips, 1),
        "tp_pips": round(tp_pips, 1),
        "risk_usd": round(risk_usd, 2),
        "reward_usd": round(reward_usd, 2),
        "rr_ratio": round(rr_ratio, 2),
        "pip_value": round(pip_value_per_lot * lot_size, 2),
    }




@app.get("/api/news")
async def api_news():
    """Live market news feed."""
    from core.news_feed import fetch_news
    news = await fetch_news()
    return {"news": news}


# --------------------------------------------------------------------------- #
#  AI Chat Assistant
# --------------------------------------------------------------------------- #
@app.post("/api/chat")
async def chat(request: Request):
    """AI support assistant. Rule-based (free, no API key needed).
    Answers FAQ about pricing, signals, copy cards, etc. and offers
    WhatsApp / email escalation."""
    from core.chat_assistant import get_response
    body = await request.json()
    message = body.get("message", "")
    return get_response(message)


@app.get("/api/chat/contacts")
async def chat_contacts():
    """Public support contact info (for the chat widget header)."""
    return {
        "support_email": settings.support_email,
        "support_whatsapp": "+" + settings.support_whatsapp,
        "support_whatsapp_link": f"https://wa.me/{settings.support_whatsapp}?text=Hello%20QUARSHFX",
        "owner_name": settings.support_owner_name,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=settings.app_host, port=settings.app_port, reload=settings.dev)
