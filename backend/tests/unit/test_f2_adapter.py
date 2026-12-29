import ast
import asyncio
import builtins
import json
import subprocess
import sys
import textwrap
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Barrier

import httpx
import pytest

from app.collectors.base import MEDIA_REFERER
from app.collectors.cookie_parser import parse_credentials
from app.collectors.errors import (
    CollectorError,
    ContentUnavailableError,
    RateLimitedError,
    SessionExpiredError,
    VerificationRequiredError,
)
from app.collectors.f2_adapter import adapter as adapter_module
from app.collectors.f2_adapter.adapter import F2DouyinAdapter
from app.collectors.pacer import RequestPacer
from app.collectors.registry import CollectorRegistry, get_adapter
from app.collectors.smoke import main as smoke_main
from app.security import url_guard


@pytest.fixture
def credentials():
    return parse_credentials(
        "sessionid=offline-session; msToken=offline%2Btoken==; uIfId=primary; UIFID_TEMP=alternate",
        sec_uid=" example account+one ",
        uid="previous-account-id",
    ).credentials


def _mock_adapter(handler, **kwargs):
    return F2DouyinAdapter(
        transport=httpx.MockTransport(handler),
        pacer=RequestPacer(0, 0),
        **kwargs,
    )


async def test_all_six_methods_use_real_f2_models_and_signed_endpoints(douyin_fixture, credentials):
    items = douyin_fixture("works")
    pages = douyin_fixture("pages")
    replies = [
        pages["self_profile"],
        pages["session_bookmarks"],
        {
            "status_code": 0,
            "aweme_list": [items["h264"]],
            "max_cursor": 2100000000000000,
            "has_more": 1,
        },
        {"status_code": 0, "aweme_list": [items["hevc"]], "cursor": 39, "has_more": True},
        pages["collections"],
        pages["collection_items"],
        {"status_code": 0, "aweme_detail": items["live"]},
    ]
    requests = []

    def handler(request):
        requests.append(request)
        payload = replies[len(requests) - 1]
        return httpx.Response(200, json={**payload, "extra": {"token": "offline-private-trace"}})

    adapter = _mock_adapter(handler)
    health = await adapter.check_session(credentials)
    assert health.valid and health.sec_uid == "example-account-own"
    assert health.uid == "7100099" and health.nickname == "示例账号"

    likes = await adapter.fetch_likes_page(credentials, "2099999999999999", 7)
    assert likes.next_cursor == "2100000000000000" and likes.has_more
    assert likes.items[0].work_type == "video"

    bookmarks = await adapter.fetch_bookmarks_page(credentials, "21")
    assert bookmarks.next_cursor == "39" and bookmarks.items[0].primary_codec == "hevc"

    collections = await adapter.fetch_collections_page(credentials)
    assert collections.next_cursor == "20" and collections.raw_page_meta["total_number"] == 21
    assert collections.items[0].remote_id == "720001"

    folder = await adapter.fetch_collection_items_page(credentials, " 720001 ", "19")
    assert (
        not folder.has_more and folder.next_cursor is None and folder.raw_page_meta["cursor"] == 21
    )
    assert [item.availability for item in folder.items] == ["private_upstream", "deleted_upstream"]
    detail = await adapter.fetch_work_detail(credentials, items["live"]["aweme_id"])
    assert detail.live_photo_count == 2 and detail.raw_payload == items["live"]

    assert [(req.method, req.url.path) for req in requests] == [
        ("GET", "/aweme/v1/web/user/profile/self/"),
        ("POST", "/aweme/v1/web/aweme/listcollection/"),
        ("GET", "/aweme/v1/web/aweme/favorite/"),
        ("POST", "/aweme/v1/web/aweme/listcollection/"),
        ("GET", "/aweme/v1/web/collects/list/"),
        ("GET", "/aweme/v1/web/collects/video/list/"),
        ("GET", "/aweme/v1/web/aweme/detail/"),
    ]
    profile_req, probe_req, likes_req, bookmarks_req, folders_req, folder_req, detail_req = requests
    assert "sec_user_id" not in profile_req.url.params
    assert likes_req.url.params["max_cursor"] == "2099999999999999"
    assert likes_req.url.params["sec_user_id"] == credentials.sec_uid.strip()
    assert b"sec_user_id=example%20account%2Bone" in likes_req.url.query
    assert likes_req.url.params["count"] == "7"
    assert "cursor" not in likes_req.url.params
    assert folders_req.url.params["cursor"] == "0" and folders_req.url.params["count"] == "20"
    assert folder_req.url.params["cursor"] == "19"
    assert folder_req.url.params["collects_id"] == "720001"
    assert detail_req.url.params["aweme_id"] == items["live"]["aweme_id"]
    for request, cursor, count in ((probe_req, 0, 1), (bookmarks_req, 21, 18)):
        body = json.loads(request.content)
        assert body["cursor"] == cursor and request.url.params["cursor"] == str(cursor)
        assert body["count"] == count and request.url.params["count"] == str(count)
        assert body["msToken"] == credentials.cookies["msToken"]

    for request in requests:
        assert request.url.host == "www.douyin.com" and request.url.scheme == "https"
        assert request.url.params["a_bogus"]
        assert request.url.params["msToken"] == "offline+token=="
        assert b"msToken=offline%2Btoken%3D%3D" in request.url.query
        assert request.headers["cookie"] == credentials.cookie_header
        assert request.headers["x-tt-argus"] == "1"
        assert request.headers["uifid"] == credentials.cookies["uIfId"]
        assert request.headers["referer"] == MEDIA_REFERER
        assert request.headers["user-agent"] == requests[0].headers["user-agent"]
    assert detail.media_candidates[0].required_headers == {
        "Referer": MEDIA_REFERER,
        "User-Agent": requests[0].headers["user-agent"],
    }
    assert bookmarks.raw_page_meta == {"has_more": True, "cursor": 39, "status_code": 0}


