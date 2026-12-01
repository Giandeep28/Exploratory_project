import hashlib
import hmac
import logging
import re
import secrets
import smtplib
import ssl
import time
from collections import defaultdict
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import parseaddr
from threading import Lock

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (
    clear_session_cookie,
    hash_password,
    issue_token,
    require_admin,
    require_auth,
    set_session_cookie,
    ttl_minutes_for,
    verify_password,
)
from app.config import settings
from app.db import get_db
from app.models import PasswordResetChallenge, User
from app.time_utils import utc_now

router = APIRouter(tags=["authentication"])
logger = logging.getLogger(__name__)
RESET_CODE_TTL = timedelta(minutes=10)
RESET_RESEND_COOLDOWN = timedelta(seconds=60)
RESET_SEND_WINDOW = timedelta(hours=1)
RESET_MAX_SENDS_PER_WINDOW = 3
RESET_MAX_ATTEMPTS = 5
RESET_REQUEST_MESSAGE = (
    "If this is the active administrator account, a reset code was sent to the configured recovery email. "
    "If no email arrives, check the spam folder and mail setup or try again later."
)


# ---- In-memory login rate limiting ----
_login_failures: dict[tuple[str, str], list[float]] = defaultdict(list)
_login_lock = Lock()
_LOGIN_WINDOW = 900   # 15 minutes
_LOGIN_MAX_FAILURES = 5
_MAX_TRACKED_KEYS = 5000


def _client_key(request: Request, username: str) -> tuple[str, str]:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    ip = forwarded or request.headers.get("x-real-ip", "").strip() or (request.client.host if request.client else "unknown")
    return (ip, username.casefold())


def _check_login_rate(key: tuple[str, str]) -> None:
    now = time.monotonic()
    with _login_lock:
        if len(_login_failures) > _MAX_TRACKED_KEYS:
            stale = [k for k, ts in _login_failures.items() if not ts or now - ts[-1] >= _LOGIN_WINDOW]
            for k in stale:
                del _login_failures[k]
        window = [t for t in _login_failures.get(key, []) if now - t < _LOGIN_WINDOW]
        if window:
            _login_failures[key] = window
        else:
            _login_failures.pop(key, None)
        if len(window) >= _LOGIN_MAX_FAILURES:
            raise HTTPException(429, "Too many failed login attempts. Try again later.")


def _record_login_failure(key: tuple[str, str]) -> None:
    with _login_lock:
        _login_failures[key].append(time.monotonic())


def _clear_login_failures(key: tuple[str, str]) -> None:
    with _login_lock:
        _login_failures.pop(key, None)


class LoginInput(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)
    remember_me: bool = True


class SetupInput(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=12, max_length=256)
    setup_key: str = Field(default="", max_length=256)
    registration_key: str = Field(default="", max_length=256)


