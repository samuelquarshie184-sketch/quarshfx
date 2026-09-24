"""
Background scan engine.
BULLETPROOF version - never crashes the scheduler.
"""
from __future__ import annotations

import asyncio
import logging
import time

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .config import get_settings
from .data_engine import fetch_all, fetch_training_data
from .signal_engine import (build_all_with_confirmation, build_all,
                            extract_features, compute_trailing_stop, atr_proxy,
                            detect_scalps)
from .market_sessions import market_status
from .notifier import broadcast_signal
from .deriv_bridge import deriv_broker
from .binance_bridge import binance_broker
from .ml_model import ml_model, train_async
from .ledger import ledger
from .risk_governor import (can_trade as risk_can_trade, status as risk_status,
                            is_symbol_in_cooldown as is_in_loss_cooldown,
                            record_loss_cooldown as record_symbol_loss,
                            get_position_scale_plan)
from .economic_calendar import can_trade as news_can_trade, upcoming_high_impact

log = logging.getLogger("quarshfx.engine")
settings = get_settings()

# Auto-select broker: Deriv (primary) or Binance (crypto fallback)
broker = deriv_broker if deriv_broker.connected else binance_broker if binance_broker.connected else deriv_broker

scheduler = AsyncIOScheduler()
_last_scan_epoch: float = 0.0

_scalp_cooldown: dict[str, float] = {}
_latest_scalps: list[dict] = []
_elite_fired: dict[str, float] = {}   # symbol -> last epoch an elite-confluence alert fired (30-min cooldown)
_busy_scan: bool = False             # re-entry guard so concurrent scans can't overlap