@pytest.mark.parametrize("field", ["uid", "sec_uid"])
async def test_session_never_reuses_input_identity_and_uses_offline_token(monkeypatch, field):
    credentials = parse_credentials(
        "sessionid=offline-session; uiFid_tEMP=offline-temp",
        user_agent="Fixture User-Agent",
        sec_uid="previous-sec-uid",
        uid="previous-uid",
    ).credentials
    requests = []
    tokens = adapter_module._load_f2().tokens

    def network_token():
        pytest.fail("F2 tried to fetch a network token")

    monkeypatch.setattr(tokens, "cached_msToken", network_token)
    monkeypatch.setattr(tokens, "gen_real_msToken", network_token)

    def handler(request):
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"status_code": 0, "user": {field: "current-account"}})
        return httpx.Response(200, json={"status_code": 0, "aweme_list": [], "has_more": 0})

    adapter = _mock_adapter(handler)
    result = await adapter.check_session(credentials)
    assert result.valid and result.nickname is None
    assert result.sec_uid == ("current-account" if field == "sec_uid" else None)
    assert result.uid == ("current-account" if field == "uid" else None)
    assert len(requests) == 2
    for request in requests:
        assert request.headers["user-agent"] == "Fixture User-Agent"
        assert request.headers["uifid"] == "offline-temp"
        token = request.url.params["msToken"]
        assert len(token) == 184 and token.endswith("==")
    assert json.loads(requests[1].content)["msToken"] == requests[1].url.params["msToken"]


@pytest.mark.parametrize(
    ("shape", "code"),
    [
        ({"aweme_list": [], "has_more": 0}, "INVALID_SESSION_RESPONSE"),
        ({"status_code": 0, "has_more": 0}, "INVALID_SESSION_RESPONSE"),
        ({"status_code": 0, "aweme_list": None, "has_more": 0}, "INVALID_SESSION_RESPONSE"),
        ({"status_code": 0, "aweme_list": []}, "INVALID_PAGE"),
        ({"status_code": 0, "aweme_list": [], "has_more": 1, "cursor": 0}, "CURSOR_LOOP_DETECTED"),
    ],
)
async def test_session_rejects_ambiguous_or_malformed_bookmarks(
    douyin_fixture, credentials, shape, code
):
    replies = iter([douyin_fixture("pages")["self_profile"], shape])
    adapter = _mock_adapter(lambda _: httpx.Response(200, json=next(replies)))
    with pytest.raises(CollectorError) as error:
        await adapter.check_session(credentials)
    assert error.value.code == code


