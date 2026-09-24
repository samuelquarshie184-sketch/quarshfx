"""
Authentication — user accounts, password hashing, session tokens.

Security design (honest notes):
  - Passwords are hashed with PBKDF2-HMAC-SHA256 (stdlib hashlib) + per-user
    random salt + 200k iterations. Never stored in plaintext.
  - Sessions are opaque random tokens (secrets.token_urlsafe, 32 bytes) kept
    in a `sessions` table. We do NOT use JWT because JWT revocation requires
    server-side state anyway; a DB-backed token is simpler and revocable.
  - Tokens are returned to the client and expected in an `Authorization:
    Bearer <token>` header on protected endpoints.
  - HTTPS is REQUIRED in production (we can't enforce it here, but any real
    deploy must terminate TLS before this layer, or tokens can be sniffed).
  - Rate limiting / lockout is NOT in v1 — add it before production launch.

There is always a built-in "demo" user (id='demo') so the existing single-user
dashboard keeps working without a login. Logged-in users get their own
isolated trade ledger, settings, and stats.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import threading
import time
from typing import Any

from .persistence import db

DEMO_USER_ID = "demo"
DEMO_USERNAME = "demo"
_TOKEN_TTL = 7 * 24 * 3600   # 7 days
_PBKDF2_ITERS = 200_000

_users_lock = threading.Lock()


# --------------------------------------------------------------------------- #
#  Schema (added on top of the existing persistence schema)
# --------------------------------------------------------------------------- #
USER_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    username      TEXT UNIQUE NOT NULL,
    email         TEXT,
    pw_hash       TEXT NOT NULL,
    pw_salt       TEXT NOT NULL,
    created       TEXT NOT NULL,
    is_demo       INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sessions (
    token     TEXT PRIMARY KEY,
    user_id   TEXT NOT NULL,
    created   REAL NOT NULL,
    expires   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
"""


def ensure_schema() -> None:
    """Add user tables + a user_id column to trades (idempotent migration).
    Also adds 'status' column for admin approval workflow."""
    if not db.ready:
        return
    with db._lock:
        db._conn.executescript(USER_SCHEMA)
        # migrate trades table: add user_id if missing (default = demo)
        cols = {r[1] for r in db._conn.execute("PRAGMA table_info(trades)").fetchall()}
        if "user_id" not in cols:
            db._conn.execute("ALTER TABLE trades ADD COLUMN user_id TEXT DEFAULT 'demo'")
        # migrate alarms table too
        acols = {r[1] for r in db._conn.execute("PRAGMA table_info(alarms)").fetchall()}
        if "user_id" not in acols:
            db._conn.execute("ALTER TABLE alarms ADD COLUMN user_id TEXT DEFAULT 'demo'")
        # migrate users table: add subscription tier (default = free)
        ucols = {r[1] for r in db._conn.execute("PRAGMA table_info(users)").fetchall()}
        if "tier" not in ucols:
            db._conn.execute("ALTER TABLE users ADD COLUMN tier TEXT DEFAULT 'free'")
            db._conn.execute("UPDATE users SET tier='free' WHERE tier IS NULL")
        # migrate users table: add status column for admin approval workflow
        # status: 'active' (approved), 'pending' (awaiting admin approval), 'rejected'
        if "status" not in ucols:
            db._conn.execute("ALTER TABLE users ADD COLUMN status TEXT DEFAULT 'active'")
            db._conn.execute("UPDATE users SET status='active' WHERE status IS NULL")
        # migrate users table: add request_id for tracking
        if "request_id" not in ucols:
            db._conn.execute("ALTER TABLE users ADD COLUMN request_id TEXT DEFAULT ''")
    # ensure the demo user exists
    _ensure_demo_user()
    # automatically set the platform owner to Elite tier (by owner email)
    _ensure_owner_tier()


def _ensure_owner_tier() -> None:
    """On startup, automatically set the platform owner to Elite tier.
    The owner is identified by their email matching settings.owner_emails
    (supports both quarshfx@gmail.com and Samuelquarshie184@gmail.com).
    A scammer registering a random account cannot match it. Runs on every
    startup so it survives redeploys."""
    try:
        from .config import get_settings
        owner_emails = {e.strip().lower() for e in (get_settings().owner_emails or "").split(",") if e.strip()}
        if not owner_emails:
            return
        with db._lock:
            rows = db._conn.execute(
                "SELECT id, username, email, tier FROM users WHERE LOWER(email) IN (%s)"
                % ",".join("?" * len(owner_emails)),
                tuple(owner_emails)).fetchall()
            for r in rows:
                if (r["tier"] or "free") != "elite":
                    db._conn.execute(
                        "UPDATE users SET tier='elite' WHERE id=?", (r["id"],))
                    log_info("OWNER auto-upgraded to Elite: %s (%s)", r["username"], r["id"])
    except Exception as exc:
        log_info("owner tier bootstrap skipped: %s", exc)


