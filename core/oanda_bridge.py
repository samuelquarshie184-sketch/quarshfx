"""
OANDA v20 REST bridge — gold/forex/metals CFD trading with REAL broker-side SL/TP.

Why OANDA (not Exness): OANDA has a clean REST API that runs on Linux/Render and
supports broker-managed stop-loss + take-profit orders — exactly what the 2:1 R:R
strategy needs. Exness is MT4/MT5-based and can't be automated from a web app on
Render without a Windows VPS + terminal.

Environment: PRACTICE by default (api-fxpractice.oanda.com) — safe, no real money.
Switch to LIVE (api-fxtrade.oanda.com) only after practice testing + real credentials.

Credentials: create a free OANDA account -> generate an API token -> get Account ID.
Set OANDA_API_KEY, OANDA_ACCOUNT_ID, OANDA_ENVIRONMENT on Render.
"""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from .config import get_settings

log = logging.getLogger("quarshfx.oanda")
settings = get_settings()

# Our symbol -> OANDA instrument
OANDA_INSTRUMENT_MAP = {
    "EUR/USD": "EUR_USD", "GBP/USD": "GBP_USD", "USD/JPY": "USD_JPY",
    "USD/CHF": "USD_CHF", "AUD/USD": "AUD_USD", "USD/CAD": "USD_CAD",
    "XAU/USD": "XAU_USD", "XAG/USD": "XAG_USD",
}

_PRACTICE_URL = "https://api-fxpractice.oanda.com"
_LIVE_URL = "https://api-fxtrade.oanda.com"