@pytest.mark.parametrize("shape", [{"status_code": 0, "user": {}}, {"user": {"uid": "7100099"}}])
async def test_session_rejects_unconfirmed_profile_without_polling_bookmarks(credentials, shape):
    def handler(request):
        assert request.method == "GET"
        return httpx.Response(200, json=shape)

    with pytest.raises(CollectorError) as error:
        await _mock_adapter(handler).check_session(credentials)
    assert error.value.code == "INVALID_SESSION_RESPONSE"


async def test_session_propagates_expiry_and_detail_keeps_unavailability(
    douyin_fixture, credentials
):
    responses = douyin_fixture("responses")
    replies = iter([responses["session_expired"], responses["story_filter"]])
    adapter = _mock_adapter(lambda _: httpx.Response(200, json=next(replies)))
    with pytest.raises(SessionExpiredError):
        await adapter.check_session(credentials)
    with pytest.raises(ContentUnavailableError) as error:
        await adapter.fetch_work_detail(credentials, "7100000000000000002")
    assert error.value.availability == "story_25_filtered"
    assert error.value.raw_payload == responses["story_filter"]


async def test_invalid_parameters_never_send_requests(credentials):
    def unexpected_request(_):
        pytest.fail("Invalid input reached the HTTP transport")

    adapter = _mock_adapter(unexpected_request)
    with pytest.raises(CollectorError, match="sec_uid"):
        await adapter.fetch_likes_page(replace(credentials, sec_uid=None))
    with pytest.raises(CollectorError, match="work ID"):
        await adapter.fetch_work_detail(credentials, "123/456")
    with pytest.raises(CollectorError, match="pagination cursor"):
        await adapter.fetch_bookmarks_page(credentials, "invalid?test")
    with pytest.raises(CollectorError, match="page size|Page size"):
        await adapter.fetch_collections_page(credentials, count=0)


async def test_detail_rejects_a_mismatched_work_id(douyin_fixture, credentials):
    reply = {"status_code": 0, "aweme_detail": douyin_fixture("works")["h264"]}
    adapter = _mock_adapter(lambda _: httpx.Response(200, json=reply))
    with pytest.raises(CollectorError, match="different work"):
        await adapter.fetch_work_detail(credentials, "1")


async def test_credentialed_requests_never_follow_redirects(credentials):
    seen = []

    def redirect(request):
        seen.append(request.url.host)
        return httpx.Response(302, headers={"Location": "https://static.example.com/update"})

    adapter = _mock_adapter(redirect)
    with pytest.raises(CollectorError) as captured:
        await adapter.fetch_bookmarks_page(credentials)
    assert captured.value.http_status == 302
    assert seen == ["www.douyin.com"]


@pytest.mark.parametrize(
    "url",
    [
        "http://www.douyin.com/aweme/v1/web/aweme/detail/",
        "https://www.douyin.com:8443/aweme/v1/web/aweme/detail/",
        "https://douyin.com.example.com/aweme/v1/web/aweme/detail/",
    ],
)
async def test_default_transport_blocks_unsafe_destination_before_connecting(
    credentials, monkeypatch, url
):
    adapter = F2DouyinAdapter(pacer=RequestPacer(0, 0))
    monkeypatch.setattr(adapter, "_get_signed_request", lambda *args: (url, {}))

    def build_client(**kwargs):
        pytest.fail("An invalid destination reached the client")

    monkeypatch.setattr(url_guard, "build_guarded_async_client", build_client)
    with pytest.raises(CollectorError) as blocked:
        await adapter.fetch_work_detail(credentials, "1")
    assert blocked.value.code == "SSRF_BLOCKED"


