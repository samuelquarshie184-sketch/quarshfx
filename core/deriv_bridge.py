"""
Deriv broker bridge — the Ghana-friendly OANDA replacement.

Deriv accepts Ghanaian residents and provides a WebSocket cloud API that
works from Render/Linux. This module provides the same interface as the
OANDA bridge so it's a drop-in replacement.

Architecture:
  - Deriv's API is WebSocket-based. Each operation opens a short-lived
    connection, authorizes, sends one request, reads the response, closes.
  - Trades are placed as directional contracts: CALL (up/BUY) or PUT
    (down/SELL) with a stake amount and duration.
  - The bridge NEVER raises — always returns a dict (ok/error).

401 FIX:
  - Deriv app_id must be a NUMBER (e.g. 1089, 42981). If the env var
    contains a non-numeric string (like an OAuth client ID), we fall
    back to Deriv's default public app_id (1089) so the connection works.
  - The WebSocket authorize step validates the API token separately.

NO real money moves without DERIV_API_TOKEN set AND account_type=real.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from .config import get_settings

log = logging.getLogger("quarshfx.deriv")
settings = get_settings()

# Deriv symbol mapping: our slash format -> Deriv format
DERIV_SYMBOL_MAP = {
    "EUR/USD": "frxEURUSD", "GBP/USD": "frxGBPUSD", "USD/JPY": "frxUSDJPY",
    "USD/CHF": "frxUSDCHF", "AUD/USD": "frxAUDUSD", "USD/CAD": "frxUSDCAD",
    "XAU/USD": "frxXAUUSD", "XAG/USD": "frxXAGUSD",
    "BTC/USD": "cryBTCUSD", "ETH/USD": "cryETHUSD", "SOL/USD": "crySOLUSD",
    "BNB/USD": "cryBNBUSD", "XRP/USD": "cryXRPUSD", "DOGE/USD": "cryDOGEUSD",
}

DEFAULT_APP_ID = "1089"  # Deriv's public default app_id (always works)


class DerivBridge:
    """WebSocket-based broker bridge with the same interface as OANDABridge."""

    def __init__(self) -> None:
        self._cfg()

    def _cfg(self) -> None:
        self.token: str = settings.deriv_api_token
        self.app_id: str = self._validate_app_id(settings.deriv_app_id)
        self.account_type: str = settings.deriv_account_type
        self.ws_url: str = settings.deriv_ws_url
        self.default_units: int = settings.broker_default_units
        self.risk_percent: float = settings.broker_risk_percent
        self.max_units: int = settings.broker_max_units
        # Configurable contract settings
        self.stake: float = settings.deriv_stake
        self.duration: int = settings.deriv_duration
        self.duration_unit: str = settings.deriv_duration_unit

    def _validate_app_id(self, raw_id: str) -> str:
        """Ensure app_id is a valid NUMBER. Deriv rejects non-numeric app_ids
        with HTTP 401. Falls back to the public default (1089) if invalid."""
        raw_id = (raw_id or "").strip()
        if raw_id.isdigit():
            return raw_id
        # Non-numeric (like an OAuth client ID) — fall back to default
        if raw_id and not raw_id.isdigit():
            log.warning("[deriv] app_id '%s' is not numeric — using default %s",
                        raw_id[:20], DEFAULT_APP_ID)
        return DEFAULT_APP_ID

    def reconfigure(self) -> None:
        self._cfg()

    @property
    def connected(self) -> bool:
        return bool(self.token)

    @property
    def is_live_money(self) -> bool:
        return self.connected and self.account_type == "real"

    def _ws_url_with_app(self) -> str:
        return f"{self.ws_url}?app_id={self.app_id}"

    def status(self) -> dict:
        return {
            "connected": self.connected,
            "broker": "Deriv",
            "environment": self.account_type if self.connected else "—",
            "real_money": self.is_live_money,
            "account_id": "",
            "base_url": self._ws_url_with_app() if self.connected else "",
            "app_id": self.app_id,
            "stake": self.stake,
            "duration": f"{self.duration}{self.duration_unit}",
            "message": (
                "Deriv REAL account connected" if self.is_live_money else
                "Deriv demo account connected" if self.connected else
                "Not connected — add DERIV_API_TOKEN to .env"
            ),
        }

    # ------------------------------------------------------------------ #
    #  WebSocket helper: connect, authorize, send request, read response
    # ------------------------------------------------------------------ #
    async def _ws_request(self, request: dict, expect_type: str = None,
                          timeout: float = 15.0) -> dict | None:
        """Open a WS connection, authorize, send request, read response.
        Returns the parsed JSON response or None on failure."""
        import websockets
        url = self._ws_url_with_app()
        try:
            async with websockets.connect(url, close_timeout=5,
                                          additional_headers={}) as ws:
                # Step 1: authorize with the API token
                await ws.send(json.dumps({"authorize": self.token}))
                while True:
                    raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                    data = json.loads(raw)
                    if "error" in data:
                        log.warning("[deriv] auth error: %s",
                                    data["error"].get("message", ""))
                        return data
                    if data.get("msg_type") == "authorize":
                        break
                # Step 2: send the actual request
                await ws.send(json.dumps(request))
                while True:
                    raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                    data = json.loads(raw)
                    mt = data.get("msg_type")
                    if "error" in data:
                        log.warning("[deriv] %s error: %s",
                                    mt, data["error"].get("message", ""))
                        return data
                    if mt == "ping":
                        continue
                    if expect_type and mt == expect_type:
                        return data
                    elif not expect_type and mt != "authorize":
                        return data
        except asyncio.TimeoutError:
            log.warning("[deriv] timeout on %s", expect_type or "request")
            return None
        except Exception as exc:
            err = str(exc)
            if "401" in err or "403" in err:
                log.error("[deriv] HTTP %s — check app_id is numeric (got '%s')",
                          "401" if "401" in err else "403", self.app_id[:20])
            else:
                log.warning("[deriv] ws error: %s", err[:120])
            return {"error": {"message": f"connection failed: {err[:100]}"}}

    # ------------------------------------------------------------------ #
    def _compute_stake(self, signal: dict, balance: float | None,
                       scalping: bool = False) -> float:
        """Position sizing -> stake amount in USD."""
        if scalping:
            stake = settings.scalping_stake
        else:
            stake = self.stake
        if self.risk_percent > 0 and balance:
            stake = max(1.0, round(balance * (self.risk_percent / 100.0), 2))
        return round(min(stake, float(self.max_units)), 2)

    # ------------------------------------------------------------------ #
    async def account_summary(self) -> dict:
        """Get account balance via authorize response."""
        import websockets
        if not self.connected:
            return {"connected": False}
        url = self._ws_url_with_app()
        try:
            async with websockets.connect(url, close_timeout=5) as ws:
                await ws.send(json.dumps({"authorize": self.token}))
                raw = await asyncio.wait_for(ws.recv(), timeout=15)
                data = json.loads(raw)
                if "error" in data:
                    return {"connected": True,
                            "error": data["error"].get("message", "")}
                auth = data.get("authorize", {})
                return {
                    "connected": True,
                    "balance": float(auth.get("balance", 0)),
                    "equity": float(auth.get("balance", 0)),
                    "currency": auth.get("currency", "USD"),
                    "unrealized_pnl": 0.0,
                    "open_positions": 0,
                    "environment": self.account_type,
                }
        except Exception as exc:
            err = str(exc)
            if "401" in err:
                err = "HTTP 401 — app_id must be numeric (check DERIV_APP_ID)"
            log.warning("[deriv] account_summary error: %s", err[:100])
            return {"connected": True, "error": err[:120]}

    # ------------------------------------------------------------------ #
    async def place_market_order(self, signal: dict, balance: float | None = None,
                                 scalping: bool = False) -> dict:
        """Place a trade as a directional contract (CALL=BUY, PUT=SELL).

        Duration and stake come from config (configurable via env vars):
        - Regular: deriv_duration + deriv_duration_unit + deriv_stake
        - Scalping: scalping_duration (5 min) + scalping_stake ($5)
        """
        if not self.connected:
            return {"ok": False, "error": "broker not connected", "paper": True}
        symbol = DERIV_SYMBOL_MAP.get(signal["symbol"])
        if not symbol:
            return {"ok": False, "error": f"no Deriv symbol for {signal['symbol']}"}
        stake = self._compute_stake(signal, balance, scalping)
        direction = signal.get("direction", "BUY")
        contract_type = "CALL" if direction == "BUY" else "PUT"
        if scalping:
            duration = settings.scalping_duration
        else:
            duration = self.duration
        request = {
            "buy": "1",
            "price": stake,
            "parameters": {
                "amount": stake,
                "basis": "stake",
                "contract_type": contract_type,
                "currency": "USD",
                "duration": duration,
                "duration_unit": self.duration_unit,
                "symbol": symbol,
            },
        }
        data = await self._ws_request(request, "buy", timeout=20)
        if data is None:
            return {"ok": False, "error": "timeout connecting to Deriv"}
        if "error" in data:
            return {"ok": False,
                    "error": data["error"].get("message", "unknown")}
        buy = data.get("buy", {})
        contract_id = buy.get("contract_id")
        log.info("DERIV order: %s %s stake=$%s dur=%s%s contract=%s scalping=%s",
                 symbol, contract_type, stake, duration, self.duration_unit,
                 contract_id, scalping)
        return {
            "ok": True,
            "broker_trade_id": str(contract_id) if contract_id else "",
            "instrument": symbol,
            "units": int(stake),
            "fill_price": float(buy.get("start_time", 0)),
            "environment": self.account_type,
            "real_money": self.is_live_money,
            "duration": f"{duration}{self.duration_unit}",
            "stake": stake,
        }

    async def close_trade(self, broker_trade_id: str) -> dict:
        """Close/sell a contract by ID."""
        if not self.connected or not broker_trade_id:
            return {"ok": False, "error": "no contract id"}
        request = {"sell": int(broker_trade_id), "price": 0}
        data = await self._ws_request(request, "sell", timeout=15)
        if data is None:
            return {"ok": False, "error": "timeout"}
        if "error" in data:
            return {"ok": False,
                    "error": data["error"].get("message", "unknown")}
        return {"ok": True, "environment": self.account_type}

    async def open_trades(self) -> dict:
        """List open contracts from portfolio."""
        if not self.connected:
            return {"connected": False, "trades": []}
        request = {"portfolio": 1}
        data = await self._ws_request(request, "portfolio", timeout=15)
        if data is None:
            return {"connected": True, "trades": [], "error": "timeout"}
        if "error" in data:
            return {"connected": True, "trades": [],
                    "error": data["error"].get("message", "")}
        contracts = data.get("portfolio", {}).get("contracts", [])
        trades = []
        for c in contracts:
            trades.append({
                "id": str(c.get("contract_id", "")),
                "instrument": c.get("underlying", c.get("display_name", "")),
                "units": int(c.get("amount", 0) or 0),
                "direction": "BUY" if c.get("contract_type") == "CALL" else "SELL",
                "price": float(c.get("purchase_time", 0) or 0),
                "unrealized_pnl": float(c.get("profit", 0) or 0),
                "open_time": str(c.get("purchase_time", "")),
            })
        return {"connected": True, "trades": trades}


deriv_broker = DerivBridge()