async def scan_once() -> dict:
    """One full scan cycle. BULLETPROOF - never crashes.

    Re-entry is guarded by _busy_scan so the background scan loop and the
    poll-driven heartbeat can never overlap (no double-trades, no races).
    """
    global _last_scan_epoch, _busy_scan
    if _busy_scan:
        return {"scanned": 0, "strong": 0, "skipped": "scan in progress"}
    _busy_scan = True
    try:
        quotes = await fetch_all()
        # Refresh fundamentals/sentiment cache (TTL-throttled; safe every scan)
        try:
            from .fundamentals import refresh as _refresh_fundamentals
            await _refresh_fundamentals()
        except Exception:
            pass
        if not quotes:
            log.warning("No quotes returned, skipping scan")
            return {"scanned": 0, "strong": 0, "error": "no data"}
        
        try:
            from .signal_engine_v2 import build_all_v2
            signals = build_all_v2(quotes)
        except Exception as v2_err:
            log.warning("V2 engine failed, falling back to V1: %s", str(v2_err)[:50])
            try:
                signals = await build_all_with_confirmation(quotes)
            except Exception as mtf_err:
                signals = build_all(quotes)
            
        ledger.set_signals(signals)
        _last_scan_epoch = time.time()   # heartbeat: record successful scan

        # LIVE GUARD (v116): record every emitted signal and resolve open ones
        # against real prices — measures the TRUE live edge of the engine
        # (TP1 = +1R win, SL = -1R loss). Non-fatal by design.
        try:
            from .live_guard import guard
            guard.record_signals(signals)
            guard.resolve({s.get("symbol"): s.get("price")
                           for s in signals if s.get("price")})
        except Exception as lg_err:
            log.warning("live-guard tracking failed (non-fatal): %s", str(lg_err)[:60])

        # v124 ARMING RADAR: pre-alert when a focus pair is close to firing
        # (attaches timing estimates to the cards + one-time Telegram buzz)
        try:
            from .arming import attach_arming
            await attach_arming(signals, quotes,
                                ledger.settings.get("notifications") or {})
        except Exception as arm_err:
            log.warning("arming radar failed (non-fatal): %s", str(arm_err)[:60])

        # v128 XM/MT5 AUTO-EXECUTION — AUTO mode only. In CONFIRM mode the
        # Telegram 🚀 EXECUTE button queues the trade instead. Every gate
        # (loss limits, focus pairs, cooldowns, caps, halt) lives inside
        # queue_command — this hook can never bypass them.
        try:
            if (settings.mt5_bridge_enabled and settings.mt5_bridge_token
                    and settings.auto_execute_mode == "auto"):
                from .live_guard import focus_pairs as _fp
                from .mt5_bridge import queue_command as _qcmd
                for s in signals:
                    if (s.get("strategy") in ("mean_reversion", "gold_d1")
                            and s.get("symbol") in _fp()
                            and s.get("direction") in ("BUY", "SELL")
                            and s.get("stop_loss") and s.get("tp1")
                            and s.get("market_open", True)):
                        ok, _why = _qcmd(s["symbol"], s["direction"],
                                         float(s["stop_loss"]), float(s["tp1"]),
                                         market_open=True, source="auto")
                        if ok:
                            from .notifier import send_telegram as _stg
                            await _stg(
                                f"🤖 AUTO-EXECUTED on XM: {s['symbol']} {s['direction']} "
                                f"(SL {s['stop_loss']} · TP {s['tp1']}) — watch MT5.", None)
        except Exception as mt5_err:
            log.warning("mt5 auto hook failed (non-fatal): %s", str(mt5_err)[:60])
        log.info("Scan complete: %d signals, %d tradable", len(signals), sum(1 for s in signals if s.get("tradable")))

        mode = ledger.settings["mode"]
        auto = ledger.settings["auto_trade"]
        notif = ledger.settings["notifications"]

        # v123 QUIET MODE: limit Telegram/email broadcasts to Focus-tab pairs
        # only (AUD/USD, USD/JPY + tracker-promoted). Bell still rings for all.
        _focus_syms = None
        if settings.alerts_focus_only:
            try:
                from .live_guard import focus_pairs
                _focus_syms = focus_pairs()
            except Exception:
                _focus_syms = None

        fired = []
        for s in signals:
            # --- NOTIFICATION LAYER ---
            # Bell rings for strong signals (≥65%). But EMAIL only sends
            # for PRO-grade signals (A+ or A) so you don't get spammed with
            # mediocre setups. This is the professional approach.
            is_strong = (s["strength"] >= settings.auto_trade_min_strength
                         and s["direction"] != "NEUTRAL")
            if not is_strong:
                continue
            if not s.get("market_open", True) and s["kind"] != "crypto":
                continue
            # Bell rings for ALL strong signals (visual + sound alert)
            ledger.ring_bell(s)
            # Email/Telegram for Pro-grade signals (A+ or A) — PLUS every
            # mean-reversion signal: the MR engine only fires at RSI extremes
            # + Bollinger breaches (rare by design), so even a B-grade MR
            # signal right at the threshold is alert-worthy. Without this,
            # the earliest MR entries (best prices) would never alert.
            signal_grade = s.get("grade", "C")
            alert_ok = (signal_grade in ("A+", "A")
                        or s.get("strategy") in ("mean_reversion", "gold_d1"))
            if _focus_syms is not None:
                alert_ok = alert_ok and s["symbol"] in _focus_syms
            if alert_ok:
                await broadcast_signal(s, notif)
                log.info("📧 PRO ALERT [%s]: %s %s str=%s%% (grade=%s%s%s)",
                         signal_grade, s["symbol"], s["direction"], s["strength"], signal_grade,
                         ", MR" if s.get("strategy") == "mean_reversion" else "",
                         " [focus-only]" if _focus_syms is not None else "")
            fired.append(s["symbol"])

            # --- AUTO-TRADE LAYER: only executes if strong AND not blocked ---
            # Hybrid mode blocks auto-trade at RSI extremes, but the alert above
            # still fires so the trader can copy manually.
            if not s.get("strong"):
                if s.get("auto_trade_blocked"):
                    ledger.add_event({"type": "trade_blocked", "symbol": s["symbol"],
                                      "reason": s.get("extreme_warning", "Hybrid: RSI extreme"),
                                      "ts": str(s.get("ts", ""))})
                continue

            # QUALITY GATE: auto-trade A+/A/B (clean). C is NEVER auto-traded.
            _grade = s.get("grade", "C")
            if _grade == "C":
                continue

            # PROVEN-PAIRS ALLOWLIST — only auto-trade pairs with a verified real-data
            # edge (settings.auto_trade_assets). Computed once; the crypto gate below
            # also uses it so PROVEN crypto (BTC) can trade while non-proven crypto can't.
            _allow = {a.strip() for a in (settings.auto_trade_assets or "").split(",") if a.strip()}

            # Crypto: only auto-trade PROVEN crypto (in the allowlist, e.g. BTC).
            # Non-proven crypto (ETH/SOL/BNB/XRP/DOGE) stays display-only (manual copy).
            if s.get("kind") == "crypto" and s["symbol"] not in _allow:
                ledger.add_event({"type": "trade_blocked", "symbol": s["symbol"],
                                  "reason": "crypto not proven — manual copy only",
                                  "ts": str(s.get("ts", ""))})
                continue

            # Proven-pairs gate — every pair (forex/metal/crypto) must be in the allowlist.
            if _allow and s["symbol"] not in _allow:
                ledger.add_event({"type": "trade_blocked", "symbol": s["symbol"],
                                  "reason": "not in proven-pairs allowlist — manual copy only",
                                  "ts": str(s.get("ts", ""))})
                continue

            # SESSION FILTER: only auto-trade forex/metals during high-volatility hours
            # (London session 8AM-5PM Accra/GMT = 8-17 UTC). Skip Asian session (false signals).
            # This alone improves win rate by avoiding low-quality chop.
            from datetime import datetime as _dt, timezone as _tz
            _utc_h = _dt.now(_tz.utc).hour
            if s.get("kind") in ("forex", "metal") and not (8 <= _utc_h < 17):
                continue

            if auto and s["strength"] >= settings.auto_trade_min_strength:
                # CIRCUIT BREAKER: block new auto-trades if max-drawdown limit is tripped
                if ledger.drawdown_status(mode)["halted"]:
                    ledger.add_event({"type": "trade_blocked", "symbol": s["symbol"],
                                      "reason": "drawdown circuit breaker tripped (reset from Tools)",
                                      "ts": str(s.get("ts", ""))})
                    continue
                # Don't pile into a symbol we already hold — prevents correlated
                # over-trading (one bad call = ONE loss, not many duplicates).
                if any(ot["symbol"] == s["symbol"] for ot in ledger.open_trades):
                    continue
                ok, reason = ledger.can_auto_trade(mode, settings.live_max_trades_per_day)
                if not ok:
                    ledger.add_event({"type": "trade_blocked", "symbol": s["symbol"], "reason": reason, "ts": str(s.get("ts", ""))})
                    continue
                
                ok, reason = risk_can_trade("demo", settings.daily_loss_baseline)
                if not ok:
                    ledger.add_event({"type": "trade_blocked", "symbol": s["symbol"], "reason": reason, "ts": str(s.get("ts", ""))})
                    continue

                # LOSS COOLDOWN CHECK: skip symbols that recently hit stop-loss
                if is_in_loss_cooldown(s["symbol"]):
                    ledger.add_event({"type": "trade_blocked", "symbol": s["symbol"], "reason": "loss cooldown active", "ts": str(s.get("ts", ""))})
                    continue
                
                # News blackout REMOVED — was over-blocking forex/metals constantly.
                # The SL/TP + drawdown breaker manage risk during news. To re-enable,
                # uncomment the news_can_trade check below.
                # ok, reason = await news_can_trade(s["symbol"])
                # if not ok:
                #     ledger.add_event({"type": "trade_blocked", "symbol": s["symbol"], "reason": reason, "ts": str(s.get("ts", ""))})
                #     continue
                
                # MTF confirmation is already reflected in the strength (dampened if
                # unconfirmed). NO hard veto — trades still flow, just at lower conviction.
                # (Removed the hard `continue` that was blocking ALL unconfirmed signals.)

                broker_result = None
                if mode == "live" and broker.connected:
                    acct = await broker.account_summary()
                    bal = acct.get("balance") if acct.get("connected") else None
                    broker_result = await broker.place_market_order(s, balance=bal)
                    if not broker_result.get("ok"):
                        # LIVE order couldn't be placed (SELL/short, non-crypto,
                        # below Binance minimum, or rejected) — do NOT open a phantom
                        # paper trade; just skip this signal.
                        log.info("LIVE skip %s %s: %s", s.get("direction"), s["symbol"], broker_result.get("error"))
                        ledger.add_event({"type": "live_skip", "symbol": s["symbol"],
                                          "direction": s.get("direction"),
                                          "reason": broker_result.get("error"), "ts": str(s.get("ts", ""))})
                        continue

                trade = ledger.open_trade(
                    s, mode, source="auto",
                    broker_id=broker_result.get("broker_trade_id") if broker_result else None,
                    fill_price=broker_result.get("fill_price") if broker_result else None,
                    fill_units=broker_result.get("units") if (broker_result and broker_result.get("ok")) else None,
                    real_money=bool(broker_result and broker_result.get("ok") and broker_result.get("real_money")),
                )
                # Record position scaling plan on the trade
                scale_plan = get_position_scale_plan()
                ledger.add_event({"type": "auto_trade", "symbol": s["symbol"], "direction": s["direction"], "strength": s["strength"], "mode": mode, "broker": broker_result or {"paper": True}, "scaling_plan": scale_plan, "ts": trade["opened"]})
                log.info("AUTO trade %s %s @%s (str %s) scale=%s %s", s["symbol"], s["direction"], s["entry"], s["strength"], len(scale_plan), "REAL" if broker_result and broker_result.get("ok") else "paper")

        # ================================================================== #
        #  ELITE CONFLUENCE ALERT                                              #
        #  When a PROVEN pair reaches full confluence (>=5 of 6 strategies    #
        #  aligned), fire bell + email + Telegram so the trader is notified   #
        #  without watching the screen. 30-min cooldown per symbol = no spam. #
        # ================================================================== #
        _LAYER_NAMES = ["technical", "structure", "smc", "fundamentals", "ml", "advanced"]
        _allow = {a.strip() for a in (settings.auto_trade_assets or "").split(",") if a.strip()}
        if _focus_syms is not None:
            _allow = _allow & _focus_syms   # v123: elite alerts follow focus-only mode too
        for s in signals:
            d = s.get("direction")
            if d == "NEUTRAL" or s.get("symbol") not in _allow:
                continue
            layers = s.get("layers", {}) or {}
            cc = sum(1 for n in _LAYER_NAMES
                     if layers.get(n, {}).get("dir") == d and (layers.get(n, {}).get("conf") or 0) > 5)
            if cc < 5:                       # need full / near-full confluence
                continue
            sym = s["symbol"]
            if (time.time() - _elite_fired.get(sym, 0)) < 1800:   # 30-min cooldown
                continue
            _elite_fired[sym] = time.time()
            elite = dict(s)
            elite["grade"] = "A+"
            elite["strength"] = max(s.get("strength", 0), 85)
            elite["elite_confluence"] = cc
            ledger.ring_bell(elite)                          # bell + alarm panel (always works)
            await broadcast_signal(elite, notif)             # email + Telegram (if enabled)
            ledger.add_event({"type": "elite_confluence", "symbol": sym, "direction": d,
                              "confluence": f"{cc}/6", "strength": elite["strength"],
                              "ts": str(s.get("ts", ""))})
            log.info("ELITE CONFLUENCE ALERT: %s %s — %d/6 layers aligned (proven pair)",
                     sym, d, cc)

        # ================================================================== #
        #  SCALPING ENGINE - scan live data for 15-min directional setups
        #  Runs on the SAME live quotes every scan cycle. Detects momentum,
        #  rings bell, sends alerts, and auto-trades via Deriv (scalping=True).
        #  Cooldown prevents duplicate trades: one scalp per symbol per window.
        # ================================================================== #
        global _latest_scalps
        scalp_fired = []
        try:
            scalps = detect_scalps(quotes)
            _latest_scalps = scalps

            now_ts = time.time()
            cooldown_sec = settings.scalping_duration * 60

            for scalp in scalps:
                sym = scalp["symbol"]
                last = _scalp_cooldown.get(sym, 0)
                if (now_ts - last) < cooldown_sec:
                    continue
                if not scalp.get("market_open", True):
                    continue
                ledger.ring_bell(scalp)
                # Email ONLY for Pro-grade scalps (A+ or A) — same rule as main signals.
                # v123: scalp broadcasts are OFF in focus-only mode (scalps are
                # unproven display/alert-only — the bell still rings on screen).
                if scalp.get("grade", "C") in ("A+", "A") and _focus_syms is None:
                    await broadcast_signal(scalp, notif)
                scalp_fired.append(sym)

                # --- SCALPS ARE DISPLAY/ALERT ONLY: NEVER auto-traded (per owner request).
                # Only spot (crypto) + CFD/FTMO (main) signals are auto-traded.
                # The bell + email above still fire, so scalps remain visible for manual copy.
        except Exception as scalp_err:
            log.warning("Scalping engine error (non-fatal): %s", str(scalp_err)[:80])

        return {"scanned": len(signals), "strong": len(fired), "scalps": len(scalp_fired),
                "mode": mode, "auto": auto, "market": market_status()}

    except Exception as e:
        log.error("SCAN CRASHED but survived: %s", str(e)[:100])
        return {"scanned": 0, "strong": 0, "error": str(e)[:100]}
    finally:
        _busy_scan = False