async def test_default_transport_rejects_non_public_dns_answers(credentials, monkeypatch):
    lookups = []

    async def getaddrinfo(host, port, **kwargs):
        lookups.append((host, port))
        return [(None, None, None, None, ("127.0.0.1", port))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)
    adapter = F2DouyinAdapter(pacer=RequestPacer(0, 0))
    with pytest.raises(CollectorError) as blocked:
        await adapter.fetch_bookmarks_page(credentials)
    assert blocked.value.code == "SSRF_BLOCKED"
    assert lookups == [("www.douyin.com", 443)]


async def test_response_limit_closes_stream_before_reading_remainder(credentials, monkeypatch):
    class OversizedStream(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            yield b'{"message":"'
            yield b"x" * 24
            pytest.fail("The stream kept reading after exceeding the response limit")

        async def aclose(self):
            self.closed = True

    monkeypatch.setattr(adapter_module, "_MAX_RESPONSE_BYTES", 32)
    stream = OversizedStream()
    adapter = _mock_adapter(lambda _: httpx.Response(200, stream=stream))
    with pytest.raises(CollectorError) as error:
        await adapter.fetch_bookmarks_page(credentials)
    assert error.value.code == "UPSTREAM_RESPONSE_TOO_LARGE"
    assert stream.closed


async def test_argus_403_escalates_per_session_and_resets_after_success(credentials):
    replies = iter(["argus", "argus", "argus", "ok", "argus", "argus", "argus", "argus"])

    def handler(_):
        if next(replies) == "argus":
            return httpx.Response(
                403, text="Blocked by ArgusSecurityPlugin", headers={"Retry-After": "2"}
            )
        return httpx.Response(200, json={"status_code": 0, "aweme_list": [], "has_more": 0})

    adapter = _mock_adapter(handler)
    other = parse_credentials("sessionid=separate-offline-session").credentials
    for account in (credentials, other, credentials):
        with pytest.raises(RateLimitedError) as rejection:
            await adapter.fetch_bookmarks_page(account)
        assert rejection.value.code == "ARGUS_REJECTED"
        assert rejection.value.retry_after_seconds == 2

    assert (await adapter.fetch_bookmarks_page(credentials)).items == []
    for _ in range(2):
        with pytest.raises(RateLimitedError):
            await adapter.fetch_bookmarks_page(credentials)
    with pytest.raises(VerificationRequiredError) as third:
        await adapter.fetch_bookmarks_page(credentials)
    assert third.value.code == "ARGUS_VERIFICATION_REQUIRED" and third.value.http_status == 403
    with pytest.raises(RateLimitedError):
        await adapter.fetch_bookmarks_page(other)


async def test_explicit_verification_fails_on_the_first_request(credentials):
    adapter = _mock_adapter(
        lambda _: httpx.Response(403, text="<html>ArgusSecurityPlugin verify_center captcha</html>")
    )
    with pytest.raises(VerificationRequiredError) as captured:
        await adapter.fetch_bookmarks_page(credentials)
    assert captured.value.code == "VERIFICATION_REQUIRED"


async def test_pacer_serializes_and_updates_start_intervals(credentials):
    now = 10.0
    sleeps = []
    stamps = []
    active = 0

    async def sleep(delay):
        nonlocal now
        sleeps.append(delay)
        now += delay

    async def handler(_):
        nonlocal active
        active += 1
        assert active == 1
        stamps.append(now)
        await asyncio.sleep(0)
        active -= 1
        return httpx.Response(200, json={"status_code": 0, "aweme_list": [], "has_more": 0})

    pacer = RequestPacer(clock=lambda: now, sleeper=sleep, rng=lambda low, high: (low + high) / 2)
    adapter = F2DouyinAdapter(pacer=pacer, transport=httpx.MockTransport(handler))
    await asyncio.gather(*(adapter.fetch_bookmarks_page(credentials) for _ in range(3)))
    pacer.update_delays(1, 2)
    await adapter.fetch_bookmarks_page(credentials)

    assert sleeps == [4, 4, 1.5]
    assert stamps == [10, 14, 18, 19.5]
    with pytest.raises(ValueError):
        pacer.update_delays(4, 1)


def test_f2_is_loaded_only_on_first_request_and_its_logger_is_redacted():
    code = """
        import asyncio
        import logging
        import sys

        import httpx

        from app.collectors.cookie_parser import parse_credentials
        from app.collectors.f2_adapter.adapter import F2DouyinAdapter
        from app.collectors.pacer import RequestPacer
        from app.security.redaction import RedactingFilter

        def offline(_):
            return httpx.Response(200, json={"status_code": 0, "has_more": 0, "aweme_list": []})

        adapter = F2DouyinAdapter(pacer=RequestPacer(0, 0), transport=httpx.MockTransport(offline))
        assert "f2" not in sys.modules
        credentials = parse_credentials("sessionid=offline").credentials
        asyncio.run(adapter.fetch_bookmarks_page(credentials))
        assert "f2" in sys.modules
        logger = logging.getLogger("f2")
        assert any(isinstance(f, RedactingFilter) for f in logger.filters)
        assert logger.handlers
        assert all(any(isinstance(f, RedactingFilter) for f in h.filters) for h in logger.handlers)
        logger.warning("sessionid=offline-private-logger-marker")
    """
    result = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)], text=True, capture_output=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert "offline-private-logger-marker" not in result.stdout + result.stderr


