import base64
import getpass
import hashlib
import hmac
import json
import secrets
import time

from fastapi import Depends, Header, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models import User

ITERATIONS = 310_000
AUTH_COOKIE_NAME = "shayam_session"
REMEMBER_TTL_MINUTES = 7 * 24 * 60


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Use a password with at least 12 characters")
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    return f"{salt}:{digest}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        salt, expected = encoded.split(":", 1)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def ttl_minutes_for(remember_me: bool = False) -> int:
    return REMEMBER_TTL_MINUTES if remember_me else settings.token_ttl_minutes


def issue_token(user: User, ttl_minutes: int | None = None) -> str:
    lifetime = ttl_minutes if ttl_minutes is not None else settings.token_ttl_minutes
    payload = base64.urlsafe_b64encode(json.dumps({
        "sub": user.username, "uid": user.id, "exp": int(time.time()) + lifetime * 60,
        "ver": user.auth_version,
    }, separators=(",", ":")).encode()).rstrip(b"=")
    signature = hmac.new(settings.token_secret.encode(), payload, hashlib.sha256).digest()
    return f"{payload.decode()}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"


def set_session_cookie(response: Response, token: str, max_age_seconds: int) -> None:
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=(settings.app_env == "production"),
        max_age=max_age_seconds,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=AUTH_COOKIE_NAME, path="/", samesite="lax")


def _extract_raw_token(request: Request, authorization: str) -> str:
    if authorization:
        scheme, token = authorization.split(" ", 1)
        if scheme.lower() != "bearer":
            raise ValueError("Unsupported auth scheme")
        return token
    cookie_token = request.cookies.get(AUTH_COOKIE_NAME, "")
    if not cookie_token:
        raise ValueError("Missing credentials")
    return cookie_token


def require_auth(request: Request, authorization: str = Header(default=""), db: Session = Depends(get_db)):
    if len(settings.token_secret) < 32:
        raise HTTPException(503, "Login is not configured")
    try:
        token = _extract_raw_token(request, authorization)
        payload_text, signature_text = token.split(".", 1)
        payload = payload_text.encode()
        expected = hmac.new(settings.token_secret.encode(), payload, hashlib.sha256).digest()
        signature = base64.urlsafe_b64decode(signature_text + "=" * (-len(signature_text) % 4))
        data = json.loads(base64.urlsafe_b64decode(payload_text + "=" * (-len(payload_text) % 4)))
        valid = hmac.compare_digest(signature, expected) and data["exp"] > time.time()
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(401, "Login expired or invalid")
    user = db.scalar(select(User).where(User.id == data.get("uid"), User.is_active.is_(True))) if valid else None
    if not user or user.username != data.get("sub") or data.get("ver", 0) != user.auth_version:
        raise HTTPException(401, "Login expired or invalid")
    request.state.token_exp = data["exp"]
    return user


def require_admin(user: User = Depends(require_auth)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Only an admin can perform this action")
    return user


def require_manager_or_admin(user: User = Depends(require_auth)) -> User:
    if user.role == "cashier":
        raise HTTPException(403, "Cashiers do not have permission to modify inventory, procurement, or imports")
    return user


if __name__ == "__main__":
    try:
        print(hash_password(getpass.getpass("New login password (12+ characters): ")))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
