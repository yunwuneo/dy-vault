import asyncio
import socket
import ssl

import httpcore
import httpx
import pytest
from httpx._config import DEFAULT_LIMITS

from app.api.errors import AppError
from app.security.url_guard import (
    DOUYIN_ALLOWED_DOMAINS,
    OutboundUrlPolicy,
    SafeAsyncNetworkBackend,
    _GuardedTransport,
    build_guarded_async_client,
    build_notification_async_client,
    host_matches_allowed_domains,
    is_public_global_ip,
    normalize_hostname,
    sanitize_and_validate_url,
    sanitize_notification_url,
)


@pytest.mark.parametrize("host", ["douyin.com", "v.Douyin.com.", "www.iesdouyin.com"])
def test_domain_allowed(host):
    assert host_matches_allowed_domains(host, DOUYIN_ALLOWED_DOMAINS)


@pytest.mark.parametrize(
    "host", ["evildouyin.com", "evil-douyin.com", "douyin.com.evil.com", "douyin.com.."]
)
def test_domain_rejected(host):
    assert not host_matches_allowed_domains(host, DOUYIN_ALLOWED_DOMAINS)


@pytest.mark.parametrize(
    "value",
    [
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "100.64.0.1",
        "100.127.255.254",
        "2002:7f00:0001::1",
        "2001:0000:0808:0808:0000:0000:80ff:fffe",
        "2001:0000:7f00:0001:0000:0000:f7f7:f7f7",
        "127.0.0.1",
        "192.0.0.9",
        "192.168.1.10",
        "169.254.169.254",
        "64:ff9b::a9fe:a9fe",
        "64:ff9b:1::1",
        "fd00:ec2::254",
        "::1",
        "fc00::1",
        "fe80::1",
        "ff02::1",
        "255.255.255.255",
        "0.0.0.0",
        "224.0.0.251",
        "not-an-ip",
    ],
)
def test_non_public_ip_blocked(value):
    assert not is_public_global_ip(value)


@pytest.mark.parametrize("value", ["8.8.8.8", "2001:4860:4860::8888", "::ffff:8.8.8.8", "64:ff9b::808:808"])
def test_public_ip_allowed(value):
    assert is_public_global_ip(value)


@pytest.mark.parametrize(
    "url",
    [
        "https://user:password@douyin.com/video/123",
        "https://douyin.com:8080/",
        "http://douyin.com:443/",
        "ftp://douyin.com/",
        "https://douyin.com:/",
        "https://douyin.com/\r\n",
        "https://douyin.com/white space",
        "https://douyin.com\\/",
        "https://[2606:4700::1111]evil/",
        "https://[fe80::1%eth0]/",
        "https://127.0.0.1/",
        "https://127.1/",
        "https://2130706433/",
        "https://0x7f000001/",
        "https://0177.0.0.1/",
    ],
)
def test_url_rejection(url):
    with pytest.raises(AppError) as error:
        sanitize_and_validate_url(url)
    assert error.value.code == "SSRF_BLOCKED"


def test_normalization_and_upgrade():
    assert normalize_hostname("BÜCHER.Example.") == "xn--bcher-kva.example"
    assert (
        sanitize_and_validate_url("http://DOUYIN.COM.:80/video/42#ref")
        == "https://douyin.com/video/42"
    )
    assert (
        sanitize_and_validate_url("https://BÜCHER.Example.:443") == "https://xn--bcher-kva.example"
    )
    assert (
        sanitize_and_validate_url("https://[2606:4700::1111]:443/") == "https://[2606:4700::1111]/"
    )
    assert sanitize_and_validate_url("https://8.8.8.8/") == "https://8.8.8.8/"
    with pytest.raises(AppError):
        sanitize_and_validate_url("http://douyin.com", upgrade_http=False)
    with pytest.raises(AppError):
        sanitize_and_validate_url("https://8.8.8.8", allowed_domains=DOUYIN_ALLOWED_DOMAINS)


class _RecordingBackend(httpcore.AsyncNetworkBackend):
    def __init__(self):
        self.attempts = []
        self.stream = httpcore.AsyncNetworkStream()

    async def connect_tcp(self, host, port, **options):
        self.attempts.append((host, port, options))
        if len(self.attempts) == 1:
            raise httpcore.ConnectError("offline test")
        return self.stream


def _stub_dns(monkeypatch, addresses):
    names = []

    async def fake_getaddrinfo(host, port, *, type):
        assert type == socket.SOCK_STREAM
        names.append(host)
        return [(socket.AF_INET, type, 0, "", (address, port)) for address in addresses]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fake_getaddrinfo)
    return names


