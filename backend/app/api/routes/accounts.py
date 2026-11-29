"""Account endpoints and session revocation."""

from datetime import timedelta

from fastapi import APIRouter, Request, Response
from pydantic import Field

from app.api.dependencies import Cache, Config, Mongo
from app.api.errors import ApiError
from app.auth.accounts import (
    COOKIE,
    AuthResponse,
    Credentials,
    Identity,
    Owner,
    PasswordChange,
    ProfileUpdate,
    Registration,
    SessionSummary,
    UserProfile,
    authenticate,
    bad_login,
    clear_cookie,
    csrf,
    hash_password,
    issue_session,
    login_admission,
    register_account,
    require_origin,
    session_view,
    user_view,
    verify_password,
)
from app.schemas.common import RoboBaseModel, utc_now

router = APIRouter(tags=["Accounts"])


@router.post("/auth/register", status_code=201)
async def register(
    body: Registration,
    request: Request,
    response: Response,
    db: Mongo,
    cache: Cache,
    settings: Config,
) -> AuthResponse:
    await login_admission(request, cache, settings, body.email, "register")
    return await issue_session(db, await register_account(db, body), settings, response)


@router.post("/auth/login")
async def login(
    body: Credentials,
    request: Request,
    response: Response,
    db: Mongo,
    cache: Cache,
    settings: Config,
) -> AuthResponse:
    await login_admission(request, cache, settings, body.email, "login")
    return await issue_session(db, await authenticate(db, body), settings, response)


@router.get("/auth/me")
async def me(request: Request, response: Response, identity: Identity) -> AuthResponse:
    user, session = identity
    response.headers["Cache-Control"] = "no-store"
    return AuthResponse(
        user=user_view(user),
        session=session_view(session, True),
        csrf_token=csrf(request.cookies[COOKIE]),
    )


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, response: Response, db: Mongo, settings: Config):
    from hmac import compare_digest

    from app.auth.accounts import resolve_session

    require_origin(request, settings)
    token = request.cookies.get(COOKIE)
    if identity := await resolve_session(db, token):
        supplied = request.headers.get("x-csrf-token", "")
        if not supplied.isascii() or not compare_digest(supplied, csrf(token)):
            raise ApiError(403, "CSRF_REJECTED", "The CSRF token is invalid.")
        await db.auth_sessions.update_one(
            {"_id": identity[1]["_id"]}, {"$set": {"revoked_at": utc_now()}}
        )
    clear_cookie(response, settings)


@router.post("/auth/logout-all", status_code=204)
async def logout_all(response: Response, user_id: Owner, db: Mongo, settings: Config):
    await db.users.update_one({"_id": user_id}, {"$inc": {"security_version": 1}})
    clear_cookie(response, settings)


@router.get("/auth/sessions")
async def sessions(identity: Identity, db: Mongo) -> list[SessionSummary]:
    user, session = identity
    now = utc_now()
    rows = (
        await db.auth_sessions.find(
            {
                "owner_id": user["_id"],
                "security_version": user["security_version"],
                "revoked_at": None,
                "expires_at": {"$gt": now},
                "idle_expires_at": {"$gt": now},
            }
        )
        .sort("created_at", -1)
        .limit(100)
        .to_list()
    )
    return [session_view(row, row["_id"] == session["_id"]) for row in rows]


@router.delete("/auth/sessions/{auth_session_id}", status_code=204)
async def revoke(
    auth_session_id: str, response: Response, identity: Identity, db: Mongo, settings: Config
):
    user, session = identity
    await db.auth_sessions.update_one(
        {"owner_id": user["_id"], "public_id": auth_session_id, "revoked_at": None},
        {"$set": {"revoked_at": utc_now()}},
    )
    if session["public_id"] == auth_session_id:
        clear_cookie(response, settings)


@router.get("/users/me")
async def profile(identity: Identity) -> UserProfile:
    return user_view(identity[0])


@router.patch("/users/me")
async def update_profile(body: ProfileUpdate, user_id: Owner, db: Mongo) -> UserProfile:
    from pymongo import ReturnDocument

    values = body.model_dump(exclude_none=True)
    result = await db.users.find_one_and_update(
        {"_id": user_id}, {"$set": values}, return_document=ReturnDocument.AFTER
    )
    return user_view(result)


@router.post("/users/me/password")
async def password(
    body: PasswordChange,
    response: Response,
    identity: Identity,
    db: Mongo,
    cache: Cache,
    settings: Config,
) -> AuthResponse:
    from app.api.dependencies import rate_limit

    user = identity[0]
    await rate_limit(cache, settings, "password", user["_id"], 5, 300)
    if not await verify_password(body.current_password, user["password_hash"]):
        raise bad_login()
    new_hash = await hash_password(body.new_password)
    changed = await db.users.update_one(
        {"_id": user["_id"], "security_version": user["security_version"]},
        {"$set": {"password_hash": new_hash}, "$inc": {"security_version": 1}},
    )
    if not changed.modified_count:
        raise ApiError(409, "ACCOUNT_CHANGED", "Account security changed. Sign in again.")
    user["security_version"] += 1
    return await issue_session(db, user, settings, response)


class OwnedUsage(RoboBaseModel):
    active_debates: int
    active_benchmarks: int
    max_active_debates: int
    max_active_benchmarks: int
    archived_debates_last_30_days: int
    model_tokens_last_30_days: int | None = Field(default=None)


@router.get("/users/me/usage")
async def usage(user_id: Owner, db: Mongo, cache: Cache, settings: Config) -> OwnedUsage:
    from app.persistence.live import LiveStore

    store = LiveStore(cache, settings)
    async with cache.pipeline(transaction=False) as query:
        query.scard(store.quota_key(user_id, "debate"))
        query.scard(store.quota_key(user_id, "benchmark"))
        active_debates, active_benchmarks = await query.execute()
    pipeline = [
        {
            "$match": {
                "owner_id": user_id,
                "archive.committed_at": {"$gte": utc_now() - timedelta(days=30)},
            }
        },
        {
            "$group": {
                "_id": None,
                "count": {"$sum": 1},
                "tokens": {"$sum": "$archive.tokens"},
                "with_tokens": {"$sum": {"$cond": [{"$isNumber": "$archive.tokens"}, 1, 0]}},
            }
        },
    ]
    rows = await (await db.debate_sessions.aggregate(pipeline)).to_list()
    row = rows[0] if rows else {"count": 0, "with_tokens": 0, "tokens": 0}
    return OwnedUsage(
        active_debates=int(active_debates or 0),
        active_benchmarks=int(active_benchmarks or 0),
        max_active_debates=settings.max_active_debates_per_owner,
        max_active_benchmarks=settings.max_active_benchmarks_per_owner,
        archived_debates_last_30_days=row["count"],
        model_tokens_last_30_days=row["tokens"] if row["with_tokens"] == row["count"] else None,
    )