def test_concurrent_f2_load_initializes_once(monkeypatch):
    monkeypatch.setattr(adapter_module, "_f2_primitives", None)
    redact_calls = []
    monkeypatch.setattr(adapter_module, "install_log_redaction", lambda: redact_calls.append(True))
    ready = Barrier(4)

    def load(_):
        ready.wait(timeout=5)
        return adapter_module._load_f2()

    with ThreadPoolExecutor(max_workers=4) as pool:
        primitives = list(pool.map(load, range(4)))
    assert all(value is primitives[0] for value in primitives)
    assert redact_calls == [True]


def test_f2_redaction_is_reapplied_after_partial_import_failure(monkeypatch):
    monkeypatch.setattr(adapter_module, "_f2_primitives", None)
    redact_calls = []
    monkeypatch.setattr(adapter_module, "install_log_redaction", lambda: redact_calls.append(True))
    original_import = builtins.__import__

    def import_module(name, *args, **kwargs):
        if name == "f2.apps.douyin.api":
            raise ImportError("Fixture import failure")
        return original_import(name, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "__import__", import_module)
        with pytest.raises(ImportError, match="Fixture import failure"):
            adapter_module._load_f2()
    assert redact_calls == [True]
    assert adapter_module._f2_primitives is None
    assert adapter_module._load_f2() is not None


def test_import_boundary_allows_f2_only_inside_adapter():
    backend = Path(__file__).parents[2]
    adapter_directory = backend / "app" / "collectors" / "f2_adapter"
    violations = []
    for path in backend.rglob("*.py"):
        if ".venv" in path.parts or path.is_relative_to(adapter_directory):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            if any(name.split(".")[0] == "f2" for name in names):
                violations.append(f"{path.relative_to(backend)}:{node.lineno}")
    assert not violations


def test_registry_resolves_defaults_and_other_factories():
    assert isinstance(get_adapter(), F2DouyinAdapter)
    registry = CollectorRegistry()
    adapter = _mock_adapter(lambda _: httpx.Response(500))
    registry.register("offline", lambda: adapter)
    assert registry.get("offline") is adapter
    pacer = RequestPacer(0, 0)
    assert registry.get(pacer=pacer).pacer is pacer
    assert get_adapter(pacer=pacer).pacer is pacer
    registry.register("custom", F2DouyinAdapter)
    assert registry.get("custom", pacer=pacer).pacer is pacer
    with pytest.raises(CollectorError, match="Unknown collector adapter"):
        registry.get("missing")