async def test_backend_pins_resolved_addresses_and_retries(monkeypatch):
    names = _stub_dns(monkeypatch, ["8.8.8.8", "1.1.1.1"])
    network = _RecordingBackend()
    guard = SafeAsyncNetworkBackend(network)
    options = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
    assert (
        await guard.connect_tcp(
            "test.example", 443, timeout=5, local_address="0.0.0.0", socket_options=options
        )
        is network.stream
    )
    assert names == ["test.example"]
    assert [attempt[:2] for attempt in network.attempts] == [("8.8.8.8", 443), ("1.1.1.1", 443)]
    for _, _, kwargs in network.attempts:
        assert kwargs["local_address"] == "0.0.0.0"
        assert kwargs["socket_options"] == tuple(options)
        assert 0 < kwargs["timeout"] <= 5


async def test_backend_preserves_final_connect_timeout(monkeypatch):
    _stub_dns(monkeypatch, ["8.8.8.8", "1.1.1.1"])
    first = httpcore.ConnectTimeout("first address")
    final = httpcore.ConnectTimeout("last address")
    errors = iter([first, final])
    network = _RecordingBackend()

    async def connect_tcp(*args, **kwargs):
        raise next(errors)

    monkeypatch.setattr(network, "connect_tcp", connect_tcp)
    with pytest.raises(httpcore.ConnectTimeout) as error:
        await SafeAsyncNetworkBackend(network).connect_tcp("test.example", 443)
    assert error.value is final


@pytest.mark.parametrize("addresses", [[], ["8.8.8.8", "127.0.0.1"]])
async def test_backend_blocks_empty_or_mixed_dns_answers(monkeypatch, addresses):
    _stub_dns(monkeypatch, addresses)
    network = _RecordingBackend()
    guard = SafeAsyncNetworkBackend(network)
    with pytest.raises(AppError, match="blocked"):
        await guard.connect_tcp("test.example", 443)
    with pytest.raises(AppError, match="blocked"):
        await guard.connect_tcp("test.example", 80)
    with pytest.raises(AppError, match="blocked"):
        await guard.connect_unix_socket("/var/run/test.sock")
    assert not network.attempts


async def test_guarded_transport_rejects_plaintext_on_tls_port():
    async with build_guarded_async_client(connect_timeout=5, read_timeout=10) as client:
        assert not client.follow_redirects
        assert not client.trust_env
        with pytest.raises(AppError, match="blocked"):
            await client.get("http://test.example:443")


@pytest.mark.parametrize("env_name", ["SSL_CERT_FILE", "SSL_CERT_DIR"])
async def test_guarded_transport_uses_own_ca_and_default_pool_limits(monkeypatch, tmp_path, env_name):
    monkeypatch.setenv(env_name, str(tmp_path / "missing"))
    async with _GuardedTransport(SafeAsyncNetworkBackend()) as transport:
        pool = transport._pool
        context = pool._ssl_context
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname
        assert context.get_ca_certs() == httpx.create_ssl_context(trust_env=False).get_ca_certs()
        assert pool._max_connections == DEFAULT_LIMITS.max_connections
        assert pool._max_keepalive_connections == DEFAULT_LIMITS.max_keepalive_connections
        assert pool._keepalive_expiry == DEFAULT_LIMITS.keepalive_expiry


async def test_transport_preserves_tls_sni_and_http_host(monkeypatch):
    writes = []

    class Stream(httpcore.AsyncNetworkStream):
        async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
            assert ssl_context.check_hostname
            assert server_hostname == "test.example"
            return self

        async def write(self, buffer, timeout=None):
            writes.append(buffer)

        async def read(self, max_bytes, timeout=None):
            return b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"

        async def aclose(self):
            pass

        def get_extra_info(self, info):
            return None

    class Network(httpcore.AsyncNetworkBackend):
        async def connect_tcp(self, host, port, **options):
            assert (host, port) == ("8.8.8.8", 443)
            return Stream()

    _stub_dns(monkeypatch, ["8.8.8.8"])
    async with build_guarded_async_client(
        connect_timeout=5, read_timeout=10, network_backend=Network()
    ) as client:
        assert (await client.get("https://test.example")).text == "ok"
    assert b"Host: test.example\r\n" in b"".join(writes)



@pytest.mark.parametrize("url", [
    "http://127.1:8080/", "http://0x7f000001:8080/", "http://169.254.169.254/",
    "http://[fd00:ec2::254]/", "http://[fe80::1]/", "http://8.8.8.8/", "http://0.0.0.0/",
    "http://127.0.0.1/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
    "http://100.100.100.200/", "http://[::ffff:100.100.100.200]/",
])
def test_notification_policy_denies_unsafe_destinations_even_with_private_opt_in(url):
    with pytest.raises(AppError) as blocked:
        sanitize_notification_url(url, OutboundUrlPolicy(True, ("0.0.0.0/0", "::/0")))
    assert blocked.value.code == "SSRF_BLOCKED"


