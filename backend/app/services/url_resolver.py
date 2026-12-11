import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit

import httpx

from app.api.errors import AppError
from app.collectors.identifiers import validate_sec_uid
from app.security.url_guard import (
    DOUYIN_ALLOWED_DOMAINS,
    build_guarded_async_client,
    sanitize_and_validate_url,
)

_SHARE_PUNCTUATION = "，。！？；：、…）】》〉」』〕］｝“”‘’"
_CANDIDATE = re.compile(rf"https?://[^\s<>\"')\]}}{_SHARE_PUNCTUATION}]+", re.IGNORECASE)
_AWEME_ID = re.compile(r"[0-9]{1,32}")
_WORK_PATH = re.compile(r"/(?:video|note|slides|share/(?:video|note))/([0-9]{1,32})/?")
_CREATOR_PATH = re.compile(r"/(?:user|share/user)/([A-Za-z0-9_-]{1,256})/?")
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


@dataclass(frozen=True)
class ResolvedWorkUrl:
    aweme_id: str
    canonical_source_url: str


@dataclass(frozen=True)
class ResolvedCreatorUrl:
    sec_uid: str
    canonical_profile_url: str


def _invalid_creator_url() -> AppError:
    return AppError(422, "INVALID_CREATOR_URL", "Could not resolve a Douyin creator URL or sec_uid")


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
    initial_url: str,
    client: httpx.AsyncClient,
    max_redirects: int,
    extractor: Callable[[str], tuple[str, str] | None],
    invalid_error: Callable[[], AppError],
) -> tuple[str, str]:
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
            raise invalid_error() from None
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
        if result := extractor(url):
            return result
    raise invalid_error()


async def resolve_douyin_work_url(
    raw_text: str, *, client: httpx.AsyncClient | None = None, max_redirects: int = 5
) -> ResolvedWorkUrl:
    url = sanitize_and_validate_url(
        extract_candidate_url(raw_text), allowed_domains=DOUYIN_ALLOWED_DOMAINS
    )
    return ResolvedWorkUrl(
        *await _resolve_url(url, client, max_redirects, extract_aweme_id_from_url, _invalid_url)
    )


def extract_sec_uid_from_url(url: str) -> tuple[str, str] | None:
    try:
        url = sanitize_and_validate_url(url, allowed_domains=DOUYIN_ALLOWED_DOMAINS)
    except AppError:
        return None
    if extract_aweme_id_from_url(url) is not None:
        return None
    parsed = urlsplit(url)
    if match := _CREATOR_PATH.fullmatch(parsed.path):
        value = match[1]
    elif parsed.path.rstrip("/") in {"", "/user", "/share/user"} or parsed.path.startswith(
        "/web/user/"
    ):
        query = parse_qs(parsed.query, keep_blank_values=True)
        values = query.get("sec_uid", query.get("sec_user_id", []))
        if len(values) != 1:
            return None
        value = values[0]
    else:
        return None
    try:
        sec_uid = validate_sec_uid(value)
    except ValueError:
        return None
    return sec_uid, f"https://www.douyin.com/user/{sec_uid}"


async def resolve_douyin_creator_url(
    raw_text: str, *, client: httpx.AsyncClient | None = None, max_redirects: int = 5
) -> ResolvedCreatorUrl:
    if not re.search(r"https?://", raw_text, re.IGNORECASE):
        try:
            sec_uid = validate_sec_uid(raw_text, require_prefix=True)
        except ValueError:
            raise _invalid_creator_url() from None
        return ResolvedCreatorUrl(sec_uid, f"https://www.douyin.com/user/{sec_uid}")
    try:
        candidate = extract_candidate_url(raw_text)
    except AppError:
        raise _invalid_creator_url() from None
    url = sanitize_and_validate_url(candidate, allowed_domains=DOUYIN_ALLOWED_DOMAINS)
    return ResolvedCreatorUrl(
        *await _resolve_url(
            url, client, max_redirects, _extract_profile_redirect, _invalid_creator_url
        )
    )


def _extract_profile_redirect(url: str) -> tuple[str, str] | None:
    if extract_aweme_id_from_url(url) is not None:
        raise _invalid_creator_url()
    return extract_sec_uid_from_url(url)


async def _resolve_url(
    url: str,
    client: httpx.AsyncClient | None,
    max_redirects: int,
    extractor: Callable[[str], tuple[str, str] | None],
    invalid_error: Callable[[], AppError],
) -> tuple[str, str]:
    if result := extractor(url):
        return result
    if not 0 <= max_redirects <= 5:
        raise ValueError("max_redirects must be between 0 and 5")
    if client is not None:
        return await _follow_redirects(url, client, max_redirects, extractor, invalid_error)
    async with build_guarded_async_client(connect_timeout=5.0, read_timeout=10.0) as guarded:
        return await _follow_redirects(url, guarded, max_redirects, extractor, invalid_error)
