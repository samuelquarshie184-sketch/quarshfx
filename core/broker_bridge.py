"""
Broker bridge — OANDA v20 REST.

This is REAL production code that talks to OANDA's live REST API over HTTPS.
  - Practice account (api-fxpractice.oanda.com): real market data, real fills,
    DEMO money. Get one free at oanda.com → "Practice Account".
  - Live account    (api-fxtrade.oanda.com):   real money. Same code; swap token.

Why OANDA and not MetaTrader here: the MetaTrader5 python library only runs on
Windows with the MT terminal open — it cannot run on a free Linux cloud box.
OANDA is pure HTTPS, runs anywhere, and supports all 9 of our instruments
including XAU_USD / XAG_USD.

Behaviour:
  - No credentials configured  -> bridge reports "not connected"; the engine
    keeps using the internal demo ledger so the dashboard never breaks.
  - Credentials configured      -> real orders are placed on YOUR OANDA account
    (practice or live depending on the token). All guardrails still apply:
    strength >= 65%, live cap 6/day, kill-switch, manual stop.

NO real money is ever moved without the trader setting OANDA_API_TOKEN +
OANDA_ACCOUNT_ID in the environment AND enabling LIVE + auto-trade.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from .config import get_settings

log = logging.getLogger("quarshfx.broker")
settings = get_settings()

# OANDA instrument symbols use underscore, not slash.
SYMBOL_MAP = {
    "EUR/USD": "EUR_USD", "GBP/USD": "GBP_USD", "USD/JPY": "USD_JPY",
    "USD/CHF": "USD_CHF", "AUD/USD": "AUD_USD", "USD/CAD": "USD_CAD",
    "XAU/USD": "XAU_USD", "XAG/USD": "XAG_USD", "BTC/USD": "BTC_USD",
    "ETH/USD": "ETH_USD", "SOL/USD": "SOL_USD", "BNB/USD": "BNB_USD",
    "XRP/USD": "XRP_USD", "DOGE/USD": "DOGE_USD",
}

PRACTICE_URL = "https://api-fxpractice.oanda.com/v3"
LIVE_URL = "https://api-fxtrade.oanda.com/v3"


class OANDABridge:
    """Thin async wrapper over the OANDA v20 REST API."""

    def __init__(self) -> None:
        self._cfg()  # read settings at construction; re-readable via reconfigure()

    def _cfg(self) -> None:
        self.token: str = settings.oanda_api_token
        self.account_id: str = settings.oanda_account_id
        self.environment: str = settings.oanda_environment  # "practice" | "live"
        self.base_url: str = LIVE_URL if self.environment == "live" else PRACTICE_URL
        self.default_units: int = settings.broker_default_units
        self.risk_percent: float = settings.broker_risk_percent
        self.max_units: int = settings.broker_max_units

    def reconfigure(self) -> None:
        """Re-read settings from the environment (after .env change at runtime)."""
        self._cfg()

    @property
    def connected(self) -> bool:
        return bool(self.token and self.account_id)

    @property
    def is_live_money(self) -> bool:
        """True only if pointing at the REAL money environment with creds."""
        return self.connected and self.environment == "live"

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept-Datetime-Format": "RFC3339",
        }

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=12.0, headers=self._headers())

    def status(self) -> dict:
        return {
            "connected": self.connected,
            "broker": "OANDA v20",
            "environment": self.environment if self.connected else "—",
            "real_money": self.is_live_money,
            "account_id": (self.account_id[:4] + "…" + self.account_id[-3:]) if self.account_id else "",
            "base_url": self.base_url if self.connected else "",
            "message": (
                "LIVE money account connected" if self.is_live_money else
                "Practice (demo-money) account connected" if self.connected else
                "Not connected — add OANDA_API_TOKEN + OANDA_ACCOUNT_ID to .env"
            ),
        }

    # ------------------------------------------------------------------ #
    def _compute_units(self, signal: dict, balance: float | None) -> int:
        """
        Position sizing. Default: fixed micro-lot (broker_default_units).
        If broker_risk_percent > 0: risk a % of balance across the SL distance.
        Units are signed: + buy, - sell.
        """
        sign = 1 if signal["direction"] == "BUY" else -1
        units = self.default_units
        if self.risk_percent > 0 and balance and signal.get("entry") and signal.get("stop_loss"):
            risk_amount = balance * (self.risk_percent / 100.0)
            stop_dist = abs(signal["entry"] - signal["stop_loss"]) or (signal["entry"] * 0.002)
            units = int(risk_amount / stop_dist) if stop_dist > 0 else self.default_units
        # safety cap + minimum
        units = max(1, min(units, self.max_units))
        return sign * units

    # ------------------------------------------------------------------ #
    async def account_summary(self) -> dict:
        """Real account balance / equity / unrealised P&L from OANDA."""
        if not self.connected:
            return {"connected": False}
        try:
            async with self._client() as c:
                r = await c.get(f"{self.base_url}/accounts/{self.account_id}/summary")
            if r.status_code != 200:
                return {"connected": True, "error": f"HTTP {r.status_code}", "detail": r.text[:200]}
            s = r.json().get("account", {})
            return {
                "connected": True,
                "balance": float(s.get("balance", 0)),
                "equity": float(s.get("NAV", s.get("balance", 0))),
                "unrealized_pnl": float(s.get("unrealizedPL", 0)),
                "realized_pnl": float(s.get("pl", 0)),
                "currency": s.get("currency", "USD"),
                "margin_used": float(s.get("marginUsed", 0)),
                "open_positions": int(s.get("openPositionCount", 0)),
                "environment": self.environment,
            }
        except Exception as exc:
            log.warning("[broker] account_summary error: %s", exc)
            return {"connected": True, "error": str(exc)[:160]}

    async def place_market_order(self, signal: dict, balance: float | None = None) -> dict:
        """
        Place a REAL market order on OANDA with SL + TP attached.
        Returns the broker response or an error dict. NEVER raises.
        """
        if not self.connected:
            return {"ok": False, "error": "broker not connected", "paper": True}
        instrument = SYMBOL_MAP.get(signal["symbol"])
        if not instrument:
            return {"ok": False, "error": f"no OANDA mapping for {signal['symbol']}"}

        units = self._compute_units(signal, balance)
        order: dict[str, Any] = {
            "units": str(units),
            "instrument": instrument,
            "timeInForce": "FOK",
            "type": "MARKET",
            "positionFill": "DEFAULT",
        }
        if signal.get("stop_loss"):
            order["stopLossOnFill"] = {"price": f"{signal['stop_loss']:.5f}".rstrip("0").rstrip("."),
                                       "timeInForce": "GTC"}
            # Feature 2: trailing stop-loss on OANDA (server-side auto-trail)
            if settings.trailing_stop_enabled:
                trail_dist = abs(signal["entry"] - signal["stop_loss"])
                order["trailingStopLossOnFill"] = {
                    "distance": f"{trail_dist:.5f}".rstrip("0").rstrip("."),
                    "timeInForce": "GTC"}
        if signal.get("take_profit"):
            order["takeProfitOnFill"] = {"price": f"{signal['take_profit']:.5f}".rstrip("0").rstrip("."),
                                         "timeInForce": "GTC"}

        try:
            async with self._client() as c:
                r = await c.post(
                    f"{self.base_url}/accounts/{self.account_id}/orders",
                    json={"order": order},
                )
            body = r.json()
            if r.status_code in (200, 201):
                f = body.get("orderFillTransaction", {})
                log.info("BROKER order filled: %s %s units=%s fill=%s",
                         instrument, signal["direction"], units, f.get("price"))
                return {
                    "ok": True,
                    "broker_trade_id": f.get("id") or f.get("orderID"),
                    "instrument": instrument,
                    "units": units,
                    "fill_price": float(f.get("price", 0)) if f.get("price") else signal["entry"],
                    "environment": self.environment,
                    "real_money": self.is_live_money,
                }
            log.warning("BROKER order rejected: %s %s", r.status_code, body)
            return {"ok": False, "error": body.get("errorMessage", f"HTTP {r.status_code}"),
                    "status": r.status_code, "detail": str(body)[:200]}
        except Exception as exc:
            log.warning("[broker] place_market_order error: %s", exc)
            return {"ok": False, "error": str(exc)[:160]}

    async def close_trade(self, broker_trade_id: str) -> dict:
        if not self.connected or not broker_trade_id:
            return {"ok": False, "error": "no broker trade id"}
        try:
            async with self._client() as c:
                r = await c.put(
                    f"{self.base_url}/accounts/{self.account_id}/trades/{broker_trade_id}/close"
                )
            body = r.json()
            if r.status_code in (200, 201):
                return {"ok": True, "environment": self.environment}
            return {"ok": False, "error": body.get("errorMessage", f"HTTP {r.status_code}")}
        except Exception as exc:
            return {"ok": False, "error": str(exc)[:160]}

    async def open_trades(self) -> dict:
        """List real open positions on the broker account."""
        if not self.connected:
            return {"connected": False, "trades": []}
        try:
            async with self._client() as c:
                r = await c.get(f"{self.base_url}/accounts/{self.account_id}/openTrades")
            if r.status_code != 200:
                return {"connected": True, "error": f"HTTP {r.status_code}", "trades": []}
            trades = [
                {
                    "id": t.get("id"),
                    "instrument": t.get("instrument"),
                    "units": int(float(t.get("units", 0))),
                    "direction": "BUY" if float(t.get("units", 0)) > 0 else "SELL",
                    "price": float(t.get("price", 0)),
                    "unrealized_pnl": float(t.get("unrealizedPL", 0)),
                    "open_time": t.get("openTime"),
                }
                for t in r.json().get("trades", [])
            ]
            return {"connected": True, "trades": trades}
        except Exception as exc:
            return {"connected": True, "error": str(exc)[:160], "trades": []}


broker = OANDABridge()