class OandaBridge:
    """REST broker bridge for OANDA v20 (gold/forex CFD with SL/TP)."""

    def __init__(self) -> None:
        self._cfg()

    def _cfg(self) -> None:
        self.api_key: str = settings.oanda_api_key
        self.account_id: str = settings.oanda_account_id
        self.environment: str = (settings.oanda_environment or "practice").lower()
        self.base_url: str = _LIVE_URL if self.environment == "live" else _PRACTICE_URL

    def reconfigure(self) -> None:
        self._cfg()

    @property
    def connected(self) -> bool:
        return bool(self.api_key and self.account_id)

    @property
    def is_live_money(self) -> bool:
        return self.connected and self.environment == "live"

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept-Datetime-Format": "RFC3339",
        }

    def status(self) -> dict:
        env = "live" if self.is_live_money else ("practice" if self.connected else "—")
        return {
            "connected": self.connected,
            "broker": "OANDA",
            "environment": env,
            "real_money": self.is_live_money,
            "account_id": self.account_id[-4:] if self.account_id else "",
            "message": ("OANDA " + env + " account connected") if self.connected
                       else "Not connected — add OANDA_API_KEY + OANDA_ACCOUNT_ID",
        }

    # ------------------------------------------------------------------ #
    async def account_summary(self) -> dict:
        if not self.connected:
            return {"connected": False}
        try:
            async with httpx.AsyncClient(timeout=12.0, headers=self._headers()) as c:
                r = await c.get(f"{self.base_url}/v3/accounts/{self.account_id}/summary")
            if r.status_code != 200:
                return {"connected": True, "error": f"HTTP {r.status_code}", "detail": r.text[:160]}
            acc = r.json().get("account", {})
            balance = float(acc.get("balance", 0))
            return {
                "connected": True,
                "balance": round(balance, 2),
                "equity": round(float(acc.get("NAV", balance)), 2),
                "currency": acc.get("currency", "USD"),
                "open_positions": int(acc.get("openPositionCount", 0)),
                "environment": "live" if self.is_live_money else "practice",
            }
        except Exception as exc:
            log.warning("[oanda] account_summary error: %s", str(exc)[:100])
            return {"connected": True, "error": str(exc)[:120]}

    # ------------------------------------------------------------------ #
    async def place_market_order(self, signal: dict, balance: float | None = None,
                                 scalping: bool = False) -> dict:
        """Place a MARKET order on OANDA WITH broker-side SL + TP (the strategy's levels).
        OANDA manages the stop-loss and take-profit at the broker — real risk control."""
        if not self.connected:
            return {"ok": False, "error": "OANDA not connected", "paper": True}
        instrument = OANDA_INSTRUMENT_MAP.get(signal["symbol"])
        if not instrument:
            return {"ok": False, "error": f"no OANDA instrument for {signal['symbol']}"}

        direction = signal.get("direction", "BUY")
        units = self._position_units(signal)
        if units <= 0:
            return {"ok": False, "error": "position size too small"}

        # Sell = negative units on OANDA
        if direction == "SELL":
            units = -units

        sl = signal.get("stop_loss")
        tp = signal.get("tp2") or signal.get("tp1") or signal.get("take_profit")
        if not sl or not tp:
            return {"ok": False, "error": "missing SL/TP levels"}

        order_body: dict[str, Any] = {
            "order": {
                "type": "MARKET",
                "instrument": instrument,
                "units": str(int(units)),
                "stopLossOnFill": {"price": str(round(float(sl), 5))},
                "takeProfitOnFill": {"price": str(round(float(tp), 5))},
            }
        }
        url = f"{self.base_url}/v3/accounts/{self.account_id}/orders"
        try:
            async with httpx.AsyncClient(timeout=12.0, headers=self._headers()) as c:
                r = await c.post(url, json=order_body)
            body = r.json()
            if r.status_code in (200, 201):
                fill = body.get("orderFillTransaction", {})
                fill_price = float(fill.get("price", signal.get("entry", 0)))
                trade_id = fill.get("tradeOpened", {}).get("tradeID", "")
                log.info("OANDA order filled: %s units=%s @%s (SL/TP attached) [%s]",
                         instrument, units, fill_price,
                         "LIVE" if self.is_live_money else "PRACTICE")
                return {
                    "ok": True,
                    "broker_trade_id": str(trade_id),
                    "instrument": instrument,
                    "units": abs(units),
                    "fill_price": fill_price,
                    "environment": "live" if self.is_live_money else "practice",
                    "real_money": self.is_live_money,
                }
            log.warning("OANDA order rejected: %s %s", r.status_code, str(body)[:180])
            return {"ok": False, "error": body.get("errorMessage",
                     (body.get("orderRejectTransaction") or {}).get("reason", f"HTTP {r.status_code}"))}
        except Exception as exc:
            log.warning("[oanda] place_market_order error: %s", str(exc)[:100])
            return {"ok": False, "error": str(exc)[:120]}

    def _position_units(self, signal: dict) -> int:
        """Risk-based units: units = stake / |entry - SL| (risk the stake)."""
        stake = settings.live_trade_stake
        entry = float(signal.get("entry", 0))
        sl = signal.get("stop_loss")
        try:
            sl = float(sl) if sl is not None else None
        except (TypeError, ValueError):
            sl = None
        if not entry or sl is None or entry == sl:
            return 0
        dist = abs(entry - sl)
        units = stake / dist
        # OANDA wants integer units for most instruments; clamp to >= 1
        units = max(1, int(round(units)))
        return units

    # ------------------------------------------------------------------ #
    async def close_trade(self, broker_trade_id: str) -> dict:
        """Close an OANDA trade by ID (units ALL)."""
        if not self.connected or not broker_trade_id:
            return {"ok": False, "error": "not connected / no trade id"}
        url = f"{self.base_url}/v3/accounts/{self.account_id}/trades/{broker_trade_id}/close"
        try:
            async with httpx.AsyncClient(timeout=12.0, headers=self._headers()) as c:
                r = await c.put(url, json={"units": "ALL"})
            if r.status_code in (200, 201):
                fill = r.json().get("orderFillTransaction", {})
                return {"ok": True, "fill_price": float(fill.get("price", 0))}
            return {"ok": False, "error": r.json().get("errorMessage", f"HTTP {r.status_code}")}
        except Exception as exc:
            return {"ok": False, "error": str(exc)[:120]}

    async def get_price(self, symbol: str) -> float | None:
        """Live OANDA price for an instrument."""
        if not self.connected:
            return None
        instrument = OANDA_INSTRUMENT_MAP.get(symbol)
        if not instrument:
            return None
        try:
            async with httpx.AsyncClient(timeout=10.0, headers=self._headers()) as c:
                r = await c.get(
                    f"{self.base_url}/v3/accounts/{self.account_id}/pricing?instruments={instrument}")
            if r.status_code == 200:
                p = r.json().get("prices", [{}])[0].get("closeoutBid")
                return float(p) if p else None
        except Exception:
            return None
        return None


oanda_broker = OandaBridge()
