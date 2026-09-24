"""Auth API routes (Phase 6) — isolated as a FastAPI APIRouter."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from core.config import get_settings, subscription_plans
from core.payments import configured as payments_configured

settings = get_settings()
router = APIRouter(prefix="/api/auth", tags=["auth"])


def bearer_token(request: Request) -> str | None:
    return request.headers.get("authorization") or request.headers.get("Authorization")


def current_user(request: Request) -> dict | None:
    """Resolve the user from the bearer token (falls back to demo)."""
    from core import auth
    return auth.verify_token(bearer_token(request))


@router.post("/register")
async def api_register(request: Request):
    from core import auth
    body = await request.json()
    res = auth.register(body.get("username", ""), body.get("password", ""), body.get("email", ""))
    if not res.get("ok"):
        raise HTTPException(400, res.get("error", "registration failed"))
    # If pending approval, return 200 with the pending message (not an error)
    if res.get("pending_approval"):
        return {"ok": True, "pending_approval": True, "message": res.get("message", "Awaiting admin approval")}
    return res


@router.post("/login")
async def api_login(request: Request):
    from core import auth
    body = await request.json()
    res = auth.login(body.get("username", ""), body.get("password", ""))
    if not res.get("ok"):
        # Return 401 for wrong creds, 403 for pending/rejected
        error = res.get("error", "login failed")
        if "awaiting" in error.lower() or "not been approved" in error.lower():
            raise HTTPException(403, error)
        raise HTTPException(401, error)
    return res


@router.post("/logout")
async def api_logout(request: Request):
    from core import auth
    auth.logout(bearer_token(request))
    return {"ok": True}


@router.get("/me")
async def api_me(request: Request):
    from core import auth
    user = auth.verify_token(bearer_token(request))
    if not user:
        raise HTTPException(401, "invalid or expired token")
    return {"user": user}


@router.get("/status")
async def api_auth_status(request: Request):
    """Report whether the current request is authenticated (or demo)."""
    from core import auth
    user = auth.verify_token(bearer_token(request))
    return {"authenticated": bool(user and not user.get("is_demo")),
            "user": user, "registered_users": auth.user_count(),
            "pending_approvals": len(auth.list_pending_users())}


@router.get("/pending")
async def api_pending_users(request: Request):
    """ADMIN ONLY: list users awaiting approval."""
    from core import auth
    user = auth.verify_token(bearer_token(request))
    if not user or not _is_owner(user):
        raise HTTPException(403, "admin only")
    return {"pending": auth.list_pending_users()}


@router.post("/approve/{user_id}")
async def api_approve_user(user_id: str, request: Request):
    """ADMIN ONLY: approve a pending user registration."""
    from core import auth
    caller = auth.verify_token(bearer_token(request))
    if not caller or not _is_owner(caller):
        raise HTTPException(403, "admin only")
    res = auth.approve_user(user_id)
    if not res.get("ok"):
        raise HTTPException(400, res.get("error", "approval failed"))
    return res


@router.post("/reject/{user_id}")
async def api_reject_user(user_id: str, request: Request):
    """ADMIN ONLY: reject a pending user registration."""
    from core import auth
    caller = auth.verify_token(bearer_token(request))
    if not caller or not _is_owner(caller):
        raise HTTPException(403, "admin only")
    res = auth.reject_user(user_id)
    if not res.get("ok"):
        raise HTTPException(400, res.get("error", "rejection failed"))
    return res


@router.post("/reset-password")
async def api_reset_password(request: Request):
    """Reset password using username + new password (simplified for demo)."""
    from core import auth
    body = await request.json()
    username = body.get("username", "").strip()
    new_password = body.get("new_password", "")

    if not username or not new_password:
        raise HTTPException(400, "Username and new password required")
    if len(new_password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")

    # Verify user exists
    user = auth.get_user_by_username(username)
    if not user:
        raise HTTPException(404, "User not found")

    # Update password
    ok = auth.update_password(user["id"], new_password)
    if ok:
        return {"ok": True, "message": "Password updated successfully"}
    raise HTTPException(500, "Failed to update password")


@router.post("/update-email")
async def api_update_email(request: Request):
    """Set the logged-in user's email. If it matches the owner email, the user
    is automatically upgraded to Elite (this is how the admin claims their tier)."""
    from core import auth
    body = await request.json()
    email = (body.get("email") or "").strip()
    if not email or "@" not in email:
        raise HTTPException(400, "A valid email is required")
    user = auth.verify_token(bearer_token(request))
    if not user or user.get("is_demo"):
        raise HTTPException(401, "Please log in first")
    res = auth.update_email(user["id"], email)
    if not res.get("ok"):
        raise HTTPException(404, res.get("error", "failed"))
    return res


# --------------------------------------------------------------------------- #
#  Subscription tier + pricing (single source of truth = config.subscription_plans)
# --------------------------------------------------------------------------- #
def _is_owner(user) -> bool:
    """Only the platform owner can manually activate subscribers (e.g. when they
    pay via mobile money / bank transfer directly). Everyone else MUST pay via
    Paystack. This stops a scammer from just calling /upgrade on themselves."""
    if not user or user.get("is_demo"):
        return False
    email = (user.get("email") or "").strip().lower()
    owner_emails = {e.strip().lower() for e in (settings.owner_emails or "").split(",") if e.strip()}
    return email in owner_emails


PLANS = subscription_plans()


@router.get("/plans")
async def api_plans():
    """Public pricing plans (shown on landing page + dashboard)."""
    return {"plans": PLANS, "paystack_configured": payments_configured(),
            "currency": settings.plan_currency}


@router.post("/upgrade")
async def api_upgrade(request: Request):
    """OWNER-ONLY manual tier activation. Used when a subscriber pays directly
    (MoMo/cash/bank) and the owner activates them. Self-service payments go
    through /api/payments/initialize instead."""
    from core import auth
    body = await request.json()
    tier = body.get("tier", "free")
    username = (body.get("username") or "").strip()
    caller = auth.verify_token(bearer_token(request))
    if not caller:
        raise HTTPException(401, "login required")
    if not _is_owner(caller):
        raise HTTPException(403, "Only the owner can manually activate plans. Use Pay to subscribe.")
    if tier not in PLANS:
        raise HTTPException(400, f"unknown plan: {tier}")
    # owner can activate ANY user by username (default: themselves)
    if username:
        target = auth.get_user_by_username(username)
        if not target:
            raise HTTPException(404, f"user '{username}' not found")
        target_id = target["id"]
    else:
        target_id = caller["id"]
    ok = auth.set_tier(target_id, tier)
    if not ok:
        raise HTTPException(404, "user not found")
    auth.log_info("MANUAL tier set: %s -> %s by owner %s", target_id, tier, caller["id"])
    return {"ok": True, "tier": tier, "user": auth.get_user(target_id)}