def _now() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
#  Password hashing
# --------------------------------------------------------------------------- #
def _hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                             salt.encode("utf-8"), _PBKDF2_ITERS)
    return dk.hex(), salt


def _verify_password(password: str, pw_hash: str, salt: str) -> bool:
    candidate, _ = _hash_password(password, salt)
    return hmac.compare_digest(candidate, pw_hash)


def _ensure_demo_user() -> None:
    """Create the shared demo user on first run (no password)."""
    with db._lock:
        row = db._conn.execute("SELECT id FROM users WHERE id=?", (DEMO_USER_ID,)).fetchone()
        if not row:
            h, s = _hash_password(secrets.token_hex(16))  # random unreachable pw
            db._conn.execute(
                "INSERT INTO users(id,username,email,pw_hash,pw_salt,created,is_demo) "
                "VALUES(?,?,?,?,?,?,1)",
                (DEMO_USER_ID, DEMO_USERNAME, "demo@quarshfx.local", h, s, _now()),
            )


# --------------------------------------------------------------------------- #
#  User CRUD
# --------------------------------------------------------------------------- #
def register(username: str, password: str, email: str = "") -> dict:
    """Create a new user. Returns {ok, user, token} or {ok:False, error}.
    
    ADMIN APPROVAL WORKFLOW:
      - Platform owner (by email) is auto-approved + Elite tier
      - All other registrations are 'pending' — admin must approve
      - Pending users cannot login until approved
    """
    username = (username or "").strip()
    if len(username) < 3:
        return {"ok": False, "error": "username must be at least 3 characters"}
    if len(password) < 6:
        return {"ok": False, "error": "password must be at least 6 characters"}
    user_id = "u_" + secrets.token_hex(8)
    request_id = "USR-" + secrets.token_hex(6).upper()
    pw_hash, salt = _hash_password(password)
    # The platform owner (by email) is automatically Elite on registration
    try:
        from .config import get_settings
        owner_emails = {e.strip().lower() for e in (get_settings().owner_emails or "").split(",") if e.strip()}
    except Exception:
        owner_emails = set()
    is_owner = bool(email and email.strip().lower() in owner_emails)
    tier = "elite" if is_owner else "free"
    # Owner is auto-approved. Others are pending admin approval.
    status = "active" if is_owner else "pending"
    with _users_lock:
        with db._lock:
            existing = db._conn.execute(
                "SELECT id FROM users WHERE username=?", (username,)).fetchone()
            if existing:
                return {"ok": False, "error": "username already taken"}
            db._conn.execute(
                "INSERT INTO users(id,username,email,pw_hash,pw_salt,created,is_demo,tier,status,request_id) "
                "VALUES(?,?,?,?,?,?,0,?,?,?)",
                (user_id, username, email, pw_hash, salt, _now(), tier, status, request_id),
            )
    log_info("registered user %s (%s) tier=%s status=%s request=%s", username, user_id, tier, status, request_id)
    
    # If owner, create session immediately (auto-approved)
    if is_owner:
        token = _create_session(user_id)
        return {"ok": True, "user": get_user(user_id), "token": token, "auto_approved": True}
    
    # Non-owner: send admin notification email + return pending message.
    # Login/registration alerts route to EMAIL_TO (quarshfx@gmail.com by default).
    try:
        from .config import get_settings
        _s = get_settings()
        admin_email = _s.email_to or "quarshfx@gmail.com"
        sender_email = _s.smtp_user or _s.email_from or "quarshfx@gmail.com"
        subject = f"🔔 New Registration Requires Approval: {username}"
        body = (
            f"A new user is requesting access to QUARSHFX Intelligence.\n\n"
            f"Name/Username: {username}\n"
            f"Email: {email or 'not provided'}\n"
            f"Request ID: {request_id}\n"
            f"Time: {_now()}\n\n"
            f"To approve: login to your dashboard -> Tools tab -> Registered Accounts -> click Approve.\n"
            f"To reject: click Reject in the same location."
        )
        import smtplib
        from email.mime.text import MIMEText
        if _s.smtp_user and _s.smtp_password:
            msg = MIMEText(body)
            msg["Subject"] = subject
            msg["From"] = sender_email
            msg["To"] = admin_email
            with smtplib.SMTP(_s.smtp_host, _s.smtp_port, timeout=15) as srv:
                srv.ehlo()
                srv.starttls()
                srv.ehlo()
                srv.login(_s.smtp_user, _s.smtp_password)
                srv.send_message(msg)
            log_info("📧 Admin notified of new registration: %s -> %s", username, admin_email)
        else:
            log_info("⚠ SMTP not configured — admin NOT notified of registration: %s", username)
    except Exception as exc:
        log_info("admin notification email failed: %s", exc)
    
    return {"ok": True, "user": {"username": username, "status": "pending"}, "token": None,
            "pending_approval": True, "message": "Your account has been submitted and is awaiting administrator approval. You will receive an email once approved."}


