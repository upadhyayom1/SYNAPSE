"""Opaque browser sessions, password verification, and HTTP security dependencies."""

from datetime import datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from secrets import token_urlsafe
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from anyio import CapacityLimiter, to_thread
from fastapi import Depends, Header, Request
from fastapi.security import APIKeyCookie
from pwdlib import PasswordHash
from pydantic import EmailStr, Field, SecretStr, field_validator
from pymongo.errors import DuplicateKeyError

from app.api.dependencies import Cache, Config, Mongo, rate_limit
from app.api.errors import ApiError
from app.repositories.platform import mongo_timestamp
from app.schemas.common import RoboBaseModel, utc_now

COOKIE = "robodebate_session"
SessionCookie = Annotated[str | None, Depends(APIKeyCookie(name=COOKIE, auto_error=False))]
CSRFHeader = Annotated[str | None, Header(alias="X-CSRF-Token")]
_passwords = PasswordHash.recommended()
_password_slots = CapacityLimiter(4)
_dummy_password = _passwords.hash(token_urlsafe(32))


class Preferences(RoboBaseModel):
    theme: Literal["light", "dark", "system"] = "system"
    default_judge_preset: str | None = Field(default=None, max_length=64)


class Credentials(RoboBaseModel):
    email: EmailStr
    password: SecretStr

    @field_validator("password")
    @classmethod
    def password_size(cls, value):
        if not 12 <= len(value.get_secret_value()) <= 128:
            raise ValueError("Password must contain 12 to 128 characters.")
        return value


class Registration(Credentials):
    display_name: str = Field(min_length=1, max_length=80)


class UserProfile(RoboBaseModel):
    user_id: str
    email: EmailStr
    display_name: str
    preferences: Preferences
    created_at: datetime


class ProfileUpdate(RoboBaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    preferences: Preferences | None = None


class PasswordChange(RoboBaseModel):
    current_password: SecretStr
    new_password: SecretStr

    @field_validator("current_password", "new_password")
    @classmethod
    def password_size(cls, value):
        return Credentials.password_size(value)


class SessionSummary(RoboBaseModel):
    auth_session_id: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool


class AuthResponse(RoboBaseModel):
    user: UserProfile
    session: SessionSummary
    csrf_token: str


def digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def csrf(token: str) -> str:
    return digest(f"robodebate:csrf:{token}")


async def hash_password(value):
    return await to_thread.run_sync(
        _passwords.hash, value.get_secret_value(), limiter=_password_slots
    )


async def verify_password(value, stored):
    return await to_thread.run_sync(
        _passwords.verify, value.get_secret_value(), stored, limiter=_password_slots
    )


def user_view(user):
    return UserProfile(
        user_id=user["_id"],
        **{key: user[key] for key in ("email", "display_name", "preferences", "created_at")},
    )


def session_view(session, current):
    return SessionSummary(
        auth_session_id=session["public_id"],
        current=current,
        **{k: session[k] for k in ("created_at", "last_seen_at", "expires_at")},
    )


def bad_login():
    return ApiError(401, "INVALID_CREDENTIALS", "Email or password is invalid.")


def require_origin(request: Request, settings):
    origin = request.headers.get("origin")
    if not origin and (referer := request.headers.get("referer")):
        try:
            parsed = urlsplit(referer)
            origin = f"{parsed.scheme}://{parsed.netloc}"
        except ValueError:
            pass
    if origin not in {*settings.cors_origins, *settings.api_origins}:
        raise ApiError(403, "ORIGIN_REJECTED", "Request origin is not allowed.")


def clear_cookie(response, settings):
    response.delete_cookie(
        COOKIE, path="/", httponly=True, secure=cookie_secure(settings), samesite="lax"
    )


def cookie_secure(settings):
    return settings.auth_cookie_secure or settings.app_env.lower() not in {
        "development",
        "test",
        "local",
    }


async def issue_session(db, user, settings, response):
    token = token_urlsafe(32)
    now = mongo_timestamp()
    session = {
        "_id": digest(token),
        "public_id": uuid4().hex,
        "owner_id": user["_id"],
        "security_version": user["security_version"],
        "created_at": now,
        "last_seen_at": now,
        "expires_at": now + timedelta(seconds=settings.auth_absolute_s),
        "idle_expires_at": now + timedelta(seconds=settings.auth_idle_s),
        "revoked_at": None,
    }
    await db.auth_sessions.insert_one(session)
    response.set_cookie(
        COOKIE,
        token,
        max_age=settings.auth_absolute_s,
        httponly=True,
        secure=cookie_secure(settings),
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return AuthResponse(
        user=user_view(user), session=session_view(session, True), csrf_token=csrf(token)
    )


async def resolve_session(db, token: str | None):
    if not token or len(token) != 43:
        return None
    now = utc_now()
    session = await db.auth_sessions.find_one(
        {
            "_id": digest(token),
            "revoked_at": None,
            "expires_at": {"$gt": now},
            "idle_expires_at": {"$gt": now},
        }
    )
    if session is None:
        return None
    user = await db.users.find_one(
        {
            "_id": session["owner_id"],
            "security_version": session["security_version"],
            "active": True,
        }
    )
    return (user, session) if user else None


async def current(
    request: Request,
    db: Mongo,
    settings: Config,
    token: SessionCookie,
    csrf_header: CSRFHeader = None,
):
    identity = await resolve_session(db, token)
    if identity is None:
        raise ApiError(401, "AUTH_REQUIRED", "An active login session is required.")
    user, session = identity
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        require_origin(request, settings)
        supplied = csrf_header or ""
        if not supplied.isascii() or not compare_digest(supplied, csrf(token)):
            raise ApiError(403, "CSRF_REJECTED", "The CSRF token is invalid.")
    now = utc_now()
    if (now - session["last_seen_at"]).total_seconds() >= 15:
        await db.auth_sessions.update_one(
            {"_id": session["_id"], "revoked_at": None},
            {
                "$max": {
                    "last_seen_at": now,
                    "idle_expires_at": now + timedelta(seconds=settings.auth_idle_s),
                }
            },
        )
        session["last_seen_at"] = now
    return user, session


Identity = Annotated[tuple[dict, dict], Depends(current)]


async def owner(identity: Identity) -> str:
    return identity[0]["_id"]


Owner = Annotated[str, Depends(owner)]


async def login_admission(request: Request, cache: Cache, settings: Config, email, action):
    require_origin(request, settings)
    ip = request.client.host if request.client else "unknown"
    await rate_limit(cache, settings, f"{action}-ip", ip, 20, 300)
    await rate_limit(cache, settings, f"{action}-email", str(email).casefold(), 8, 300)


async def register_account(db, body):
    user = {
        "_id": uuid4().hex,
        "email": str(body.email),
        "email_key": str(body.email).casefold(),
        "display_name": body.display_name,
        "preferences": Preferences().model_dump(),
        "password_hash": await hash_password(body.password),
        "security_version": 1,
        "active": True,
        "created_at": mongo_timestamp(),
    }
    try:
        await db.users.insert_one(user)
    except DuplicateKeyError as exc:
        raise ApiError(409, "ACCOUNT_UNAVAILABLE", "Unable to create account.") from exc
    return user


async def authenticate(db, body):
    user = await db.users.find_one({"email_key": str(body.email).casefold(), "active": True})
    matched = await verify_password(
        body.password, user["password_hash"] if user else _dummy_password
    )
    if not matched or not user:
        raise bad_login()
    return user