@pytest.mark.parametrize("use_fallback", [False, True])
def test_smoke_prints_only_aggregate_results(monkeypatch, capsys, douyin_fixture, use_fallback):
    pages = douyin_fixture("pages")
    items = douyin_fixture("works")
    profile = pages["self_profile"]
    if use_fallback:
        profile["user"].pop("sec_uid")
        monkeypatch.setenv("DY_VAULT_SMOKE_SEC_UID", "example-account-own")
    else:
        monkeypatch.delenv("DY_VAULT_SMOKE_SEC_UID", raising=False)
    reply_sequence = iter(
        [
            profile,
            pages["session_bookmarks"],
            {"status_code": 0, "has_more": 0, "aweme_list": [items["h264"]]},
            {"status_code": 0, "has_more": 0, "aweme_list": []},
            pages["collections"],
            pages["collection_items"],
            {"status_code": 0, "aweme_detail": items["live"]},
        ]
    )
    def handler(request):
        if request.url.path.endswith("/favorite/"):
            assert request.url.params["sec_user_id"] == "example-account-own"
        return httpx.Response(200, json=next(reply_sequence))

    adapter = _mock_adapter(handler)
    monkeypatch.setattr("app.collectors.smoke.get_adapter", lambda: adapter)
    monkeypatch.setenv("DY_VAULT_SMOKE_COOKIE", "sessionid=offline-smoke-secret")
    monkeypatch.setattr(sys, "argv", ["smoke", "--aweme-id", items["live"]["aweme_id"]])
    assert smoke_main() == 0
    output = capsys.readouterr().out
    assert [json.loads(line)["scope"] for line in output.splitlines()] == [
        "session",
        "likes",
        "bookmarks",
        "collections",
        "collection_items",
        "work_detail",
    ]
    for private in (
        "offline-smoke-secret",
        "example-account-own",
        "7100099",
        "7100000000000000004",
        "周末见闻",
    ):
        assert private not in output


@pytest.mark.parametrize("source_type,response_field,request_field", [
    (4, "offset", "offset"), (1, "min_time", "max_time"), (3, "max_time", "min_time"),
])
async def test_creator_following_uses_source_specific_cursor_fields(
    credentials, source_type, response_field, request_field,
):
    creds = replace(credentials, sec_uid="account-demo", uid="123")
    calls = []

    def handler(request):
        assert request.url.path == "/aweme/v1/web/user/following/list/"
        assert request.url.params["sec_user_id"] == "account-demo"
        assert request.url.params["user_id"] == "123"
        assert request.url.params["source_type"] == str(source_type)
        calls.append(dict(request.url.params))
        return httpx.Response(200, json={
            "status_code": 0, "followings": [{"sec_uid": "example-user", "nickname": "Demo"}],
            "has_more": 1, response_field: 252, "total": 12,
        })

    adapter = _mock_adapter(handler)
    result = await adapter.fetch_user_following_page(creds, source_type=source_type)
    assert result.raw_page_meta["total"] == 12
    assert result.items[0].sec_uid == "example-user"
    with pytest.raises(CollectorError) as error:
        await adapter.fetch_user_following_page(creds, result.next_cursor, source_type=source_type)
    assert error.value.code == "CURSOR_LOOP_DETECTED"
    assert [call[request_field] for call in calls] == ["0", "252"]
    for field in {"offset", "min_time", "max_time"} - {request_field}:
        assert calls[1][field] == "0"


async def test_recent_following_rejects_zero_min_time(credentials):
    creds = replace(credentials, sec_uid="account-demo", uid="123")
    times = iter((252, 0))
    requested = []

    def handler(request):
        requested.append(request.url.params["max_time"])
        return httpx.Response(200, json={
            "status_code": 0,
            "followings": [{"sec_uid": "example-user", "nickname": "Demo"}],
            "has_more": 1,
            "min_time": next(times),
        })

    adapter = _mock_adapter(handler)
    first = await adapter.fetch_user_following_page(creds, source_type=1)
    with pytest.raises(CollectorError) as error:
        await adapter.fetch_user_following_page(creds, first.next_cursor, source_type=1)
    assert error.value.code == "CURSOR_LOOP_DETECTED"
    assert requested == ["0", "252"]


