import asyncio
import time
from collections import deque
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, SecretStr
from sqlalchemy import select

from app.api.errors import AppError
from app.api.v1.common import IdPath, not_found
from app.api.v1.schemas import AuthMode, InputModel, RowModel
from app.db.models import ApiKey
from app.security.auth import (
    SESSION_COOKIE,
    AuthContext,
    generate_api_key,
    generate_session_token,
    get_auth_context,
    hash_token_sha256,
    is_non_loopback_exposure,
    require_api_key_list_access,
    require_api_key_manage_access,
    should_set_secure_cookie,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class Login(InputModel):
    password: Annotated[SecretStr, Field(min_length=1, max_length=4096)]


class AuthView(RowModel):
    auth_mode: AuthMode
    authenticated: bool
    non_loopback_warning: bool | None = None


class ApiKeyInput(InputModel):
    name: Annotated[str, Field(min_length=1, max_length=128)]


class ApiKeyView(RowModel):
    id: int
    name: str
    key_prefix: str
    last_used_at: str | None
    revoked_at: str | None


class IssuedKey(ApiKeyView):
    key: str


class LoginLimiter:
    def __init__(self, limit: int = 5, window: float = 60):
        self.limit = limit
        self.window = window
        self._attempts: dict[str, deque[float]] = {}

    def acquire(self, client: str) -> None:
        now = time.monotonic()
        for key, attempts in tuple(self._attempts.items()):
            while attempts and attempts[0] <= now - self.window:
                attempts.popleft()
            if not attempts:
                del self._attempts[key]
        attempts = self._attempts.get(client)
        if (
            attempts is None
            and len(self._attempts) >= 4096
            or (attempts is not None and len(attempts) >= self.limit)
        ):
            raise AppError(
                429,
                "AUTH_RATE_LIMITED",
                "Too many login attempts",
                headers={"Retry-After": str(int(self.window))},
            )
        self._attempts.setdefault(client, deque()).append(now)

    def clear(self, client: str) -> None:
        self._attempts.pop(client, None)


def _auth_view(request: Request, auth: AuthContext) -> AuthView:
    return AuthView(
        auth_mode=auth.mode,
        authenticated=auth.authenticated,
        non_loopback_warning=is_non_loopback_exposure(request)
        if auth.authenticated and auth.mode == "local"
        else False
        if auth.authenticated
        else None,
    )


@router.get("/me", response_model_exclude_none=True)
async def me(
    request: Request, response: Response, auth: Annotated[AuthContext, Depends(get_auth_context)]
) -> AuthView:
    response.headers["Cache-Control"] = "no-store"
    return _auth_view(request, auth)


@router.post("/login", response_model_exclude_none=True)
async def login(
    request: Request,
    data: Login,
    response: Response,
    auth: Annotated[AuthContext, Depends(get_auth_context)],
) -> AuthView:
    if auth.mode != "password":
        raise AppError(403, "FORBIDDEN", "Login requires password mode")
    state = request.app.state
    client = request.client.host if request.client else ""
    state.login_limiter.acquire(client)
    async with state.login_slots:
        valid = await asyncio.to_thread(
            verify_password, data.password.get_secret_value(), state.password_hash
        )
    if not valid:
        raise AppError(401, "UNAUTHORIZED", "Invalid password")
    state.login_limiter.clear(client)
    if auth.session_id is not None:
        await state.session_store.revoke(auth.session_id)
    token = generate_session_token()
    session = await state.session_store.create(hash_token_sha256(token), state.password_fingerprint)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=should_set_secure_cookie(request, state.settings),
        max_age=state.settings.session_ttl_days * 86400,
        expires=session.expires_at,
    )
    response.headers["Cache-Control"] = "no-store"
    return _auth_view(request, AuthContext("password", True, "session"))


@router.post("/logout", status_code=204)
async def logout(
    request: Request, auth: Annotated[AuthContext, Depends(get_auth_context)]
) -> Response:
    if auth.session_id is not None:
        await request.app.state.session_store.revoke(auth.session_id)
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(
        SESSION_COOKIE,
        httponly=True,
        samesite="lax",
        secure=should_set_secure_cookie(request, request.app.state.settings),
    )
    return response


@router.get("/api-keys", dependencies=[Depends(require_api_key_list_access)])
async def list_keys(request: Request) -> list[ApiKeyView]:
    async with request.app.state.db_manager.read_session() as session:
        return list(await session.scalars(select(ApiKey).order_by(ApiKey.id.desc())))


@router.post("/api-keys", status_code=201, dependencies=[Depends(require_api_key_manage_access)])
async def create_key(request: Request, data: ApiKeyInput, response: Response) -> IssuedKey:
    name = data.name.strip()
    if not name:
        raise AppError(422, "VALIDATION_ERROR", "API key name cannot be blank")
    key, prefix = generate_api_key()
    record = await request.app.state.api_key_store.create(name, prefix, hash_token_sha256(key))
    response.headers["Cache-Control"] = "no-store"
    return IssuedKey(
        id=record.id, name=name, key_prefix=prefix, key=key, last_used_at=None, revoked_at=None
    )


@router.delete(
    "/api-keys/{key_id}", status_code=204, dependencies=[Depends(require_api_key_manage_access)]
)
async def revoke_key(request: Request, key_id: IdPath) -> Response:
    if not await request.app.state.api_key_store.revoke(key_id):
        raise not_found("API key not found")
    return Response(status_code=204)