async def test_notification_policy_requires_explicit_loopback_and_rejects_mixed_dns(monkeypatch):
    assert sanitize_notification_url(
        "http://127.0.0.1:8080/alerts", OutboundUrlPolicy(True, ("127.0.0.1",))
    ) == "http://127.0.0.1:8080/alerts"
    assert sanitize_notification_url("http://[::1]/", OutboundUrlPolicy(True, ("::1",)))
    assert sanitize_notification_url("http://127.0.0.2/", OutboundUrlPolicy(True, ("127.0.0.0/8",)))
    OutboundUrlPolicy(True, ("alerts.example.com",)).validate_addresses(
        "alerts.example.com", "http", 80, ["127.0.0.1"],
    )
    with pytest.raises(AppError):
        sanitize_notification_url("http://127.0.0.1:8080/alerts", OutboundUrlPolicy(True))

    names = _stub_dns(monkeypatch, ["10.0.0.1", "8.8.8.8"])
    async with build_notification_async_client(
        OutboundUrlPolicy(True, ("alerts.example.com",)),
    ) as client:
        with pytest.raises(AppError) as blocked:
            await client.post("https://alerts.example.com/fixture")
    assert blocked.value.code == "SSRF_BLOCKED"
    assert names == ["alerts.example.com"]


@pytest.mark.parametrize(
    "url",
    [
        "http://alerts.example.com/",
        "https://alerts.example.com:8443/",
        "https://127.0.0.1/",
        "https://192.168.1.10/",
        "https://169.254.169.254/",
        "https://100.64.0.1/",
        "https://[fc00::1]/",
        "https://[64:ff9b::127.0.0.1]/",
        "https://[fd00:ec2::254]/",
    ],
)
def test_notification_default_policy_requires_public_https(url):
    with pytest.raises(AppError, match="blocked"):
        sanitize_notification_url(url, OutboundUrlPolicy())


@pytest.mark.parametrize("url", ["http://192.168.1.10:8080/alerts", "http://100.64.0.1/alerts"])
def test_notification_private_opt_in_allows_private_http(url):
    assert sanitize_notification_url(url, OutboundUrlPolicy(True)) == url


@pytest.mark.parametrize("url", ["https://8.8.8.8:8443/", "http://[::1]:8080/", "http://127.0.0.1:8080/"])
def test_private_opt_in_keeps_public_port_and_loopback_restrictions(url):
    with pytest.raises(AppError, match="blocked"):
        sanitize_notification_url(url, OutboundUrlPolicy(True))


def test_notification_allowlist_applies_to_hostname_and_address():
    policy = OutboundUrlPolicy(True, ("alerts.example.com", "100.64.10.0/24", "8.8.8.8"))
    policy.validate_addresses("alerts.example.com", "http", 8080, ["192.168.1.10"])
    assert sanitize_notification_url("http://100.64.10.10:8080/", policy)
    assert sanitize_notification_url("https://8.8.8.8/", policy)
    for host, address in (
        ("other.example.com", "192.168.1.10"),
        ("other.example.com", "100.64.11.10"),
        ("other.example.com", "1.1.1.1"),
    ):
        with pytest.raises(AppError, match="blocked"):
            policy.validate_addresses(host, "https", 443, [address])


def test_public_only_notification_policy_still_enforces_allowlist():
    policy = OutboundUrlPolicy(allowed_hosts=("alerts.example.com", "8.8.8.0/24"))
    policy.validate_addresses("alerts.example.com", "https", 443, ["1.1.1.1"])
    policy.validate_addresses("ip.example.com", "https", 443, ["8.8.8.8"])
    for address in ("1.1.1.1", "100.100.100.200"):
        with pytest.raises(AppError, match="blocked"):
            policy.validate_addresses("other.example.com", "https", 443, [address])
    with pytest.raises(AppError, match="blocked"):
        OutboundUrlPolicy(True, ("100.100.100.200",)).validate_addresses(
            "alerts.example.com", "http", 80, ["100.100.100.200"],
        )


async def test_notification_revalidates_dns_and_connects_only_to_validated_ip(monkeypatch):
    names = _stub_dns(monkeypatch, ["8.8.8.8"])
    async with build_notification_async_client(OutboundUrlPolicy()) as client:
        backend = client._transport._transport._pool._network_backend
        network = _RecordingBackend()
        monkeypatch.setattr(backend, "_backend", network)
        with pytest.raises(httpx.ConnectError):
            await client.post("https://alerts.example.com/")
        assert names == ["alerts.example.com"]
        assert [attempt[:2] for attempt in network.attempts] == [("8.8.8.8", 443)]

        changed = _stub_dns(monkeypatch, ["8.8.8.8", "192.168.1.10"])
        with pytest.raises(AppError, match="blocked"):
            await client.post("https://alerts.example.com/")
        assert changed == ["alerts.example.com"]
        assert len(network.attempts) == 1


async def test_notification_transport_does_not_follow_redirect_even_when_requested():
    calls = []

    def service(request):
        calls.append(request.url.path)
        return httpx.Response(302, headers={"Location": "/unexpected"})

    async with build_notification_async_client(
        OutboundUrlPolicy(), transport=httpx.MockTransport(service)
    ) as client:
        assert not client.follow_redirects
        assert not client.trust_env
        response = await client.post("https://alerts.example.com/first", follow_redirects=True)
    assert response.status_code == 302
    assert calls == ["/first"]
