import asyncio
import ipaddress
import re
import socket
from collections.abc import Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field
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
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
_LOCAL_NAT64 = ipaddress.IPv6Network("64:ff9b:1::/48")
_IPV4_IMDS = ipaddress.IPv4Address("100.100.100.200")
_IPV6_IMDS = ipaddress.IPv6Address("fd00:ec2::254")
_PRIVATE_V4 = tuple(ipaddress.IPv4Network(network) for network in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
))
_PRIVATE_V6 = ipaddress.IPv6Network("fc00::/7")
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_IPV4_NUMBER = r"(?:[0-9]+|0x[0-9a-f]*)"
_IPV4_LIKE_HOST = re.compile(rf"{_IPV4_NUMBER}(?:\.{_IPV4_NUMBER})*")
MAX_NOTIFICATION_CHANNELS = 50


def is_public_global_ip(value: str | ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    try:
        ip = ipaddress.ip_address(value)
        if isinstance(ip, ipaddress.IPv6Address):
            if ip.scope_id is not None:
                return False
            if ip == _IPV6_IMDS or ip in _LOCAL_NAT64:
                return False
            if ip in _NAT64:
                return is_public_global_ip(ipaddress.IPv4Address(int(ip) & 0xffffffff))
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

    def _check_port(self, port: int) -> None:
        if port != 443:
            raise _blocked()

    def _validate(self, host: str, port: int, addresses: list[str]) -> None:
        if not addresses or any(not is_public_global_ip(address) for address in addresses):
            raise _blocked()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[tuple] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self._check_port(port)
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
        self._validate(host, port, addresses)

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


@dataclass(frozen=True)
class OutboundUrlPolicy:
    allow_private: bool = False
    allowed_hosts: tuple[str, ...] = ()
    _hosts: frozenset[str] = field(init=False, repr=False)
    _networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        hosts = set()
        networks = []
        for entry in self.allowed_hosts:
            candidate = entry.strip().removeprefix("[").removesuffix("]")
            try:
                networks.append(ipaddress.ip_network(candidate, strict=False))
            except ValueError:
                hosts.add(normalize_hostname(candidate))
        object.__setattr__(self, "_hosts", frozenset(hosts))
        object.__setattr__(self, "_networks", tuple(networks))

    def validate_addresses(
        self, host: str, scheme: str, port: int, addresses: list[str],
    ) -> None:
        classifications = set()
        if not addresses:
            raise _blocked()
        for raw in addresses:
            original = ipaddress.ip_address(raw)
            address = original
            if isinstance(original, ipaddress.IPv6Address):
                address = original.ipv4_mapped or original
            matched = host in self._hosts or any(
                address in network or original in network for network in self._networks
            )
            if self.allowed_hosts and not matched:
                raise _blocked()
            if address == _IPV4_IMDS or isinstance(original, ipaddress.IPv6Address) and (
                original.scope_id is not None or original == _IPV6_IMDS
            ):
                raise _blocked()
            if is_public_global_ip(original):
                classifications.add("public")
                continue
            private = (
                any(address in network for network in _PRIVATE_V4)
                if address.version == 4 else address in _PRIVATE_V6
            )
            allowed_loopback = address.is_loopback and (
                host in self._hosts or any(address in network for network in self._networks if network.is_loopback)
            )
            if not self.allow_private or not (private or allowed_loopback):
                raise _blocked()
            classifications.add("private")
        if len(classifications) != 1 or (
            "public" in classifications and (scheme != "https" or port != 443)
        ):
            raise _blocked()


def sanitize_notification_url(url: str, policy: OutboundUrlPolicy) -> str:
    if not url or "\\" in url or any(c.isspace() or not c.isprintable() for c in url):
        raise _blocked()
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        scheme = parsed.scheme
        if (
            not host or scheme not in ("http", "https")
            or parsed.username is not None or parsed.password is not None
            or parsed.netloc.endswith(":")
        ):
            raise ValueError
        port = parsed.port
        if port is None:
            port = 443 if scheme == "https" else 80
        if not 1 <= port <= 65535 or not policy.allow_private and (scheme != "https" or port != 443):
            raise ValueError
        bracketed = parsed.netloc.startswith("[")
        if bracketed and parsed.netloc.split("]", 1)[1][:1] not in ("", ":"):
            raise ValueError
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if bracketed:
                raise
            hostname = normalize_hostname(host)
            if _IPV4_LIKE_HOST.fullmatch(hostname):
                raise ValueError
            if policy.allowed_hosts and hostname not in policy._hosts and not policy._networks:
                raise ValueError
            authority = hostname
        else:
            policy.validate_addresses(host, scheme, port, [host])
            authority = f"[{address}]" if address.version == 6 else str(address)
        if parsed.port is not None:
            authority = f"{authority}:{port}"
        return urlunsplit((scheme, authority, parsed.path, parsed.query, ""))
    except ValueError:
        raise _blocked() from None


_notification_scheme = ContextVar("notification_scheme", default="https")


class _NotificationBackend(SafeAsyncNetworkBackend):
    def __init__(self, policy: OutboundUrlPolicy):
        super().__init__()
        self._policy = policy

    def _check_port(self, port: int) -> None:
        if not 1 <= port <= 65535:
            raise _blocked()

    def _validate(self, host: str, port: int, addresses: list[str]) -> None:
        self._policy.validate_addresses(host, _notification_scheme.get(), port, addresses)


class _NotificationTransport(httpx.AsyncHTTPTransport):
    def __init__(self, policy: OutboundUrlPolicy):
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(verify=True, trust_env=False),
            max_connections=MAX_NOTIFICATION_CHANNELS,
            max_keepalive_connections=0,
            network_backend=_NotificationBackend(policy),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        token = _notification_scheme.set(request.url.scheme)
        try:
            return await super().handle_async_request(request)
        finally:
            _notification_scheme.reset(token)


class _NotificationPolicyTransport(httpx.AsyncBaseTransport):
    def __init__(self, policy: OutboundUrlPolicy, transport: httpx.AsyncBaseTransport):
        self._policy = policy
        self._transport = transport

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        request.url = httpx.URL(sanitize_notification_url(str(request.url), self._policy))
        response = await self._transport.handle_async_request(request)
        if 300 <= response.status_code < 400:
            # HTTPX constructs a next request from Location even when redirects are disabled.
            response.headers.pop("location", None)
        return response

    async def aclose(self) -> None:
        await self._transport.aclose()


def build_notification_async_client(
    policy: OutboundUrlPolicy,
    connect_timeout: float = 5.0,
    read_timeout: float = 10.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=_NotificationPolicyTransport(
            policy, transport if transport is not None else _NotificationTransport(policy)
        ),
        follow_redirects=False,
        trust_env=False,
        verify=True,
        timeout=httpx.Timeout(read_timeout, connect=connect_timeout),
        limits=httpx.Limits(max_keepalive_connections=0),
    )
