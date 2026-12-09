import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit

import httpx

from app.api.errors import AppError
from app.security.url_guard import (
    DOUYIN_ALLOWED_DOMAINS,
    build_guarded_async_client,
    sanitize_and_validate_url,
)

_SHARE_PUNCTUATION = "，。！？；：、…）】》〉」』〕］｝“”‘’"
_CANDIDATE = re.compile(rf"https?://[^\s<>\"')\]}}{_SHARE_PUNCTUATION}]+", re.IGNORECASE)
_AWEME_ID = re.compile(r"[0-9]{1,32}")
_WORK_PATH = re.compile(r"/(?:video|note|slides|share/(?:video|note))/([0-9]{1,32})/?")
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


@dataclass(frozen=True)
class ResolvedWorkUrl:
    aweme_id: str
    canonical_source_url: str


def _invalid_url() -> AppError:
    return AppError(422, "INVALID_URL", "Could not resolve a Douyin work URL")


def extract_candidate_url(raw_text: str) -> str:
    match = _CANDIDATE.search(raw_text)
    if match is None:
        raise _invalid_url()
    return match[0].rstrip(".,!?;")


def extract_aweme_id_from_url(url: str) -> tuple[str, str] | None:
    parsed = urlsplit(url)
    match = _WORK_PATH.fullmatch(parsed.path)
    if match:
        return match[1], urlunsplit(("https", parsed.netloc, parsed.path.rstrip("/"), "", ""))
    ids = parse_qs(parsed.query, keep_blank_values=True).get("modal_id", [])
    if len(ids) == 1 and _AWEME_ID.fullmatch(ids[0]):
        return ids[0], urlunsplit(("https", parsed.netloc, parsed.path, f"modal_id={ids[0]}", ""))
    return None


async def _follow_redirects(
    initial_url: str, client: httpx.AsyncClient, max_redirects: int
) -> ResolvedWorkUrl:
    url = initial_url
    for _ in range(max_redirects):
        try:
            async with client.stream("GET", url, follow_redirects=False) as response:
                location = (
                    response.headers.get("location")
                    if response.status_code in _REDIRECT_STATUSES
                    else None
                )
        except httpx.RequestError:
            raise _invalid_url() from None
        if not location:
            break
        # urljoin may normalize control characters before the URL policy sees them.
        if any(character.isspace() or not character.isprintable() for character in location):
            raise AppError(403, "SSRF_BLOCKED", "Invalid redirect destination")
        try:
            next_url = urljoin(url, location)
        except ValueError:
            raise AppError(403, "SSRF_BLOCKED", "Invalid redirect destination") from None
        url = sanitize_and_validate_url(next_url, allowed_domains=DOUYIN_ALLOWED_DOMAINS)
        if work := extract_aweme_id_from_url(url):
            return ResolvedWorkUrl(*work)
    raise _invalid_url()


async def resolve_douyin_work_url(
    raw_text: str, *, client: httpx.AsyncClient | None = None, max_redirects: int = 5
) -> ResolvedWorkUrl:
    url = sanitize_and_validate_url(
        extract_candidate_url(raw_text), allowed_domains=DOUYIN_ALLOWED_DOMAINS
    )
    if work := extract_aweme_id_from_url(url):
        return ResolvedWorkUrl(*work)
    if not 0 <= max_redirects <= 5:
        raise ValueError("max_redirects must be between 0 and 5")
    if client is not None:
        return await _follow_redirects(url, client, max_redirects)
    async with build_guarded_async_client(connect_timeout=5.0, read_timeout=10.0) as guarded_client:
        return await _follow_redirects(url, guarded_client, max_redirects)