class AdminCredentials(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    username: str | None = Field(default=None, min_length=1, max_length=100)
    new_password: str | None = Field(default=None, min_length=12, max_length=256)


class SelfPasswordUpdate(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class NewUser(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=12, max_length=256)
    role: Literal["user", "cashier", "pharmacist", "admin"] = "pharmacist"
    email: str | None = Field(default=None, max_length=180)


class UserUpdateInput(BaseModel):
    is_active: bool | None = None
    role: Literal["user", "cashier", "pharmacist", "admin"] | None = None
    email: str | None = Field(default=None, max_length=180)
    new_password: str | None = Field(default=None, min_length=12, max_length=256)


class ForgotPasswordInput(BaseModel):
    username: str = Field(min_length=1, max_length=100)


class ResetPasswordInput(ForgotPasswordInput):
    code: str = Field(pattern=r"^\d{6}$")
    new_password: str = Field(min_length=12, max_length=256)


def _utc_now() -> datetime:
    return utc_now()


def _reset_code_hash(user_id: int, code: str) -> str:
    message = f"password-reset:{user_id}:{code}".encode("utf-8")
    return hmac.new(settings.token_secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _valid_email(value: str) -> bool:
    normalized = value.strip()
    return bool(normalized and parseaddr(normalized)[1] == normalized and
                re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", normalized))


def _reset_email_is_configured() -> bool:
    tls_enabled = settings.smtp_use_ssl or settings.smtp_starttls
    return bool(
        _valid_email(settings.smtp_from_email) and
        settings.smtp_host.strip() and settings.smtp_port > 0 and
        settings.smtp_username.strip() and settings.smtp_password and tls_enabled
    )


def _recovery_email_for_user(user: User) -> str | None:
    if user.email and _valid_email(user.email):
        return user.email.strip()
    if user.role == "admin" and _valid_email(settings.password_reset_email):
        return settings.password_reset_email.strip()
    return None


def _send_reset_email(recipient: str, code: str) -> None:
    message = EmailMessage()
    message["Subject"] = "Shayam Medical Store password reset"
    message["From"] = settings.smtp_from_email.strip()
    message["To"] = recipient
    message.set_content(
        f"Your Shayam Medical Store password reset code is {code}.\n\n"
        "It expires in 10 minutes and can only be used once. Do not share this code.\n"
        "If you did not request this reset, you can ignore this email."
    )

    context = ssl.create_default_context()
    if settings.smtp_use_ssl:
        server = smtplib.SMTP_SSL(settings.smtp_host.strip(), settings.smtp_port, timeout=15, context=context)
    else:
        server = smtplib.SMTP(settings.smtp_host.strip(), settings.smtp_port, timeout=15)
    try:
        server.ehlo()
        if settings.smtp_starttls and not settings.smtp_use_ssl:
            server.starttls(context=context)
            server.ehlo()
        server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)
    finally:
        try:
            server.quit()
        except Exception:
            server.close()


def _issue_session(response: Response, user: User, remember_me: bool = True) -> dict:
    ttl_minutes = ttl_minutes_for(remember_me)
    ttl_seconds = ttl_minutes * 60
    token = issue_token(user, ttl_minutes=ttl_minutes)
    set_session_cookie(response, token, ttl_seconds)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": ttl_seconds,
        "username": user.username,
        "role": user.role,
    }


def _find_user_by_username(db: Session, username: str, active_only: bool = False) -> User | None:
    cleaned = username.strip().casefold()
    stmt = select(User).where(func.lower(func.trim(User.username)) == cleaned)
    if active_only:
        stmt = stmt.where(User.is_active.is_(True))
    return db.scalar(stmt)


@router.get("/auth/setup-status")
def setup_status(db: Session = Depends(get_db)):
    has_admin = db.scalar(select(User.id).where(User.role == "admin").limit(1)) is not None
    is_prod = settings.app_env == "production"
    can_register = settings.allow_public_register or (not has_admin)
    requires_setup_key = bool(is_prod and not has_admin and settings.setup_key.strip())
    requires_registration_key = bool(
        requires_setup_key or (has_admin and settings.registration_key.strip())
    )
    return {
        "needs_setup": not has_admin,
        "app_env": settings.app_env,
        "has_admin": has_admin,
        "can_register": can_register,
        "requires_setup_key": requires_setup_key,
        "requires_registration_key": requires_registration_key,
    }


def _register_user(payload: SetupInput, response: Response, db: Session) -> dict:
    if len(settings.token_secret) < 32:
        raise HTTPException(503, "TOKEN_SECRET must be configured before registration")
    username = payload.username.strip()
    if not username:
        raise HTTPException(422, "Username cannot be blank")

    if settings.app_env == "production" and payload.password == "ShyamStore2026":
        raise HTTPException(422, "Choose a unique password instead of the starter demonstration password.")

    has_admin = db.scalar(select(User.id).where(User.role == "admin").limit(1)) is not None
    if has_admin and not settings.allow_public_register:
        raise HTTPException(403, "Public registration is disabled. Ask an administrator to create your account.")

    if not has_admin and settings.app_env == "production":
        expected_setup = settings.setup_key.strip()
        provided = (payload.setup_key or payload.registration_key).strip()
        if expected_setup and not hmac.compare_digest(provided, expected_setup):
            raise HTTPException(403, "Invalid setup key.")
    elif has_admin:
        expected_reg = settings.registration_key.strip()
        provided = (payload.registration_key or payload.setup_key).strip()
        if expected_reg and not hmac.compare_digest(provided, expected_reg):
            raise HTTPException(403, "Invalid registration key.")

    if _find_user_by_username(db, username):
        raise HTTPException(409, "That username is already taken. Please log in or choose another username.")

    role = "user" if has_admin else "admin"
    new_user = User(username=username, password_hash=hash_password(payload.password), role=role)
    db.add(new_user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "That username is already taken. Please log in or choose another username.") from exc
    db.refresh(new_user)
    return _issue_session(response, new_user, remember_me=True)


@router.post("/auth/register", status_code=201)
def register_user(payload: SetupInput, response: Response, db: Session = Depends(get_db)):
    return _register_user(payload, response, db)


@router.post("/auth/setup", status_code=201)
def first_run_setup(payload: SetupInput, response: Response, db: Session = Depends(get_db)):
    return _register_user(payload, response, db)


@router.post("/auth/login")
def login(payload: LoginInput, request: Request, response: Response, db: Session = Depends(get_db)):
    if len(settings.token_secret) < 32:
        raise HTTPException(503, "Login is not configured")
    rate_key = _client_key(request, payload.username)
    _check_login_rate(rate_key)
    user = _find_user_by_username(db, payload.username, active_only=True)
    if not user or not verify_password(payload.password, user.password_hash):
        _record_login_failure(rate_key)
        raise HTTPException(401, "Incorrect username or password")
    _clear_login_failures(rate_key)
    return _issue_session(response, user, remember_me=payload.remember_me)


@router.get("/auth/password-reset/status")
def password_reset_status():
    return {"enabled": _reset_email_is_configured()}


@router.post("/auth/forgot-password")
def forgot_password(payload: ForgotPasswordInput, db: Session = Depends(get_db)):
    if not _reset_email_is_configured():
        raise HTTPException(503, "Email recovery is not configured. Ask the system administrator to configure the SMTP mail service.")
    user = _find_user_by_username(db, payload.username, active_only=True)
    recipient = _recovery_email_for_user(user) if user else None
    if user is None or not recipient:
        # Keep the response the same for unknown usernames to reduce account enumeration.
        return {"message": RESET_REQUEST_MESSAGE}

    now = _utc_now()
    challenge = db.scalar(select(PasswordResetChallenge).where(
        PasswordResetChallenge.user_id == user.id).with_for_update())
    if challenge and now - challenge.sent_at < RESET_RESEND_COOLDOWN:
        return {"message": RESET_REQUEST_MESSAGE}

    if challenge and now - challenge.send_window_started_at < RESET_SEND_WINDOW:
        if challenge.send_count >= RESET_MAX_SENDS_PER_WINDOW:
            return {"message": RESET_REQUEST_MESSAGE}
        send_count = challenge.send_count + 1
        window_started_at = challenge.send_window_started_at
    else:
        send_count = 1
        window_started_at = now

    code = f"{secrets.randbelow(1_000_000):06d}"
    if challenge is None:
        challenge = PasswordResetChallenge(
            user_id=user.id, code_hash=_reset_code_hash(user.id, code), created_at=now,
            expires_at=now + RESET_CODE_TTL, sent_at=now, send_window_started_at=now,
            send_count=send_count, attempt_count=0,
        )
        db.add(challenge)
    else:
        challenge.code_hash = _reset_code_hash(user.id, code)
        challenge.created_at = now
        challenge.expires_at = now + RESET_CODE_TTL
        challenge.sent_at = now
        challenge.send_window_started_at = window_started_at
        challenge.send_count = send_count
        challenge.attempt_count = 0
        challenge.consumed_at = None

    try:
        db.flush()
        _send_reset_email(recipient, code)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Could not send password reset email")
        # Keep the response uniform to prevent probing for account emails.
        return {"message": RESET_REQUEST_MESSAGE}

    return {"message": RESET_REQUEST_MESSAGE}


@router.post("/auth/reset-password")
def reset_password(payload: ResetPasswordInput, db: Session = Depends(get_db)):
    user = _find_user_by_username(db, payload.username, active_only=True)
    if user is None:
        raise HTTPException(400, "The code is invalid or expired. Request a new code.")
    challenge = db.scalar(select(PasswordResetChallenge).where(
        PasswordResetChallenge.user_id == user.id).with_for_update())
    now = _utc_now()
    if challenge is None or challenge.consumed_at is not None or challenge.expires_at <= now:
        raise HTTPException(400, "The code is invalid or expired. Request a new code.")
    if challenge.attempt_count >= RESET_MAX_ATTEMPTS:
        raise HTTPException(429, "Too many incorrect codes. Request a new code later.")

    expected = _reset_code_hash(user.id, payload.code)
    if not hmac.compare_digest(challenge.code_hash, expected):
        challenge.attempt_count += 1
        db.commit()
        remaining = RESET_MAX_ATTEMPTS - challenge.attempt_count
        raise HTTPException(400, f"The code is incorrect. {remaining} attempt(s) remaining.")

    user.password_hash = hash_password(payload.new_password)
    user.auth_version += 1
    challenge.consumed_at = now
    db.commit()
    return {"message": "Password reset successfully. Sign in using the new password."}


@router.post("/auth/logout")
def logout(response: Response, user: User = Depends(require_auth), db: Session = Depends(get_db)):
    user.auth_version += 1
    db.commit()
    clear_session_cookie(response)
    return {"message": "Signed out"}


@router.get("/auth/me")
def current_profile(request: Request, user: User = Depends(require_auth)):
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "email": user.email,
        "expires_at": getattr(request.state, "token_exp", None),
    }


@router.patch("/auth/me/password")
def update_own_password(payload: SelfPasswordUpdate, response: Response,
                        user: User = Depends(require_auth), db: Session = Depends(get_db)):
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(401, "Current password is incorrect")
    user.password_hash = hash_password(payload.new_password)
    user.auth_version += 1
    db.commit()
    clear_session_cookie(response)
    return {"message": "Password updated. Sign in with your new password."}


@router.get("/auth/users")
def list_users(_admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    users = db.scalars(select(User).order_by(User.username)).all()
    return [{"id": user.id, "username": user.username, "role": user.role,
             "email": user.email, "is_active": user.is_active} for user in users]


@router.patch("/auth/me/credentials")
def update_admin_credentials(payload: AdminCredentials, response: Response,
                             user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(401, "Current password is incorrect")
    if payload.username:
        cleaned = payload.username.strip()
        if not cleaned:
            raise HTTPException(422, "Username cannot be blank")
        existing = db.scalar(select(User.id).where(func.lower(func.trim(User.username)) == cleaned.casefold(), User.id != user.id))
        if existing:
            raise HTTPException(409, "Username is already in use")
        user.username = cleaned
    if payload.new_password:
        user.password_hash = hash_password(payload.new_password)
        user.auth_version += 1
    db.commit()
    clear_session_cookie(response)
    return {"id": user.id, "username": user.username, "role": user.role}


@router.post("/auth/users", status_code=201)
def create_regular_user(payload: NewUser, _admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    username = payload.username.strip()
    if not username:
        raise HTTPException(422, "Username cannot be blank")
    if _find_user_by_username(db, username):
        raise HTTPException(409, "Username is already in use")
    email = (payload.email or "").strip() or None
    if email and not _valid_email(email):
        raise HTTPException(422, "Invalid email address")
    user = User(username=username, password_hash=hash_password(payload.password), role=payload.role, email=email)
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Username is already in use") from exc
    db.refresh(user)
    return {"id": user.id, "username": user.username, "role": user.role, "email": user.email, "is_active": user.is_active}


@router.patch("/auth/users/{user_id}")
def update_user_account(user_id: int, payload: UserUpdateInput,
                        admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(404, "User account not found")
    if payload.is_active is not None:
        if target.id == admin.id and not payload.is_active:
            raise HTTPException(400, "You cannot deactivate your own active administrator account")
        target.is_active = payload.is_active
        target.auth_version += 1
    if payload.role is not None:
        if target.id == admin.id and payload.role != "admin":
            raise HTTPException(400, "You cannot remove your own administrator role")
        target.role = payload.role
        target.auth_version += 1
    if payload.email is not None:
        cleaned_email = payload.email.strip()
        if cleaned_email and not _valid_email(cleaned_email):
            raise HTTPException(422, "Invalid email address")
        target.email = cleaned_email or None
    if payload.new_password is not None:
        target.password_hash = hash_password(payload.new_password)
        target.auth_version += 1
    db.commit()
    return {"id": target.id, "username": target.username, "role": target.role, "email": target.email, "is_active": target.is_active}
