import asyncio
import ipaddress
import re
import socket
from collections.abc import Iterable
from urllib.parse import urlsplit, urlunsplit

import httpcore
import httpx
from httpx._config import DEFAULT_LIMITS

from app.api.errors import AppError

DOUYIN_ALLOWED_DOMAINS = ("douyin.com", "iesdouyin.com")
_BLOCKED_IPV4 = tuple(
    ipaddress.IPv4Network(network)
    for network in ("100.64.0.0/10", "192.0.0.0/24", "255.255.255.255/32")
)
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_IPV4_NUMBER = r"(?:[0-9]+|0x[0-9a-f]*)"
_IPV4_LIKE_HOST = re.compile(rf"{_IPV4_NUMBER}(?:\.{_IPV4_NUMBER})*")


def is_public_global_ip(value: str | ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    try:
        ip = ipaddress.ip_address(value)
        if isinstance(ip, ipaddress.IPv6Address):
            if ip.scope_id is not None:
                return False
            if ip.ipv4_mapped:
                return is_public_global_ip(ip.ipv4_mapped)
            if ip.sixtofour:
                return is_public_global_ip(ip.sixtofour)
            if ip.teredo:
                return all(is_public_global_ip(address) for address in ip.teredo)
        elif any(ip in network for network in _BLOCKED_IPV4):
            return False
        return ip.is_global and not any(
            (
                ip.is_loopback,
                ip.is_private,
                ip.is_link_local,
                ip.is_multicast,
                ip.is_reserved,
                ip.is_unspecified,
            )
        )
    except ValueError:
        return False


def normalize_hostname(host: str) -> str:
    try:
        normalized = host.encode("idna").decode("ascii").lower().removesuffix(".")
        if len(normalized) <= 253 and all(
            _HOST_LABEL.fullmatch(label) for label in normalized.split(".")
        ):
            # Validate ASCII A-labels too. The encoder alone passes them through.
            normalized.encode("ascii").decode("idna")
            return normalized
    except UnicodeError:
        pass
    raise ValueError("Invalid hostname")


def host_matches_allowed_domains(host: str, allowed_domains: tuple[str, ...]) -> bool:
    try:
        hostname = normalize_hostname(host)
    except ValueError:
        return False
    return any(hostname == domain or hostname.endswith("." + domain) for domain in allowed_domains)


def _blocked() -> AppError:
    return AppError(403, "SSRF_BLOCKED", "Destination is blocked by the outbound URL policy")


def sanitize_and_validate_url(
    url: str,
    *,
    allowed_domains: tuple[str, ...] | None = None,
    upgrade_http: bool = True,
) -> str:
    if not url or any(character.isspace() or not character.isprintable() for character in url):
        raise _blocked()
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
        if (
            not host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.netloc.endswith(":")
            or "\\" in url
        ):
            raise ValueError
        bracketed = parsed.netloc.startswith("[")
        if bracketed and parsed.netloc.split("]", 1)[1][:1] not in ("", ":"):
            raise ValueError
        if parsed.scheme == "http" and upgrade_http:
            expected_port = 80
        elif parsed.scheme == "https":
            expected_port = 443
        else:
            raise ValueError
        if port not in (None, expected_port):
            raise ValueError
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None:
            if allowed_domains is not None or not is_public_global_ip(address):
                raise ValueError
            authority = f"[{address}]" if address.version == 6 else str(address)
        elif not bracketed:
            authority = normalize_hostname(host)
            if _IPV4_LIKE_HOST.fullmatch(authority):
                raise ValueError
            if allowed_domains is not None and not host_matches_allowed_domains(
                authority, allowed_domains
            ):
                raise ValueError
        else:
            raise ValueError
        return urlunsplit(("https", authority, parsed.path, parsed.query, ""))
    except ValueError:
        raise _blocked() from None


class SafeAsyncNetworkBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, backend: httpcore.AsyncNetworkBackend | None = None) -> None:
        self._backend = backend if backend is not None else httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[tuple] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        if port != 443:
            raise _blocked()
        loop = asyncio.get_running_loop()
        deadline = None if timeout is None else loop.time() + timeout
        try:
            async with asyncio.timeout_at(deadline):
                records = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except TimeoutError:
            raise httpcore.ConnectTimeout("DNS lookup timed out") from None
        except OSError:
            raise httpcore.ConnectError("DNS lookup failed") from None
        addresses = list(dict.fromkeys(record[4][0] for record in records))
        if not addresses or any(not is_public_global_ip(address) for address in addresses):
            raise _blocked()

        options = tuple(socket_options) if socket_options is not None else None
        last_error = None
        for address in addresses:
            remaining = None if deadline is None else deadline - loop.time()
            if remaining is not None and remaining <= 0:
                raise httpcore.ConnectTimeout("Connection timed out")
            try:
                return await self._backend.connect_tcp(
                    address,
                    port,
                    timeout=remaining,
                    local_address=local_address,
                    socket_options=options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as error:
                last_error = error
        if isinstance(last_error, httpcore.ConnectTimeout):
            raise last_error
        raise httpcore.ConnectError("Could not connect to a validated IP address") from last_error

    async def connect_unix_socket(
        self, path: str, timeout: float | None = None, socket_options: Iterable[tuple] | None = None
    ) -> httpcore.AsyncNetworkStream:
        raise _blocked()

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


class _GuardedTransport(httpx.AsyncHTTPTransport):
    def __init__(self, backend: SafeAsyncNetworkBackend) -> None:
        # HTTPX handles request/response conversion and maps HTTPCore exceptions.
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(verify=True, trust_env=False),
            max_connections=DEFAULT_LIMITS.max_connections,
            max_keepalive_connections=DEFAULT_LIMITS.max_keepalive_connections,
            keepalive_expiry=DEFAULT_LIMITS.keepalive_expiry,
            network_backend=backend,
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.scheme != "https" or request.url.port not in (None, 443):
            raise _blocked()
        return await super().handle_async_request(request)


def build_guarded_async_client(
    *,
    connect_timeout: float,
    read_timeout: float,
    headers: dict[str, str] | None = None,
    network_backend: httpcore.AsyncNetworkBackend | None = None,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=_GuardedTransport(SafeAsyncNetworkBackend(network_backend)),
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(read_timeout, connect=connect_timeout),
        headers=headers,
    )
