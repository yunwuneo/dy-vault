from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import re
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Literal, Protocol
from urllib.parse import urlsplit

from argon2 import PasswordHasher, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request

from app.api.errors import AppError
from app.security.url_guard import is_public_global_ip, normalize_hostname

if TYPE_CHECKING:
    from app.config import Settings

SESSION_COOKIE = "dy_vault_session"
_UNSAFE_METHODS = {"POST", "PATCH", "PUT", "DELETE"}
_CSRF_PATHS = {"/api/v1/auth/login", "/api/v1/auth/logout"}
_PORTS = {"http": 80, "https": 443}
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
_PASSWORD_HASHER = PasswordHasher()
_SCRYPT = re.compile(r"\$scrypt\$ln=([0-9]{1,2}),r=([0-9]{1,5}),p=([0-9]{1,5})\$([^$]+)\$([^$]+)")
_ARGON2ID = re.compile(r"\$argon2id\$v=(?:16|19)\$m=[0-9]+,t=[0-9]+,p=[0-9]+\$([^$]+)\$([^$]+)")
_API_TOKEN = re.compile(r"dyv_[A-Za-z0-9_-]+")
_SCRYPT_MEMORY_LIMIT = 256 * 1024 * 1024
_SCRYPT_WORK_LIMIT = 2**21


def _phc_base64(value: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9+/]+", value):
        raise ValueError("Invalid password hash encoding")
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), validate=True)
    if base64.b64encode(decoded).decode("ascii").rstrip("=") != value:
        raise ValueError("Invalid password hash encoding")
    return decoded


def _parse_scrypt(encoded: str) -> tuple[int, int, int, bytes, bytes]:
    match = _SCRYPT.fullmatch(encoded)
    if not match:
        raise ValueError("Invalid scrypt hash")
    ln, r, p = (int(item) for item in match.groups()[:3])
    if not 1 <= ln <= 21 or not 1 <= r <= 32 or not 1 <= p <= 8:
        raise ValueError("Unsupported scrypt parameters")
    n = 2**ln
    if 128 * r * (n + p + 2) >= _SCRYPT_MEMORY_LIMIT:
        raise ValueError("Unsupported scrypt memory cost")
    if r * n * p > _SCRYPT_WORK_LIMIT:
        raise ValueError("Unsupported scrypt work factor")
    salt, digest = (_phc_base64(item) for item in match.groups()[3:])
    if not 8 <= len(salt) <= 64 or not 16 <= len(digest) <= 128:
        raise ValueError("Invalid scrypt hash length")
    return n, r, p, salt, digest


def validate_password_hash(encoded: str) -> None:
    if len(encoded) > 512:
        raise ValueError("Password hash is too long")
    if match := _ARGON2ID.fullmatch(encoded):
        salt, digest = (_phc_base64(item) for item in match.groups())
        params = extract_parameters(encoded)
        if (
            8 <= len(salt) <= 64
            and 16 <= len(digest) <= 128
            and 1 <= params.time_cost <= 16
            and 1 <= params.parallelism <= 16
            and 8 * params.parallelism <= params.memory_cost <= 256 * 1024
        ):
            return
    elif encoded.startswith("$scrypt$"):
        _parse_scrypt(encoded)
        return
    raise ValueError("Expected a valid Argon2id or scrypt PHC string")


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    return _PASSWORD_HASHER.hash(password, salt=salt)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        validate_password_hash(password_hash)
        if password_hash.startswith("$argon2id$"):
            return _PASSWORD_HASHER.verify(password_hash, password)
        n, r, p, salt, digest = _parse_scrypt(password_hash)
        candidate = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            maxmem=_SCRYPT_MEMORY_LIMIT,
            dklen=len(digest),
        )
        return hmac.compare_digest(candidate, digest)
    except (ValueError, VerificationError, InvalidHashError):
        return False


def compute_password_fingerprint(password_hash: str) -> str:
    return hash_token_sha256(password_hash)[:16]


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def generate_api_key() -> tuple[str, str]:
    key = f"dyv_{secrets.token_urlsafe(32)}"
    return key, key[:8]


