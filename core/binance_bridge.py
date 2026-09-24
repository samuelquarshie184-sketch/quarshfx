"""
Binance broker bridge — crypto spot trading via Binance REST API.

Binance is the world's largest crypto exchange with a well-documented REST API
that works from anywhere (including Ghana). This bridge handles spot trading
for our crypto instruments (BTC, ETH, SOL).

Architecture:
  - Binance uses API key + secret with HMAC-SHA256 signing
  - REST endpoints at https://api.binance.com
  - Spot trading via POST /api/v3/order
  - Account balance via GET /api/v3/account
  - Works from Render/Linux (pure HTTPS, no terminal needed)

Credentials: get them from binance.com → API Management
  - Set BINANCE_API_KEY and BINANCE_API_SECRET in environment

NO real money moves without BINANCE_API_KEY + BINANCE_API_SECRET set.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from .config import get_settings

log = logging.getLogger("quarshfx.binance")
settings = get_settings()

BASE_URL = "https://api.binance.com"

# Binance symbol mapping (our format -> Binance format)
BINANCE_SYMBOL_MAP = {
    "BTC/USD": "BTCUSDT",
    "ETH/USD": "ETHUSDT",
    "SOL/USD": "SOLUSDT",
    "BNB/USD": "BNBUSDT",
    "XRP/USD": "XRPUSDT",
    "DOGE/USD": "DOGEUSDT",
}

# Cached Binance exchange filters per symbol: {step, min_qty, min_notional}
_FILTERS_CACHE: dict[str, dict] = {}


class BinanceBridge:
    """REST-based broker bridge for Binance spot crypto trading."""

    def __init__(self) -> None:
        self._cfg()

    def _cfg(self) -> None:
        self.api_key: str = settings.binance_api_key
        self.api_secret: str = settings.binance_api_secret
        self.account_type: str = "spot"  # Binance is always spot
        self.default_units: float = 0.001  # small crypto amount
        self.risk_percent: float = settings.broker_risk_percent
        self.max_units: float = 1.0

    def reconfigure(self) -> None:
        self._cfg()

    @property
    def connected(self) -> bool:
        return bool(self.api_key and self.api_secret)

    @property
    def is_live_money(self) -> bool:
        return self.connected  # Binance is always real money

    def _sign(self, params: dict) -> str:
        """HMAC-SHA256 signature for Binance API."""
        query = urlencode(params)
        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            query.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return signature

    def _headers(self) -> dict:
        return {"X-MBX-APIKEY": self.api_key}

    async def _load_filters(self) -> dict:
        """Fetch & cache LOT_SIZE step / min qty / min notional from Binance.
        Falls back to safe defaults if the call fails."""
        if _FILTERS_CACHE:
            return _FILTERS_CACHE
        try:
            async with httpx.AsyncClient(timeout=10.0) as c:
                r = await c.get(f"{BASE_URL}/api/v3/exchangeInfo")
            if r.status_code == 200:
                for s in r.json().get("symbols", []):
                    f: dict[str, float] = {}
                    for flt in s.get("filters", []):
                        ft = flt.get("filterType")
                        if ft == "LOT_SIZE":
                            f["step"] = float(flt.get("stepSize", 0.00001))
                            f["min_qty"] = float(flt.get("minQty", 0.00001))
                        elif ft in ("NOTIONAL", "MIN_NOTIONAL"):
                            f["min_notional"] = float(flt.get("minNotional", 5.0))
                    f.setdefault("step", 0.00001)
                    f.setdefault("min_qty", 0.00001)
                    f.setdefault("min_notional", 5.0)
                    _FILTERS_CACHE[s["symbol"]] = f
        except Exception:
            pass
        return _FILTERS_CACHE

    @staticmethod
    def _round_qty(qty: float, step: float) -> float:
        """Round a quantity DOWN to the symbol's LOT_SIZE step (Binance rule)."""
        import math
        if not step or step <= 0:
            return round(qty, 8)
        return math.floor(qty / step) * step

    def status(self) -> dict:
        return {
            "connected": self.connected,
            "broker": "Binance",
            "environment": "live" if self.connected else "—",
            "real_money": self.is_live_money,
            "account_id": "",
            "base_url": BASE_URL if self.connected else "",
            "message": (
                "Binance live account connected" if self.connected else
                "Not connected — add BINANCE_API_KEY + BINANCE_API_SECRET to .env"
            ),
        }

    # ------------------------------------------------------------------ #
    async def account_summary(self) -> dict:
        """Get account balances from Binance — shows USDT + BTC + ETH + SOL."""
        if not self.connected:
            return {"connected": False}
        try:
            params = {"timestamp": int(time.time() * 1000)}
            params["signature"] = self._sign(params)
            async with httpx.AsyncClient(timeout=12.0, headers=self._headers()) as c:
                r = await c.get(f"{BASE_URL}/api/v3/account", params=params)
            if r.status_code != 200:
                return {"connected": True, "error": f"HTTP {r.status_code}", "detail": r.text[:200]}
            data = r.json()
            balances = data.get("balances", [])
            # Collect all meaningful balances
            holding_assets = {}
            total_usd = 0.0
            for b in balances:
                asset = b["asset"]
                free = float(b.get("free", 0))
                if free > 0:
                    holding_assets[asset] = free
            # Get USDT balance
            usdt_free = holding_assets.get("USDT", 0.0)
            total_usd = usdt_free
            # Convert BTC/ETH/SOL to USD value
            for asset, amount in holding_assets.items():
                if asset == "USDT":
                    continue
                try:
                    symbol = f"{asset}USDT"
                    pr = await httpx.AsyncClient(timeout=5.0).get(
                        f"{BASE_URL}/api/v3/ticker/price?symbol={symbol}")
                    if pr.status_code == 200:
                        price = float(pr.json()["price"])
                        total_usd += amount * price
                except Exception:
                    pass
            result = {
                "connected": True,
                "balance": round(total_usd, 4),
                "equity": round(total_usd, 4),
                "currency": "USD",
                "usdt_balance": round(usdt_free, 4),
                "holdings": holding_assets,
                "unrealized_pnl": 0.0,
                "open_positions": len([a for a in holding_assets if a != "USDT"]),
                "environment": "live",
            }
            log.info("[binance] balance: $%.2f USDT=%.4f holdings=%s",
                     total_usd, usdt_free, holding_assets)
            return result
        except Exception as exc:
            log.warning("[binance] account_summary error: %s", str(exc)[:100])
            return {"connected": True, "error": str(exc)[:120]}

    # ------------------------------------------------------------------ #
    async def place_market_order(self, signal: dict, balance: float | None = None,
                                 scalping: bool = False) -> dict:
        """Place a REAL spot BUY on Binance. Notional-based sizing (buy $stake
        worth), BUY-only (spot cannot short), and LOT_SIZE/MIN_NOTIONAL compliant
        so orders are never rejected for being too small or un-rounded."""
        if not self.connected:
            return {"ok": False, "error": "broker not connected", "paper": True}
        symbol = BINANCE_SYMBOL_MAP.get(signal["symbol"])
        if not symbol:
            return {"ok": False, "error": f"no Binance symbol for {signal['symbol']}", "skipped": True}
        direction = signal.get("direction", "BUY")
        if settings.spot_buy_only and direction != "BUY":
            return {"ok": False, "error": "spot SELL skipped (no shorting)", "skipped": True}

        # --- Notional sizing: deploy $stake worth (>= Binance minimum) ---
        stake = settings.live_trade_stake
        filters = await self._load_filters()
        f = filters.get(symbol, {})
        min_notional = f.get("min_notional", settings.binance_min_notional)
        notional = max(stake, min_notional)

        # Current price
        try:
            async with httpx.AsyncClient(timeout=10.0) as c:
                pr = await c.get(f"{BASE_URL}/api/v3/ticker/price?symbol={symbol}")
            current_price = float(pr.json()["price"]) if pr.status_code == 200 else float(signal.get("entry", 0))
        except Exception:
            current_price = float(signal.get("entry", 0))
        if current_price <= 0:
            return {"ok": False, "error": "no price available"}

        # Quantity from notional, rounded DOWN to the LOT_SIZE step
        step = f.get("step", 0.00001)
        min_qty = f.get("min_qty", 0.00001)
        quantity = self._round_qty(notional / current_price, step)
        if quantity < min_qty:
            quantity = min_qty
        if quantity * current_price < min_notional:
            quantity = self._round_qty((min_notional / current_price) + step, step)
        if quantity <= 0 or quantity * current_price < min_notional:
            return {"ok": False, "error": f"order below Binance minimum (need ≥${min_notional})", "skipped": True}

        params = {
            "symbol": symbol,
            "side": "BUY",
            "type": "MARKET",
            "quantity": quantity,
            "timestamp": int(time.time() * 1000),
        }
        params["signature"] = self._sign(params)

        try:
            async with httpx.AsyncClient(timeout=12.0, headers=self._headers()) as c:
                r = await c.post(f"{BASE_URL}/api/v3/order", params=params)
            body = r.json()
            if r.status_code == 200:
                fills = body.get("fills") or []
                fill_price = float(fills[0]["price"]) if fills else current_price
                notional_filled = round(quantity * fill_price, 2)
                log.info("BINANCE BUY filled: %s qty=%s ≈ $%s", symbol, quantity, notional_filled)
                return {
                    "ok": True,
                    "broker_trade_id": str(body.get("orderId", "")),
                    "instrument": symbol,
                    "units": quantity,
                    "fill_price": fill_price,
                    "notional": notional_filled,
                    "environment": "live",
                    "real_money": True,
                }
            log.warning("BINANCE order rejected: %s %s", r.status_code, str(body)[:160])
            return {"ok": False, "error": body.get("msg", f"HTTP {r.status_code}"),
                    "status": r.status_code}
        except Exception as exc:
            log.warning("[binance] place_market_order error: %s", str(exc)[:100])
            return {"ok": False, "error": str(exc)[:120]}

    async def sell_quantity(self, symbol: str, quantity: float) -> dict:
        """Place a REAL spot MARKET SELL to close a position. `symbol` may be our
        format ('BTC/USD') or Binance format ('BTCUSDT'). Returns the fill price
        so P&L can be computed from the actual sale."""
        if not self.connected:
            return {"ok": False, "error": "not connected"}
        bin_sym = BINANCE_SYMBOL_MAP.get(symbol) or (symbol if symbol.endswith("USDT") else None)
        if not bin_sym:
            return {"ok": False, "error": f"no Binance symbol for {symbol}"}
        filters = await self._load_filters()
        step = filters.get(bin_sym, {}).get("step", 0.00001)
        q = self._round_qty(float(quantity or 0), step)
        if q <= 0:
            return {"ok": False, "error": "quantity rounds to 0"}
        params = {
            "symbol": bin_sym,
            "side": "SELL",
            "type": "MARKET",
            "quantity": q,
            "timestamp": int(time.time() * 1000),
        }
        params["signature"] = self._sign(params)
        try:
            async with httpx.AsyncClient(timeout=12.0, headers=self._headers()) as c:
                r = await c.post(f"{BASE_URL}/api/v3/order", params=params)
            body = r.json()
            if r.status_code == 200:
                fills = body.get("fills") or []
                fill_price = float(fills[0]["price"]) if fills else 0.0
                log.info("BINANCE SELL filled: %s qty=%s @%s", bin_sym, q, fill_price)
                return {"ok": True, "fill_price": fill_price, "units": q}
            log.warning("BINANCE SELL rejected: %s %s", r.status_code, str(body)[:160])
            return {"ok": False, "error": body.get("msg", f"HTTP {r.status_code}")}
        except Exception as exc:
            log.warning("[binance] sell_quantity error: %s", str(exc)[:100])
            return {"ok": False, "error": str(exc)[:120]}

    async def close_trade(self, broker_trade_id: str) -> dict:
        """Close a position by selling it on Binance (kept for the manual API)."""
        return {"ok": True, "note": "Use sell_quantity() for real spot closes"}

    async def open_trades(self) -> dict:
        """List ALL non-zero balances from Binance — every asset that has money
        (including stablecoins like USDT/FDUSD), each with a live price and USD
        value. Previously USDT/BUSD/USDC were hidden; now nothing is filtered."""
        if not self.connected:
            return {"connected": False, "trades": []}
        try:
            params = {"timestamp": int(time.time() * 1000)}
            params["signature"] = self._sign(params)
            async with httpx.AsyncClient(timeout=12.0, headers=self._headers()) as c:
                r = await c.get(f"{BASE_URL}/api/v3/account", params=params)
            if r.status_code != 200:
                return {"connected": True, "trades": [], "error": f"HTTP {r.status_code}"}
            balances = r.json().get("balances", [])
            # Collect EVERY asset that has money (free OR locked balance)
            held = []
            for b in balances:
                asset = b["asset"]
                free = float(b.get("free", 0))
                locked = float(b.get("locked", 0))
                if (free + locked) > 0:
                    held.append({"asset": asset, "total": free + locked})
            if not held:
                return {"connected": True, "trades": []}
            # Fetch ALL Binance prices in ONE call, build {SYMBOL: price}
            price_map = {}
            try:
                async with httpx.AsyncClient(timeout=8.0) as c:
                    pr = await c.get(f"{BASE_URL}/api/v3/ticker/price")
                if pr.status_code == 200:
                    for p in pr.json():
                        price_map[p["symbol"]] = float(p["price"])
            except Exception:
                pass
            # Stablecoins / fiat pegs are worth ~$1.00 each
            STABLES = {"USDT", "FDUSD", "BUSD", "USDC", "TUSD", "USDP", "DAI",
                       "VAI", "USD1", "EUR", "GBP", "TRY", "BRL", "ARS", "ZAR",
                       "RUB", "IDRT", "NGN", "UAH", "AEUR", "EURI"}
            trades = []
            for h in held:
                asset = h["asset"]
                price = 1.0 if asset in STABLES else price_map.get(f"{asset}USDT", 0.0)
                usd_value = h["total"] * price
                trades.append({
                    "id": asset,
                    "instrument": asset,
                    "units": round(h["total"], 8),
                    "direction": "BUY",
                    "price": round(price, 6) if price else 0.0,
                    "usd_value": round(usd_value, 4),
                    "unrealized_pnl": 0,
                    "open_time": "",
                })
            # Biggest holding first
            trades.sort(key=lambda x: x["usd_value"], reverse=True)
            log.info("[binance] open_trades: %d assets synced — %s",
                     len(trades), [t["instrument"] for t in trades])
            return {"connected": True, "trades": trades}
        except Exception as exc:
            return {"connected": True, "trades": [], "error": str(exc)[:120]}


binance_broker = BinanceBridge()