async def test_creator_profile_and_posts_use_guarded_f2_endpoints(douyin_fixture, credentials):
    item = douyin_fixture("works")["h264"]
    payloads = iter((
        {"status_code": 0, "user": {"sec_uid": "creator-demo", "aweme_count": 25, "secret": 1}},
        {"status_code": 0, "aweme_list": [{**item, "is_top": 1}], "max_cursor": 456, "has_more": 1},
        {"status_code": 0},
    ))
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.params["sec_user_id"] == "creator-demo"
        return httpx.Response(200, json=next(payloads))

    adapter = _mock_adapter(handler)
    profile = await adapter.fetch_user_profile(credentials, "creator-demo")
    assert profile.sec_uid == "creator-demo" and profile.aweme_count == 25 and profile.is_private
    posts = await adapter.fetch_user_posts_page(credentials, "creator-demo")
    assert posts.items[0].author_sec_uid != "creator-demo"
    assert posts.items[0].is_top and "is_top" not in posts.items[0].as_upsert_kwargs()["metadata"]
    with pytest.raises(CollectorError) as error:
        await adapter.fetch_user_posts_page(credentials, "creator-demo", posts.next_cursor)
    assert error.value.code == "INCOMPLETE_POST_PAGE"
    assert [request.url.path for request in requests] == [
        "/aweme/v1/web/user/profile/other/",
        "/aweme/v1/web/aweme/post/",
        "/aweme/v1/web/aweme/post/",
    ]


async def test_set_work_like_and_bookmark_use_csrf_and_signed_form_post(credentials):
    requests = []

    def handler(request):
        requests.append(request)
        if request.method == "HEAD":
            assert request.headers["x-secsdk-csrf-request"] == "1"
            assert request.headers["x-secsdk-csrf-version"]
            return httpx.Response(200, headers={"x-ware-csrf-token": "0,csrf-token-demo,1"})
        return httpx.Response(200, json={"status_code": 0})

    adapter = _mock_adapter(handler)
    await adapter.set_work_like(credentials, "7100000000000000001", liked=True)
    await adapter.set_work_like(credentials, "7100000000000000001", liked=False)
    await adapter.set_work_bookmark(credentials, "7100000000000000002", bookmarked=True, aweme_type=68)

    # First like sends HEAD + POST; second like reuses cached CSRF token for digg URL;
    # bookmark sends HEAD + POST for collect URL.
    assert [(req.method, req.url.path) for req in requests] == [
        ("HEAD", "/aweme/v1/web/commit/item/digg/"),
        ("POST", "/aweme/v1/web/commit/item/digg/"),
        ("POST", "/aweme/v1/web/commit/item/digg/"),
        ("HEAD", "/aweme/v1/web/aweme/collect/"),
        ("POST", "/aweme/v1/web/aweme/collect/"),
    ]
    like_on, like_off, collect_on = requests[1], requests[2], requests[4]
    assert like_on.content == b"aweme_id=7100000000000000001&item_type=0&type=1"
    assert like_off.content == b"aweme_id=7100000000000000001&item_type=0&type=0"
    assert collect_on.content == b"action=1&aweme_id=7100000000000000002&aweme_type=68"
    for post in (like_on, like_off, collect_on):
        assert post.url.params["a_bogus"]
        assert post.headers["x-secsdk-csrf-token"] == "csrf-token-demo"
        assert post.headers["x-tt-argus"] == "1"
        assert post.headers["content-type"] == "application/x-www-form-urlencoded; charset=UTF-8"
        assert post.headers["origin"] == "https://www.douyin.com"


async def test_set_work_interaction_rejects_local_ids_and_maps_unavailable(credentials):
    def handler(request):
        if request.method == "HEAD":
            return httpx.Response(200)
        return httpx.Response(200, json={"status_code": 2053, "status_msg": "作品已删除"})

    adapter = _mock_adapter(handler)
    with pytest.raises(CollectorError) as bad_id:
        await adapter.set_work_like(credentials, "local_0123456789abcdef", liked=True)
    assert bad_id.value.code == "INVALID_WORK_ID"

    with pytest.raises(ContentUnavailableError) as gone:
        await adapter.set_work_bookmark(credentials, "7100000000000000001", bookmarked=True)
    assert gone.value.availability == "deleted_upstream"
