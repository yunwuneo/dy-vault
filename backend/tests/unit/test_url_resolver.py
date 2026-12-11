import httpx
import pytest

from app.api.errors import AppError
from app.services.url_resolver import (
    ResolvedCreatorUrl,
    ResolvedWorkUrl,
    extract_candidate_url,
    extract_sec_uid_from_url,
    resolve_douyin_creator_url,
    resolve_douyin_work_url,
)


@pytest.mark.parametrize(
    "punctuation", ["）。复制此消息", "，欢迎", "】", ")复制", "]复制", "！", "…"]
)
def test_extract_link_from_share_text(punctuation):
    assert extract_candidate_url(f"3.22 打开抖音 https://v.douyin.com/demo{punctuation}") == (
        "https://v.douyin.com/demo"
    )


@pytest.mark.parametrize("path", ["/video", "/note", "/slides", "/share/video", "/share/note"])
async def test_direct_work_links_need_no_network(path):
    def no_network(_request):
        pytest.fail("Direct work links must skip network requests")

    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as client:
        work = await resolve_douyin_work_url(
            f"http://www.douyin.com{path}/123/?share=tracking#fragment", client=client
        )
    assert work == ResolvedWorkUrl("123", f"https://www.douyin.com{path}/123")


async def test_modal_id_retains_only_required_query():
    work = await resolve_douyin_work_url(
        "https://www.douyin.com/discover?foo=bar&modal_id=123&tag=x"
    )
    assert work == ResolvedWorkUrl("123", "https://www.douyin.com/discover?modal_id=123")


class _UnreadableBody(httpx.AsyncByteStream):
    def __init__(self):
        self.closed = False

    async def __aiter__(self):
        pytest.fail("Resolver must leave response bodies unread")
        yield b""

    async def aclose(self):
        self.closed = True


async def test_short_link_streams_and_checks_relative_and_absolute_redirects():
    bodies = []
    targets = iter(["/next/", "//www.iesdouyin.com/share/video/321?tracking=anything"])
    urls = []

    def handler(request):
        urls.append(str(request.url))
        body = _UnreadableBody()
        bodies.append(body)
        return httpx.Response(302, headers={"location": next(targets)}, stream=body)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=True
    ) as client:
        work = await resolve_douyin_work_url("http://v.douyin.com/demo/", client=client)
    assert urls == ["https://v.douyin.com/demo/", "https://v.douyin.com/next/"]
    assert work == ResolvedWorkUrl("321", "https://www.iesdouyin.com/share/video/321")
    assert all(body.closed for body in bodies)


async def test_redirect_limit():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(302, headers={"location": f"/hop/{len(requests)}"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(AppError) as error:
            await resolve_douyin_work_url("https://v.douyin.com/demo/", client=client)
    assert error.value.code == "INVALID_URL"
    assert len(requests) == 5


@pytest.mark.parametrize(
    "location",
    [
        "https://evil-douyin.com/video/123",
        "https://127.0.0.1/video/123",
        "https://douyin.com:444/video/123",
    ],
)
async def test_redirect_target_must_pass_policy(location):
    responses = []

    def handler(request):
        responses.append(request)
        return httpx.Response(302, headers={"location": location})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(AppError) as error:
            await resolve_douyin_work_url("https://v.douyin.com/demo/", client=client)
    assert len(responses) == 1
    assert error.value.code == "SSRF_BLOCKED"


@pytest.mark.parametrize(
    "suffix",
    [
        "/video/123extra",
        "/video/123/extra",
        "/video/１２３",
        "/video/" + "1" * 33,
        "/discover?modal_id=1&modal_id=2",
    ],
)
async def test_malformed_work_id_and_terminal_response(suffix):
    body = _UnreadableBody()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=body))
    ) as client:
        with pytest.raises(AppError) as error:
            await resolve_douyin_work_url("https://www.douyin.com" + suffix, client=client)
    assert error.value.code == "INVALID_URL"
    assert body.closed


@pytest.mark.parametrize("url", [
    "https://www.douyin.com/video/123?sec_uid=sharer",
    "https://www.douyin.com/?modal_id=123&sec_uid=sharer",
    "https://www.douyin.com/share/user/self",
    "https://www.douyin.com/user/%2Fexample",
    "https://www.douyin.com/user?sec_uid=one&sec_uid=two",
    "https://somewhere.example/user/example",
])
def test_creator_identifier_excludes_ambiguous_or_untrusted_urls(url):
    assert extract_sec_uid_from_url(url) is None


async def test_creator_short_link_does_not_accept_the_video_sharer():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(302, headers={
            "location": "https://www.douyin.com/share/video/123?sec_uid=some-user",
        })

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(AppError) as error:
            await resolve_douyin_creator_url("https://v.douyin.com/demo/", client=client)
    assert error.value.code == "INVALID_CREATOR_URL"
    assert len(requests) == 1 and "cookie" not in requests[0].headers


async def test_creator_direct_links_and_bare_sec_uid():
    sec_uid = "MS4wLjAB" + "a" * 20
    expected = ResolvedCreatorUrl(sec_uid, f"https://www.douyin.com/user/{sec_uid}")
    assert await resolve_douyin_creator_url(sec_uid) == expected
    assert await resolve_douyin_creator_url(
        f"打开抖音 http://www.iesdouyin.com/share/user/{sec_uid}/?source=example"
    ) == expected
    for text in ("123456789123456789", "some-username"):
        with pytest.raises(AppError, match="Douyin creator"):
            await resolve_douyin_creator_url(text)