def login(username: str, password: str) -> dict:
    with db._lock:
        row = db._conn.execute(
            "SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not row:
        return {"ok": False, "error": "invalid username or password"}
    if row["is_demo"]:
        return {"ok": False, "error": "the demo account cannot be logged into"}
    if not _verify_password(password, row["pw_hash"], row["pw_salt"]):
        return {"ok": False, "error": "invalid username or password"}
    # ADMIN APPROVAL CHECK: pending/rejected users cannot login
    user_status = row["status"] if "status" in row.keys() else "active"
    if user_status == "pending":
        return {"ok": False, "error": "Your account is awaiting administrator approval. Please check your email."}
    if user_status == "rejected":
        return {"ok": False, "error": "Your account request has not been approved. Contact the administrator."}
    token = _create_session(row["id"])
    return {"ok": True, "user": dict(row), "token": token}


def get_user(user_id: str) -> dict | None:
    with db._lock:
        row = db._conn.execute(
            "SELECT id,username,email,created,is_demo,tier,status,request_id FROM users WHERE id=?",
            (user_id,)).fetchone()
    return dict(row) if row else None


def list_users() -> list[dict]:
    with db._lock:
        rows = db._conn.execute(
            "SELECT id,username,email,created,is_demo,tier,status,request_id FROM users ORDER BY created").fetchall()
    return [dict(r) for r in rows]


def list_pending_users() -> list[dict]:
    """Get all users awaiting admin approval."""
    with db._lock:
        rows = db._conn.execute(
            "SELECT id,username,email,created,request_id FROM users WHERE status='pending' ORDER BY created").fetchall()
    return [dict(r) for r in rows]


def approve_user(user_id: str) -> dict:
    """Admin approves a pending user. Activates their account."""
    with _users_lock:
        with db._lock:
            row = db._conn.execute(
                "SELECT id,username,email,request_id FROM users WHERE id=? AND status='pending'",
                (user_id,)).fetchone()
            if not row:
                return {"ok": False, "error": "user not found or not pending"}
            db._conn.execute(
                "UPDATE users SET status='active' WHERE id=?", (user_id,))
    log_info("ADMIN APPROVED user %s (%s)", row["username"], user_id)
    # Send approval email to the user
    try:
        from .notifier import send_email
        username = row["username"]
        body = (
            f"Welcome {username} to QUARSHFX Intelligence!\n\n"
            f"You have been successfully approved to login.\n\n"
            f"Your account is now active. Enjoy professional AI-powered forex, metals & "
            f"crypto signals, smart-money (SMC) analysis, A+/A grade trade setups, and more.\n\n"
            f"Login here: https://quarshfx-intelligence.onrender.com\n\n"
            f"Happy trading,\n"
            f"The QUARSHFX Intelligence Team"
        )
        if row["email"]:
            send_email(body, subject=f"Welcome {username} - your QUARSHFX account is approved!", to=row["email"])
            log_info("Approval welcome email sent to %s (%s)", username, row["email"])
    except Exception as exc:
        log_info("Approval email failed for %s: %s", row.get("username"), str(exc)[:60])
    return {"ok": True, "user": get_user(user_id)}


def reject_user(user_id: str) -> dict:
    """Admin rejects a pending user."""
    with _users_lock:
        with db._lock:
            row = db._conn.execute(
                "SELECT id,username,email FROM users WHERE id=? AND status='pending'",
                (user_id,)).fetchone()
            if not row:
                return {"ok": False, "error": "user not found or not pending"}
            db._conn.execute(
                "UPDATE users SET status='rejected' WHERE id=?", (user_id,))
    log_info("ADMIN REJECTED user %s (%s)", row["username"], user_id)
    # Send rejection email
    try:
        from .notifier import send_email
        body = (
            f"Your account request for QUARSHFX Intelligence has not been approved by the administrator.\n\n"
            f"If you believe this is an error, please contact support."
        )
        if row["email"]:
            send_email(body, subject="QUARSHFX account update")
    except Exception:
        pass
    return {"ok": True, "user": get_user(user_id)}




def get_user_by_username(username: str) -> dict | None:
    """Find user by username (for password reset)."""
    with db._lock:
        row = db._conn.execute(
            "SELECT id, username, email, created, is_demo, tier FROM users WHERE username=?",
            (username,)).fetchone()
    return dict(row) if row else None


def update_password(user_id: str, new_password: str) -> bool:
    """Update a user's password."""
    if len(new_password) < 6:
        return False
    pw_hash, salt = _hash_password(new_password)
    with _users_lock:
        with db._lock:
            db._conn.execute(
                "UPDATE users SET pw_hash=?, pw_salt=? WHERE id=?",
                (pw_hash, salt, user_id),
            )
    log_info("password updated for user %s", user_id)
    return True


def update_email(user_id: str, email: str) -> dict:
    """Update a user's email. If the email matches the platform owner's email,
    the user is automatically upgraded to Elite tier (admin claim)."""
    email = (email or "").strip().lower()
    try:
        from .config import get_settings
        owner_emails = {e.strip().lower() for e in (get_settings().owner_emails or "").split(",") if e.strip()}
    except Exception:
        owner_emails = set()
    is_owner = bool(email and email in owner_emails)
    with _users_lock:
        with db._lock:
            row = db._conn.execute(
                "SELECT id, username, tier FROM users WHERE id=?", (user_id,)).fetchone()
            if not row:
                return {"ok": False, "error": "user not found"}
            new_tier = "elite" if is_owner else (row["tier"] or "free")
            db._conn.execute(
                "UPDATE users SET email=?, tier=? WHERE id=?",
                (email, new_tier, user_id),
            )
    if is_owner:
        log_info("OWNER claimed Elite via email: %s (%s)", row["username"], user_id)
    return {"ok": True, "user": get_user(user_id), "owner_claimed": is_owner}

# --------------------------------------------------------------------------- #
#  Sessions / tokens
# --------------------------------------------------------------------------- #
def _create_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with db._lock:
        db._conn.execute(
            "INSERT INTO sessions(token,user_id,created,expires) VALUES(?,?,?,?)",
            (token, user_id, now, now + _TOKEN_TTL))
    return token


def verify_token(token: str | None) -> dict | None:
    """Validate a bearer token. Returns the user dict or None."""
    if not token:
        return get_user(DEMO_USER_ID)   # anonymous -> demo user
    token = token.removeprefix("Bearer ").strip()
    with db._lock:
        row = db._conn.execute(
            "SELECT user_id, expires FROM sessions WHERE token=?", (token,)).fetchone()
    if not row:
        return None
    if time.time() > row["expires"]:
        revoke_token(token)
        return None
    return get_user(row["user_id"])


def revoke_token(token: str) -> None:
    with db._lock:
        db._conn.execute("DELETE FROM sessions WHERE token=?", (token,))


def logout(token: str | None) -> bool:
    if not token:
        return False
    token = token.removeprefix("Bearer ").strip()
    revoke_token(token)
    return True


def user_count() -> int:
    with db._lock:
        return db._conn.execute(
            "SELECT COUNT(*) AS n FROM users WHERE is_demo=0").fetchone()["n"]


def set_tier(user_id: str, tier: str) -> bool:
    """Set a user's subscription tier: 'free' | 'pro' | 'elite'."""
    tier = (tier or "free").strip().lower()
    if tier not in ("free", "pro", "elite"):
        return False
    with _users_lock:
        with db._lock:
            cur = db._conn.execute(
                "UPDATE users SET tier=? WHERE id=?", (tier, user_id))
    log_info("tier set to %s for user %s", tier, user_id)
    return cur.rowcount > 0


def log_info(msg: str, *args) -> None:
    import logging
    logging.getLogger("quarshfx.auth").info(msg, *args)