async def update_trailing_stops() -> None:
    """Update trailing stop-loss for open paper trades AND close trades that hit SL/TP."""
    if not settings.trailing_stop_enabled:
        # Even if trailing is disabled, we still need to close trades at SL/TP
        pass
    try:
        open_trades = list(ledger.open_trades)
        for t in open_trades:
            sig = next((s for s in ledger.latest_signals if s["symbol"] == t["symbol"]), None)
            if not sig:
                continue
            cur_price = sig["price"]
            direction = t["direction"]
            entry = t["entry"]
            trade_id = t["id"]
            
            tp1 = t.get("tp1") or t.get("take_profit")
            units = t.get("units") or 0.0
            stake = t.get("stake") or settings.deriv_stake

            # ---- STAGE 1: TP1 (1R target) hit -> CLOSE AS WIN ----
            # Pure 1:1 R:R: the moment price reaches the 1R target, bank the win.
            # This is the proven setting (51% WR on 6-month real data). No
            # breakeven dance — closing at the first target locks the edge.
            if tp1:
                tp1_hit = (direction == "BUY" and cur_price >= tp1) or (direction == "SELL" and cur_price <= tp1)
                if tp1_hit:
                    exit_price = tp1
                    if t.get("real_money") and getattr(broker, "sell_quantity", None) and units > 0:
                        sell = await broker.sell_quantity(t["symbol"], units)
                        if sell.get("ok") and sell.get("fill_price"):
                            exit_price = sell["fill_price"]
                        else:
                            log.warning("LIVE SELL failed (TP1) %s: %s", t["symbol"], sell.get("error"))
                    move = (exit_price - entry) if direction == "BUY" else (entry - exit_price)
                    pnl = round(units * move, 2) if units > 0 else round(stake, 2)
                    ledger.close_trade(trade_id, pnl)
                    log.info("[CLOSE-TP1] %s %s entry=%s exit=%s pnl=$%s%s",
                             t["symbol"], direction, entry, exit_price, pnl,
                             " [LIVE]" if t.get("real_money") else "")
                    continue

            # ---- STAGE 2: STOP-LOSS hit -> close as loss ----
            sl = t.get("stop_loss")
            if sl:
                sl_hit = (direction == "BUY" and cur_price <= sl) or (direction == "SELL" and cur_price >= sl)
                if sl_hit:
                    exit_price = sl
                    if t.get("real_money") and getattr(broker, "sell_quantity", None) and units > 0:
                        sell = await broker.sell_quantity(t["symbol"], units)
                        if sell.get("ok") and sell.get("fill_price"):
                            exit_price = sell["fill_price"]
                        else:
                            log.warning("LIVE SELL failed (SL) %s: %s", t["symbol"], sell.get("error"))
                    move = (exit_price - entry) if direction == "BUY" else (entry - exit_price)
                    pnl = round(units * move, 2) if units > 0 else round(-stake, 2)
                    record_symbol_loss(t["symbol"])
                    ledger.close_trade(trade_id, pnl)
                    log.info("[CLOSE-SL] %s %s entry=%s exit=%s pnl=$%s%s",
                             t["symbol"], direction, entry, exit_price, pnl,
                             " [LIVE]" if t.get("real_money") else "")
                    continue

            # ---- STAGE 4: TRAILING STOP (only tightens SL in the favorable direction) ----
            if settings.trailing_stop_enabled:
                best_key = f"best_{trade_id}"
                prev_best = getattr(update_trailing_stops, best_key, entry)
                best = max(prev_best, cur_price) if direction == "BUY" else min(prev_best, cur_price)
                setattr(update_trailing_stops, best_key, best)
                atr = abs(entry - (sig.get("stop_loss") or entry)) / 1.5 if sig.get("stop_loss") else entry * 0.002
                new_sl = compute_trailing_stop(direction, entry, best, cur_price, atr)
                cur_sl = t.get("stop_loss")
                if new_sl is not None and cur_sl:
                    better = (direction == "BUY" and new_sl > cur_sl) or (direction == "SELL" and new_sl < cur_sl)
                    if better:
                        t["stop_loss"] = round(new_sl, 5)
    except Exception as e:
        log.error("Trade management failed: %s", str(e)[:80])


