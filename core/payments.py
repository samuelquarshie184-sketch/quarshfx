"""
Paystack payment integration — real HTTPS calls to api.paystack.co.

Paystack is the leading African payment gateway and works in Ghana (GHS/USD).
It supports cards, mobile money and bank transfers.

Flow:
  1. User clicks "Pay" on a plan  ->  we call /transaction/initialize
     with the SERVER-RESOLVED amount (NEVER trust a client amount).
  2. Paystack returns an authorization_url  ->  we redirect the user there.
  3. User pays  ->  Paystack redirects browser to our callback_url AND
     posts a webhook to /api/payments/webhook.
  4. We verify the webhook signature (HMAC-SHA512), then RE-VERIFY the
     transaction via /transaction/verify (defence in depth — never trust
     the redirect alone).
  5. On confirmed success we upgrade the user's tier and record the payment.

Security:
  - Amount is always resolved server-side from the plan config.
  - Webhook is signature-checked.
  - Every webhook success is re-verified via the API.
  - References are recorded so a replayed webhook can't double-activate.
  - Keys come from env vars; when blank the module reports 'not configured'
    and the app keeps working (manual activation fallback).

NO real money is ever moved without PAYSTACK_SECRET_KEY being set AND a user
successfully completing checkout on Paystack's hosted page.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from typing import Any

import httpx

from .config import get_settings, subscription_plans

log = logging.getLogger("quarshfx.pay")
settings = get_settings()

BASE = "https://api.paystack.co"
_http: httpx.AsyncClient | None = None


async def _client() -> httpx.AsyncClient:
    global _http
    if _http is None or _http.is_closed:
        _http = httpx.AsyncClient(
            timeout=15.0,
            headers={
                "Authorization": f"Bearer {settings.paystack_secret_key}",
                "Content-Type": "application/json",
            },
        )
    return _http


@property
def ready() -> bool:  # type: ignore[misc]
    """True when Paystack secret key is configured."""
    return bool(settings.paystack_secret_key)


def configured() -> bool:
    return bool(settings.paystack_secret_key)


def _amount_smallest_unit(tier: str) -> int:
    """Paystack wants the amount in the smallest currency unit (cents for USD,
    pesewas for GHS, kobo for NGN). price is in whole units -> *100."""
    plan = subscription_plans().get(tier)
    if not plan:
        raise ValueError(f"unknown tier {tier}")
    return int(plan["price"] * 100)


def new_reference(user_id: str, tier: str) -> str:
    """Unique, unguessable transaction reference (stored + checked for replays)."""
    return "QX-" + tier.upper() + "-" + secrets.token_hex(8) + "-" + user_id[-4:]


async def initialize(tier: str, email: str, user_id: str) -> dict[str, Any]:
    """Start a checkout. Returns {ok, authorization_url, reference} or {ok:False}."""
    if not configured():
        return {"ok": False, "error": "payments_not_configured",
                "detail": "Paystack not configured yet. Contact the owner to activate manually."}
    if tier not in subscription_plans():
        return {"ok": False, "error": "invalid_tier"}
    amount = _amount_smallest_unit(tier)
    reference = new_reference(user_id, tier)
    callback = settings.paystack_callback_url or None
    payload: dict[str, Any] = {
        "email": email,
        "amount": amount,
        "currency": settings.paystack_currency,
        "reference": reference,
        "metadata": {"user_id": user_id, "tier": tier, "source": "quarshfx"},
        "channels": ["card", "mobile_money", "bank_transfer", "ussd"],
    }
    if callback:
        payload["callback_url"] = callback
    try:
        client = await _client()
        r = await client.post(f"{BASE}/transaction/initialize", json=payload)
        data = r.json()
        if r.status_code == 200 and data.get("status"):
            url = data["data"]["authorization_url"]
            log.info("PAYMENT initialized: %s tier=%s amount=%s ref=%s",
                     email, tier, amount, reference)
            return {"ok": True, "authorization_url": url, "reference": reference}
        log.warning("Paystack initialize failed: %s %s", r.status_code, str(data)[:160])
        return {"ok": False, "error": data.get("message", f"HTTP {r.status_code}")}
    except Exception as exc:
        log.error("Paystack initialize error: %s", exc)
        return {"ok": False, "error": str(exc)[:120]}


async def verify(reference: str) -> dict[str, Any]:
    """Re-verify a transaction via the Paystack API. Returns a normalized dict."""
    if not configured():
        return {"ok": False, "error": "payments_not_configured"}
    if not reference:
        return {"ok": False, "error": "missing_reference"}
    try:
        client = await _client()
        r = await client.get(f"{BASE}/transaction/verify/{reference}")
        data = r.json()
        if r.status_code == 200 and data.get("status"):
            d = data["data"]
            return {
                "ok": True,
                "status": d.get("status"),               # "success"
                "amount": d.get("amount"),
                "currency": d.get("currency"),
                "reference": d.get("reference"),
                "email": d.get("customer", {}).get("email"),
                "paid": d.get("status") == "success",
                "tier": d.get("metadata", {}).get("tier"),
                "user_id": d.get("metadata", {}).get("user_id"),
            }
        return {"ok": False, "error": data.get("message", f"HTTP {r.status_code}")}
    except Exception as exc:
        log.error("Paystack verify error: %s", exc)
        return {"ok": False, "error": str(exc)[:120]}


def verify_webhook(signature_header: str | None, body_bytes: bytes) -> bool:
    """Verify a Paystack webhook: HMAC-SHA512 of the raw body with the secret key."""
    if not configured() or not signature_header:
        return False
    computed = hmac.new(
        settings.paystack_secret_key.encode("utf-8"),
        body_bytes,
        hashlib.sha512,
    ).hexdigest()
    return hmac.compare_digest(computed, signature_header)