def hash_token_sha256(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SessionRecord:
    id: int
    token_hash_sha256: str
    password_fingerprint: str
    expires_at: datetime
    revoked_at: datetime | None = None


@dataclass(frozen=True)
class ApiKeyRecord:
    id: int
    key_hash_sha256: str
    key_prefix: str
    revoked_at: datetime | None = None


class SessionStore(Protocol):
    async def get_by_token_hash(self, token_hash_sha256: str) -> SessionRecord | None: ...


class ApiKeyStore(Protocol):
    async def get_by_key_hash(self, key_hash_sha256: str) -> ApiKeyRecord | None: ...


@dataclass
class InMemorySessionStore:
    records: dict[str, SessionRecord] = field(default_factory=dict)

    async def get_by_token_hash(self, token_hash_sha256: str) -> SessionRecord | None:
        return self.records.get(token_hash_sha256)


@dataclass
class InMemoryApiKeyStore:
    records: dict[str, ApiKeyRecord] = field(default_factory=dict)

    async def get_by_key_hash(self, key_hash_sha256: str) -> ApiKeyRecord | None:
        return self.records.get(key_hash_sha256)


@dataclass(frozen=True)
class AuthContext:
    mode: Literal["local", "password"]
    authenticated: bool
    via: Literal["local", "session", "bearer", "anonymous"]
    session_id: int | None = None
    api_key_id: int | None = None


def _parse_origin(url: str, *, origin_header: bool = False) -> tuple[str, str, int]:
    if not url or any(
        character.isspace() or not character.isprintable() or character == "\\" for character in url
    ):
        raise ValueError("Invalid origin")
    parsed = urlsplit(url)
    host = parsed.hostname
    if (
        parsed.scheme not in _PORTS
        or host is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.netloc.endswith(":")
        or (origin_header and (parsed.path or "?" in url or "#" in url))
    ):
        raise ValueError("Invalid origin")
    if parsed.netloc.startswith("["):
        if parsed.netloc.split("]", 1)[1][:1] not in ("", ":") or "%" in host:
            raise ValueError("Invalid origin")
        hostname = str(ipaddress.IPv6Address(host))
    else:
        hostname = normalize_hostname(host)
    port = parsed.port
    if port == 0:
        raise ValueError("Invalid origin port")
    return parsed.scheme, hostname, _PORTS[parsed.scheme] if port is None else port


def _first_hop(request: Request, name: str) -> str | None:
    values = request.headers.getlist(name)
    if not values:
        return None
    if len(values) == 1:
        for hop in values[0].split(","):
            if stripped := hop.strip():
                return stripped
    raise ValueError(f"Empty or ambiguous {name} header")


def _trusted_proxy(request: Request, settings: Settings) -> bool:
    if request.client is None:
        return False
    try:
        address = ipaddress.ip_address(request.client.host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return any(address in network for network in settings.trusted_proxies)


def get_effective_origin(request: Request, settings: Settings) -> tuple[str, str, int]:
    scheme = request.scope["scheme"]
    hosts = request.headers.getlist("host")
    host = hosts[0] if len(hosts) == 1 else ""
    if _trusted_proxy(request, settings):
        forwarded_scheme = _first_hop(request, "x-forwarded-proto")
        if forwarded_scheme is not None:
            scheme = forwarded_scheme.lower()
        forwarded_host = _first_hop(request, "x-forwarded-host")
        if forwarded_host is not None:
            host = forwarded_host
    return _parse_origin(f"{scheme}://{host}", origin_header=True)


def should_set_secure_cookie(request: Request, settings: Settings) -> bool:
    if settings.cookie_secure != "auto":
        return settings.cookie_secure == "true"
    try:
        return get_effective_origin(request, settings)[0] == "https"
    except ValueError:
        return True


def verify_csrf_same_origin(request: Request, settings: Settings) -> None:
    try:
        origins = request.headers.getlist("origin")
        if origins:
            if len(origins) != 1:
                raise ValueError("Ambiguous origin")
            supplied = _parse_origin(origins[0], origin_header=True)
        else:
            referers = request.headers.getlist("referer")
            if len(referers) != 1:
                raise ValueError("Missing or ambiguous referer")
            supplied = _parse_origin(referers[0])
        if supplied == get_effective_origin(request, settings):
            return
    except ValueError:
        pass
    raise AppError(403, "FORBIDDEN", "Request must come from the same origin")


def _is_loopback_proxy_value(value: str) -> bool:
    value = value.strip().strip('"')
    try:
        # X-Forwarded-For can carry a bare IPv6 address.
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        try:
            return _parse_origin(f"http://{value}", origin_header=True)[1] in _LOOPBACK_HOSTS
        except ValueError:
            return False


def is_non_loopback_exposure(request: Request) -> bool:
    try:
        hosts = request.headers.getlist("host")
        if (
            len(hosts) != 1
            or _parse_origin(f"http://{hosts[0]}", origin_header=True)[1] not in _LOOPBACK_HOSTS
        ):
            return True
    except ValueError:
        return True
    for name in ("x-forwarded-for", "x-forwarded-host"):
        for header in request.headers.getlist(name):
            if any(not _is_loopback_proxy_value(hop) for hop in header.split(",")):
                return True
    for header in request.headers.getlist("forwarded"):
        for parameter in re.split(r"[,;]", header):
            key, _, value = parameter.strip().partition("=")
            if key.strip().lower() in {"for", "host"} and not _is_loopback_proxy_value(value):
                return True
    return request.client is not None and is_public_global_ip(request.client.host)


async def get_auth_context(request: Request) -> AuthContext:
    settings: Settings = request.app.state.settings
    path = request.scope["path"]
    root_path = request.scope.get("root_path", "")
    if root_path and path.startswith(root_path + "/"):
        path = path[len(root_path) :]
    if path.rstrip("/") in _CSRF_PATHS:
        verify_csrf_same_origin(request, settings)
    if settings.auth_mode == "local":
        return AuthContext("local", True, "local")

    session_token = request.cookies.get(SESSION_COOKIE)
    if session_token:
        sessions: SessionStore = request.app.state.session_store
        session = await sessions.get_by_token_hash(hash_token_sha256(session_token))
        fingerprint = request.app.state.password_fingerprint
        expires_at = session.expires_at if session else None
        if expires_at is not None and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if (
            session
            and session.revoked_at is None
            and expires_at is not None
            and expires_at > datetime.now(UTC)
            and fingerprint
            and hmac.compare_digest(session.password_fingerprint, fingerprint)
        ):
            if request.method in _UNSAFE_METHODS:
                verify_csrf_same_origin(request, settings)
            return AuthContext("password", True, "session", session_id=session.id)

    authorization = request.headers.getlist("authorization")
    if len(authorization) == 1:
        scheme, _, token = authorization[0].partition(" ")
        if scheme.lower() == "bearer" and _API_TOKEN.fullmatch(token):
            keys: ApiKeyStore = request.app.state.api_key_store
            key = await keys.get_by_key_hash(hash_token_sha256(token))
            if key and key.revoked_at is None:
                return AuthContext("password", True, "bearer", api_key_id=key.id)

    return AuthContext("password", False, "anonymous")


async def require_authenticated(
    auth: Annotated[AuthContext, Depends(get_auth_context)],
) -> AuthContext:
    if not auth.authenticated:
        raise AppError(401, "UNAUTHORIZED", "Authentication required")
    return auth


async def require_api_key_list_access(
    auth: Annotated[AuthContext, Depends(require_authenticated)],
) -> AuthContext:
    if auth.mode != "password":
        raise AppError(403, "FORBIDDEN", "API keys require password mode")
    return auth


async def require_api_key_manage_access(
    auth: Annotated[AuthContext, Depends(require_api_key_list_access)],
) -> AuthContext:
    if auth.via != "session":
        raise AppError(403, "FORBIDDEN", "Managing API keys requires a web session")
    return auth


async def require_notification_manage_access(
    auth: Annotated[AuthContext, Depends(require_authenticated)],
) -> AuthContext:
    if auth.mode == "password" and auth.via != "session":
        raise AppError(403, "FORBIDDEN", "Managing notification channels requires a web session")
    return auth


async def require_storage_manage_access(
    auth: Annotated[AuthContext, Depends(require_authenticated)],
) -> AuthContext:
    if auth.mode == "password" and auth.via != "session":
        raise AppError(403, "FORBIDDEN", "Managing storage requires a web session")
    return auth