_bg_loop_started: bool = False


async def _background_scan_loop() -> None:
    """Reliable continuous scanner. APScheduler's interval job can silently stop
    firing on cloud runtimes; this plain asyncio loop GUARANTEES the bot keeps
    scanning (and therefore auto-trading) every refresh_interval_sec — even when
    nobody has the dashboard open. Overlap with heartbeat-forced scans is
    prevented by the _busy_scan guard inside scan_once."""
    global _bg_loop_started
    if _bg_loop_started:
        return
    _bg_loop_started = True
    await asyncio.sleep(settings.refresh_interval_sec)   # let startup settle
    log.info("Background scan loop active — scanning every %ss (unattended-safe)",
             settings.refresh_interval_sec)
    while True:
        try:
            await scan_once()
            await update_trailing_stops()   # close trades that hit SL/TP (every cycle)
            # v120: daily digest email (self-limiting: once per weekday, after 20:00 UTC)
            try:
                from .digest import maybe_send_daily_digest
                await maybe_send_daily_digest()
            except Exception:
                pass
        except Exception as exc:
            log.error("background scan loop error: %s", str(exc)[:80])
        await asyncio.sleep(settings.refresh_interval_sec)


def start() -> None:
    scheduler.add_job(
        scan_once, "interval", seconds=settings.refresh_interval_sec,
        id="scan", next_run_time=None, max_instances=1, coalesce=True,
    )
    # Trade management (SL/TP closure) MUST always run — NOT gated on trailing_stop.
    # trailing_stop_enabled only controls the optional trailing-stop tightening (Stage 4).
    scheduler.add_job(
        update_trailing_stops, "interval", seconds=30,
        id="trailing", max_instances=1, coalesce=True,
    )
    scheduler.add_job(
        _maybe_retrain, "interval", minutes=30, id="retrain",
        max_instances=1, coalesce=True,
    )
    scheduler.start()
    log.info("Scan engine started — interval=%ss", settings.refresh_interval_sec)


async def _maybe_retrain() -> None:
    if not ml_model.trained or ml_model.training:
        return
    try:
        series = await fetch_training_data()
        retrained = await asyncio.to_thread(ml_model.maybe_retrain_from_outcomes, series)
        if retrained:
            log.info("ML model auto-retrained from live trade outcomes")
    except Exception as exc:
        log.warning("auto-retrain failed: %s", exc)


async def bootstrap_model() -> dict:
    if ml_model.load():
        log.info("ML model loaded from disk")
        return {"ok": True, "loaded": True}
    log.info("Training ML model from historical candles (first run)...")
    result = await train_async()
    if result.get("ok"):
        log.info("ML model trained: %s", {k: result[k] for k in ("samples", "holdout_acc") if k in result})
    else:
        log.warning("ML training deferred: %s", result.get("error"))
    return result


def stop() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)


# --------------------------------------------------------------------------- #
#  SELF-HEALING HEARTBEAT
#  APScheduler can silently die on cloud platforms (Render/Railway). The web
#  server keeps running but scans stop forever. This heartbeat fixes that:
#  every time the dashboard polls /api/signals, we check if the scheduler is
#  alive. If it died (or if no scan has happened in 2x the interval), we
#  restart it AND trigger an immediate scan. This guarantees the scanner
#  NEVER stays frozen for more than a few seconds.
# --------------------------------------------------------------------------- #
def ensure_scheduler_running() -> bool:
    """Check if the scheduler is alive. If not, restart it. Returns True if
    a restart was performed (so the caller can trigger an immediate scan)."""
    global _last_scan_epoch
    restarted = False
    try:
        if not scheduler.running:
            log.warning("⚠️ SCHEDULER DIED — restarting self-healing heartbeat")
            # remove stale jobs so we don't get duplicates
            try:
                scheduler.remove_all_jobs()
            except Exception:
                pass
            start()
            restarted = True
    except Exception as exc:
        log.error("scheduler health check failed: %s", str(exc)[:80])
        try:
            start()
            restarted = True
        except Exception:
            pass
    return restarted


async def heartbeat() -> dict:
    """Called on every /api/signals poll (every ~4s from the frontend).
    
    TWO-LAYER self-healing:
    1. If scheduler DIED → restart it
    2. If scheduler is running but scans are STALE (no scan in 3x interval) 
       → trigger an immediate non-blocking scan via asyncio.ensure_future
    
    The stale check is CRITICAL: APScheduler can report running=True while
    the scan job silently fails on every tick. Without this check, the
    dashboard freezes until someone clicks "Rescan" manually.
    """
    global _last_scan_epoch
    restarted = ensure_scheduler_running()
    now = time.time()
    scan_age = (now - _last_scan_epoch) if _last_scan_epoch else 999
    
    # STALE SCAN DETECTION — if no successful scan in 3x the interval,
    # force an immediate scan in the background (non-blocking)
    stale = scan_age > (settings.refresh_interval_sec * 3)
    if stale and _last_scan_epoch > 0:
        log.warning("⚠️ STALE SCAN detected (age=%ds, threshold=%ds) — forcing immediate scan",
                    int(scan_age), settings.refresh_interval_sec * 3)
        asyncio.ensure_future(scan_once())
    elif _last_scan_epoch == 0:
        # First-ever heartbeat with no scan yet — kick one off
        log.info("No scan on record — triggering initial scan")
        asyncio.ensure_future(scan_once())
    
    return {"scheduler_running": scheduler.running, "restarted": restarted,
            "last_scan_age_sec": int(scan_age) if _last_scan_epoch else -1}
