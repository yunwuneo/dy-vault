from __future__ import annotations

import base64
import binascii
import hashlib
import inspect
import json
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from types import ModuleType
from typing import Any, NamedTuple
from urllib.parse import quote, unquote_to_bytes, urlencode

import httpx

from app.api.errors import AppError
from app.collectors.base import (
    MEDIA_REFERER,
    AccountCredentials,
    CollectedCollection,
    CollectedCreatorProfile,
    CollectedWork,
    PageResult,
    SessionHealth,
)
from app.collectors.classifier import classify_response
from app.collectors.errors import (
    CollectorError,
    ContentUnavailableError,
    CreatorUnavailableError,
    RateLimitedError,
    VerificationRequiredError,
)
from app.collectors.identifiers import validate_sec_uid
from app.collectors.normalizer import (
    normalize_aweme_item,
    normalize_collection_item,
    normalize_creator_profile,
    work_unavailability,
)
from app.collectors.pacer import CompositeRequestPacer, RequestPacer
from app.security import url_guard
from app.security.redaction import install_log_redaction
from app.storage.layout import validate_aweme_id

_CURSOR = re.compile(r"[0-9]{1,32}")
_MAX_TRACKED_SESSIONS = 32
_MAX_RESPONSE_BYTES = 16 * 1024 * 1024
_SELF_PROFILE_URL = f"{MEDIA_REFERER}aweme/v1/web/user/profile/self/"
_ITEM_DIGG_URL = f"{MEDIA_REFERER}aweme/v1/web/commit/item/digg/"
_AWEME_COLLECT_URL = f"{MEDIA_REFERER}aweme/v1/web/aweme/collect/"
_CSRF_VERSION = "1.2.22"
_CSRF_TTL_SECONDS = 600.0
_UNAVAILABLE_ACTION_STATUS_CODES = frozenset({2053, 2149})
_F2_LOCK = threading.Lock()


class _F2Primitives(NamedTuple):
    models: ModuleType
    endpoints: Any
    signer: Any
    user_agent: str
    gateway_headers: Any
    tokens: Any


_f2_primitives: _F2Primitives | None = None


def _load_f2() -> _F2Primitives:
    global _f2_primitives
    if _f2_primitives is None:
        with _F2_LOCK:
            if _f2_primitives is None:
                try:
                    from f2.apps.douyin import model
                    from f2.apps.douyin.api import DouyinAPIEndpoints
                    from f2.apps.douyin.utils import (
                        ABogusManager,
                        ClientConfManager,
                        GatewayHeaderManager,
                        TokenManager,
                        XBogusManager,
                    )

                    signer = (
                        ABogusManager if ClientConfManager.encryption() == "ab" else XBogusManager
                    )
                    primitives = _F2Primitives(
                        model,
                        DouyinAPIEndpoints,
                        signer,
                        ClientConfManager.user_agent(),
                        GatewayHeaderManager,
                        TokenManager,
                    )
                finally:
                    # F2 installs its own log handlers even if a later import fails.
                    install_log_redaction()
                _f2_primitives = primitives
    return _f2_primitives


def _cursor_number(value: Any) -> int | None:
    if type(value) is int and 0 <= value < 10**32:
        return value
    if isinstance(value, str) and _CURSOR.fullmatch(value):
        return int(value)
    return None


def _page_items(payload: dict[str, Any], items_field: str) -> tuple[bool, list[dict[str, Any]]]:
    more = payload.get("has_more")
    if type(more) not in (bool, int, str) or more not in (False, True, "0", "1"):
        raise CollectorError("Douyin returned an invalid has_more flag", code="INVALID_PAGE")
    has_more = more in (True, "1")
    items = payload.get(items_field)
    if items is None and items_field in payload and not has_more:
        items = []
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise CollectorError("Douyin returned an invalid page item list", code="INVALID_PAGE")
    return has_more, items


def _page[T](
    payload: dict[str, Any],
    items_field: str,
    cursor_field: str,
    current: int,
    normalize: Callable[[dict[str, Any]], T],
) -> PageResult[T]:
    has_more, items = _page_items(payload, items_field)
    cursor = _cursor_number(payload.get(cursor_field))
    if has_more:
        if cursor is None:
            raise CollectorError(
                "Douyin returned an invalid continuation cursor", code="INVALID_PAGE"
            )
        if cursor == current:
            raise CollectorError(
                "Douyin repeated the pagination cursor", code="CURSOR_LOOP_DETECTED"
            )

    meta: dict[str, Any] = {"has_more": has_more}
    if cursor is not None:
        meta[cursor_field] = cursor
    for key in ("status_code", "total_number", "min_cursor"):
        if (number := _cursor_number(payload.get(key))) is not None:
            meta[key] = number
    return PageResult(
        [normalize(item) for item in items],
        str(cursor) if has_more else None,
        has_more,
        meta,
    )


def _cursor_params(cursor: str | None, count: int, cursor_field: str) -> dict[str, int]:
    number = 0 if cursor is None else _cursor_number(cursor)
    if number is None:
        raise CollectorError("Invalid Douyin pagination cursor", code="INVALID_CURSOR")
    if type(count) is not int or count < 1:
        raise CollectorError("Page size must be a positive integer", code="INVALID_COUNT")
    return {cursor_field: number, "count": count}


def _normalize_work(raw: dict[str, Any], user_agent: str) -> CollectedWork:
    try:
        return normalize_aweme_item(raw, user_agent=user_agent)
    except ValueError:
        raise CollectorError("Douyin returned an invalid work ID", code="INVALID_WORK_ID") from None


def _identity_text(value: Any) -> str | None:
    if type(value) is int and value > 0:
        return str(value)
    return value if isinstance(value, str) and value.strip() else None


def _sec_uid(value: str, *, code: str = "INVALID_SEC_UID") -> str:
    try:
        return validate_sec_uid(value)
    except ValueError:
        raise CollectorError("A valid Douyin profile identifier is required", code=code) from None


def _following_cursor(cursor: str | None, source_type: int) -> dict[str, int]:
    if cursor is None:
        return {"offset": 0, "min_time": 0, "max_time": 0}
    try:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", cursor):
            raise ValueError
        data = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        if (not isinstance(data, dict) or set(data) != {"v", "st", "o", "min", "max"}
                or any(type(value) is not int or _cursor_number(value) is None for value in data.values())
                or data["v"] != 1 or data["st"] != source_type):
            raise ValueError
        return {"offset": data["o"], "min_time": data["min"], "max_time": data["max"]}
    except (ValueError, binascii.Error):
        raise CollectorError("Invalid following cursor", code="INVALID_CURSOR") from None


def _next_following_cursor(
    payload: dict[str, Any], current: dict[str, int], source_type: int,
) -> str:
    response_field, request_field = {
        4: ("offset", "offset"), 1: ("min_time", "max_time"), 3: ("max_time", "min_time"),
    }[source_type]
    value, previous = _cursor_number(payload.get(response_field)), current[request_field]
    if value is None or not (0 < value < previous if source_type == 1 and previous else value > previous):
        raise CollectorError("Douyin did not advance the following cursor", code="CURSOR_LOOP_DETECTED")
    outgoing = {"v": 1, "st": source_type, "o": 0, "min": 0, "max": 0}
    outgoing[{"offset": "o", "min_time": "min", "max_time": "max"}[request_field]] = value
    wire = json.dumps(outgoing, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(wire).decode().rstrip("=")


def _normalize_profile(user: dict[str, Any]) -> CollectedCreatorProfile:
    try:
        return normalize_creator_profile(user)
    except ValueError:
        raise CollectorError("Douyin returned an invalid profile identifier", code="INVALID_PROFILE") from None


async def _read_response_text(response: httpx.Response) -> str:
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
            raise CollectorError(
                "Douyin response exceeded the size limit",
                code="UPSTREAM_RESPONSE_TOO_LARGE",
                http_status=response.status_code,
            )
        body.extend(chunk)
    return body.decode(response.encoding or "utf-8", errors="replace")


class F2DouyinAdapter:
    name = "f2"

    def __init__(
        self,
        *,
        pacer: RequestPacer | CompositeRequestPacer | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        argus_threshold: int = 3,
    ) -> None:
        if type(argus_threshold) is not int or argus_threshold < 1:
            raise ValueError("Argus rejection threshold must be a positive integer")
        self.pacer = pacer if pacer is not None else RequestPacer()
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._argus_threshold = argus_threshold
        self._argus_streaks: OrderedDict[bytes, int] = OrderedDict()
        self._csrf_tokens: OrderedDict[tuple[bytes, str], tuple[str, float]] = OrderedDict()

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    def _get_or_create_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = url_guard.build_guarded_async_client(
                connect_timeout=15.0, read_timeout=15.0
            )
        return self._client

    def _get_signed_request(
        self,
        f2: _F2Primitives,
        user_agent: str,
        ms_token: str,
        endpoint_name: str,
        model_name: str,
        params: dict[str, Any],
        *,
        body: str = "",
        base_url: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        request_data = getattr(f2.models, model_name)(msToken=ms_token, **params).model_dump()
        # F2 joins values verbatim. Encode before signing so query separators stay literal.
        query = {key: quote(str(value), safe="-_.~") for key, value in request_data.items()}
        query["msToken"] = quote(unquote_to_bytes(ms_token), safe="-_.~")
        target_url = (
            base_url
            if base_url is not None
            else (
                _SELF_PROFILE_URL
                if endpoint_name == "SELF_PROFILE"
                else getattr(f2.endpoints, endpoint_name)
            )
        )
        if body and len(inspect.signature(f2.signer.model_2_endpoint).parameters) >= 4:
            return f2.signer.model_2_endpoint(user_agent, target_url, query, body), request_data
        return f2.signer.model_2_endpoint(user_agent, target_url, query), request_data

    @staticmethod
    def _parse_csrf_token(header_value: str | None) -> str | None:
        if not header_value:
            return None
        parts = [part.strip() for part in header_value.split(",")]
        if len(parts) > 1 and parts[1]:
            return parts[1]
        return next((part for part in parts if part), None)

    async def _fetch_csrf_token(
        self,
        session_key: bytes,
        base_url: str,
        base_headers: dict[str, str],
    ) -> str | None:
        cache_key = (session_key, base_url)
        now = time.monotonic()
        cached = self._csrf_tokens.get(cache_key)
        if cached is not None and cached[1] > now:
            self._csrf_tokens.move_to_end(cache_key)
            return cached[0]
        self._csrf_tokens.pop(cache_key, None)

        head_headers = {
            **base_headers,
            "Origin": MEDIA_REFERER.rstrip("/"),
            "x-secsdk-csrf-request": "1",
            "x-secsdk-csrf-version": _CSRF_VERSION,
        }
        try:
            if self._transport is None:
                validated = url_guard.sanitize_and_validate_url(
                    base_url,
                    allowed_domains=url_guard.DOUYIN_ALLOWED_DOMAINS,
                    upgrade_http=False,
                )
                client = self._get_or_create_client()
                response = await client.head(validated, headers=head_headers)
            else:
                async with httpx.AsyncClient(
                    transport=self._transport,
                    follow_redirects=False,
                    trust_env=False,
                    timeout=15.0,
                ) as client:
                    response = await client.head(base_url, headers=head_headers)
        except (AppError, httpx.RequestError, httpx.InvalidURL, UnicodeError):
            return None
        token = self._parse_csrf_token(response.headers.get("x-ware-csrf-token"))
        if token:
            self._csrf_tokens[cache_key] = (token, now + _CSRF_TTL_SECONDS)
            if len(self._csrf_tokens) > _MAX_TRACKED_SESSIONS * 2:
                self._csrf_tokens.popitem(last=False)
        return token

    async def _post_form_action(
        self,
        credentials: AccountCredentials,
        base_url: str,
        form_data: dict[str, str],
    ) -> dict[str, Any]:
        if not credentials.cookie_header:
            raise CollectorError("Douyin credentials are missing", code="MISSING_CREDENTIALS")
        body_str = urlencode(form_data)
        try:
            session_key = hashlib.sha256(credentials.cookie_header.encode("ascii")).digest()
            f2 = _load_f2()
            cookies = {name.lower(): value for name, value in credentials.cookies.items()}
            user_agent = credentials.user_agent or f2.user_agent
            ms_token = cookies.get("mstoken") or f2.tokens.gen_false_msToken()
            endpoint, _ = self._get_signed_request(
                f2,
                user_agent,
                ms_token,
                "",
                "BaseRequestModel",
                {},
                body=body_str,
                base_url=base_url,
            )
        except (ValueError, RuntimeError):
            raise CollectorError(
                "Could not prepare Douyin request", code="REQUEST_PREPARATION_FAILED"
            ) from None

        headers = {
            "Cookie": credentials.cookie_header,
            "User-Agent": user_agent,
            "Referer": MEDIA_REFERER,
            "Origin": MEDIA_REFERER.rstrip("/"),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept-Encoding": "identity",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
        }
        uifid = cookies.get("uifid") or cookies.get("uifid_temp")
        if uifid:
            headers["uifid"] = uifid
        headers = f2.gateway_headers.merge_headers(headers, credentials.cookie_header)
        async with self.pacer.request_slot():
            csrf_token = await self._fetch_csrf_token(session_key, base_url, headers)
            if csrf_token:
                headers["x-secsdk-csrf-token"] = csrf_token
            try:
                if self._transport is None:
                    endpoint = url_guard.sanitize_and_validate_url(
                        endpoint,
                        allowed_domains=url_guard.DOUYIN_ALLOWED_DOMAINS,
                        upgrade_http=False,
                    )
                    client = self._get_or_create_client()
                    async with client.stream(
                        "POST",
                        endpoint,
                        headers=headers,
                        content=body_str.encode("utf-8"),
                    ) as response:
                        body_text = await _read_response_text(response)
                else:
                    async with (
                        httpx.AsyncClient(
                            transport=self._transport,
                            follow_redirects=False,
                            trust_env=False,
                            timeout=15.0,
                        ) as client,
                        client.stream(
                            "POST",
                            endpoint,
                            headers=headers,
                            content=body_str.encode("utf-8"),
                        ) as response,
                    ):
                        body_text = await _read_response_text(response)
            except AppError as error:
                self._argus_streaks.pop(session_key, None)
                raise CollectorError("Douyin destination was blocked", code=error.code) from None
            except CollectorError:
                self._argus_streaks.pop(session_key, None)
                raise
            except (httpx.RequestError, httpx.InvalidURL, UnicodeError):
                self._argus_streaks.pop(session_key, None)
                self.pacer.record_throttle(1.3)
                raise CollectorError(
                    "Douyin request failed before a response was received",
                    code="UPSTREAM_NETWORK_ERROR",
                ) from None

            previous = self._argus_streaks.pop(session_key, 0)
            try:
                payload = classify_response(
                    response.status_code,
                    body_text,
                    response.headers,
                )
            except RateLimitedError as error:
                self._csrf_tokens.pop((session_key, base_url), None)
                self.pacer.record_throttle(1.6)
                if error.code == "ARGUS_REJECTED":
                    streak = previous + 1
                    self._argus_streaks[session_key] = streak
                    if len(self._argus_streaks) > _MAX_TRACKED_SESSIONS:
                        self._argus_streaks.popitem(last=False)
                    if streak >= self._argus_threshold:
                        raise VerificationRequiredError(
                            "Repeated Douyin Argus rejections require manual verification",
                            code="ARGUS_VERIFICATION_REQUIRED",
                            http_status=error.http_status,
                            upstream_status_code=error.upstream_status_code,
                        ) from None
                raise
            except CollectorError as error:
                if error.upstream_status_code in _UNAVAILABLE_ACTION_STATUS_CODES:
                    raise ContentUnavailableError(
                        "deleted_upstream",
                        f"status_code_{error.upstream_status_code}",
                        http_status=error.http_status,
                        upstream_status_code=error.upstream_status_code,
                    ) from None
                if error.code in {"UPSTREAM_HTTP_ERROR", "UPSTREAM_STATUS_ERROR", "INVALID_RESPONSE"}:
                    self.pacer.record_throttle(1.4)
                raise
            unavailable = work_unavailability(payload, has_playable_media=False)
            if unavailable is not None:
                raise ContentUnavailableError(
                    *unavailable,
                    raw_payload=payload,
                    http_status=response.status_code,
                    upstream_status_code=_cursor_number(payload.get("status_code")),
                )
            self.pacer.record_success()
            return payload

    async def _request(
        self,
        credentials: AccountCredentials,
        endpoint_name: str,
        model_name: str,
        *,
        method: str = "GET",
        expect_work_detail: bool = False,
        **params: Any,
    ) -> tuple[dict[str, Any], str]:
        if not credentials.cookie_header:
            raise CollectorError("Douyin credentials are missing", code="MISSING_CREDENTIALS")
        try:
            session_key = hashlib.sha256(credentials.cookie_header.encode("ascii")).digest()
            f2 = _load_f2()
            cookies = {name.lower(): value for name, value in credentials.cookies.items()}
            user_agent = credentials.user_agent or f2.user_agent
            # Supplying an offline placeholder avoids F2's network-backed model default.
            ms_token = cookies.get("mstoken") or f2.tokens.gen_false_msToken()
            endpoint, data = self._get_signed_request(
                f2, user_agent, ms_token, endpoint_name, model_name, params
            )
        except (ValueError, RuntimeError):
            raise CollectorError(
                "Could not prepare Douyin request", code="REQUEST_PREPARATION_FAILED"
            ) from None

        headers = {
            "Cookie": credentials.cookie_header,
            "User-Agent": user_agent,
            "Referer": MEDIA_REFERER,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept-Encoding": "identity",
            "Sec-Fetch-Site": "same-origin",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Dest": "empty",
        }
        uifid = cookies.get("uifid") or cookies.get("uifid_temp")
        if uifid:
            headers["uifid"] = uifid
        headers = f2.gateway_headers.merge_headers(headers, credentials.cookie_header)
        async with self.pacer.request_slot():
            try:
                if self._transport is None:
                    endpoint = url_guard.sanitize_and_validate_url(
                        endpoint,
                        allowed_domains=url_guard.DOUYIN_ALLOWED_DOMAINS,
                        upgrade_http=False,
                    )
                    client = self._get_or_create_client()
                    async with client.stream(
                        method, endpoint, headers=headers, json=data if method == "POST" else None
                    ) as response:
                        body_text = await _read_response_text(response)
                else:
                    async with (
                        httpx.AsyncClient(
                            transport=self._transport,
                            follow_redirects=False,
                            trust_env=False,
                            timeout=15.0,
                        ) as client,
                        client.stream(
                            method,
                            endpoint,
                            headers=headers,
                            json=data if method == "POST" else None,
                        ) as response,
                    ):
                        body_text = await _read_response_text(response)
            except AppError as error:
                self._argus_streaks.pop(session_key, None)
                raise CollectorError("Douyin destination was blocked", code=error.code) from None
            except CollectorError:
                self._argus_streaks.pop(session_key, None)
                raise
            except (httpx.RequestError, httpx.InvalidURL, UnicodeError):
                self._argus_streaks.pop(session_key, None)
                self.pacer.record_throttle(1.3)
                raise CollectorError(
                    "Douyin request failed before a response was received",
                    code="UPSTREAM_NETWORK_ERROR",
                ) from None

            previous = self._argus_streaks.pop(session_key, 0)
            try:
                payload = classify_response(
                    response.status_code,
                    body_text,
                    response.headers,
                    expect_work_detail=expect_work_detail,
                )
            except RateLimitedError as error:
                self.pacer.record_throttle(1.6)
                if error.code == "ARGUS_REJECTED":
                    streak = previous + 1
                    self._argus_streaks[session_key] = streak
                    if len(self._argus_streaks) > _MAX_TRACKED_SESSIONS:
                        self._argus_streaks.popitem(last=False)
                    if streak >= self._argus_threshold:
                        raise VerificationRequiredError(
                            "Repeated Douyin Argus rejections require manual verification",
                            code="ARGUS_VERIFICATION_REQUIRED",
                            http_status=error.http_status,
                            upstream_status_code=error.upstream_status_code,
                        ) from None
                raise
            except CollectorError as error:
                if error.code in {"UPSTREAM_HTTP_ERROR", "UPSTREAM_STATUS_ERROR", "INVALID_RESPONSE"}:
                    self.pacer.record_throttle(1.4)
                raise
            self.pacer.record_success()
            return payload, user_agent

    async def check_session(self, credentials: AccountCredentials) -> SessionHealth:
        profile, _ = await self._request(credentials, "SELF_PROFILE", "BaseRequestModel")
        user = profile.get("user")
        if _cursor_number(profile.get("status_code")) != 0 or not isinstance(user, dict):
            raise CollectorError(
                "Douyin did not confirm the session identity", code="INVALID_SESSION_RESPONSE"
            )
        sec_uid = _identity_text(user.get("sec_uid"))
        uid = _identity_text(user.get("uid"))
        if sec_uid is None and uid is None:
            raise CollectorError(
                "Douyin did not confirm the session identity", code="INVALID_SESSION_RESPONSE"
            )

        bookmarks, _ = await self._request(
            credentials, "USER_COLLECTION", "UserCollection", method="POST", count=1, cursor=0
        )
        if _cursor_number(bookmarks.get("status_code")) != 0 or bookmarks.get("aweme_list") is None:
            raise CollectorError(
                "Douyin did not confirm the session", code="INVALID_SESSION_RESPONSE"
            )
        _page(bookmarks, "aweme_list", "cursor", 0, lambda item: item)
        return SessionHealth(
            valid=True,
            sec_uid=sec_uid,
            uid=uid,
            nickname=_identity_text(user.get("nickname")),
        )

    async def _work_page(
        self,
        credentials: AccountCredentials,
        endpoint: str,
        model: str,
        cursor: str | None,
        count: int,
        *,
        cursor_field: str = "cursor",
        method: str = "GET",
        **extra: str,
    ) -> PageResult[CollectedWork]:
        params = _cursor_params(cursor, count, cursor_field)
        payload, ua = await self._request(
            credentials, endpoint, model, method=method, **params, **extra
        )
        return _page(
            payload,
            "aweme_list",
            cursor_field,
            params[cursor_field],
            lambda item: _normalize_work(item, ua),
        )

    async def fetch_likes_page(
        self, credentials: AccountCredentials, cursor: str | None = None, count: int = 18
    ) -> PageResult[CollectedWork]:
        sec_uid = (credentials.sec_uid or "").strip()
        if not sec_uid:
            raise CollectorError("Douyin likes require the account sec_uid", code="MISSING_SEC_UID")
        return await self._work_page(
            credentials,
            "USER_FAVORITE_A",
            "UserLike",
            cursor,
            count,
            cursor_field="max_cursor",
            sec_user_id=sec_uid,
        )

    async def fetch_bookmarks_page(
        self, credentials: AccountCredentials, cursor: str | None = None, count: int = 18
    ) -> PageResult[CollectedWork]:
        return await self._work_page(
            credentials, "USER_COLLECTION", "UserCollection", cursor, count, method="POST"
        )

    async def fetch_collections_page(
        self, credentials: AccountCredentials, cursor: str | None = None, count: int = 20
    ) -> PageResult[CollectedCollection]:
        params = _cursor_params(cursor, count, "cursor")
        payload, _ = await self._request(credentials, "USER_COLLECTS", "UserCollects", **params)
        return _page(
            payload, "collects_list", "cursor", params["cursor"], normalize_collection_item
        )

    async def fetch_collection_items_page(
        self,
        credentials: AccountCredentials,
        collection_remote_id: str,
        cursor: str | None = None,
        count: int = 18,
    ) -> PageResult[CollectedWork]:
        collection_remote_id = (collection_remote_id or "").strip()
        if not collection_remote_id:
            raise CollectorError("Douyin collection ID is required", code="MISSING_COLLECTION_ID")
        return await self._work_page(
            credentials,
            "USER_COLLECTS_VIDEO",
            "UserCollectsVideo",
            cursor,
            count,
            collects_id=collection_remote_id,
        )

    async def fetch_user_profile(
        self, credentials: AccountCredentials, sec_uid: str,
    ) -> CollectedCreatorProfile:
        sec_uid = _sec_uid(sec_uid)
        try:
            payload, _ = await self._request(
                credentials, "USER_DETAIL", "UserProfile", sec_user_id=sec_uid
            )
        except CollectorError as error:
            if error.code == "UPSTREAM_STATUS_ERROR" and error.upstream_status_code == 5:
                raise CreatorUnavailableError("not_found", code="CREATOR_UNSUPPORTED") from None
            raise
        user = payload.get("user")
        if not isinstance(user, dict) or not (user.get("sec_uid") or user.get("uid")):
            if _cursor_number(payload.get("status_code")) == 0:
                raise CreatorUnavailableError("not_found")
            raise CollectorError("Douyin did not confirm the creator identity", code="INVALID_PROFILE")
        if user.get("sec_uid") and user["sec_uid"] != sec_uid:
            raise CollectorError("Douyin returned a different creator", code="UNEXPECTED_SEC_UID")
        return _normalize_profile({**user, "sec_uid": sec_uid})

    async def fetch_user_posts_page(
        self, credentials: AccountCredentials, sec_uid: str,
        cursor: str | None = None, count: int = 18,
    ) -> PageResult[CollectedWork]:
        sec_uid = _sec_uid(sec_uid)
        params = _cursor_params(cursor, count, "max_cursor")
        if count > 35:
            raise CollectorError("Page size cannot exceed 35", code="INVALID_COUNT")
        payload, ua = await self._request(
            credentials, "USER_POST", "UserPost", sec_user_id=sec_uid, **params,
        )
        if params["max_cursor"] > 0 and "has_more" not in payload and "aweme_list" not in payload:
            raise CollectorError("Douyin returned an incomplete creator page", code="INCOMPLETE_POST_PAGE")
        return _page(payload, "aweme_list", "max_cursor", params["max_cursor"],
                     lambda item: _normalize_work(item, ua))

    async def fetch_user_following_page(
        self, credentials: AccountCredentials, cursor: str | None = None,
        count: int = 20, *, source_type: int = 4,
    ) -> PageResult[CollectedCreatorProfile]:
        if type(source_type) is not int or source_type not in {1, 3, 4}:
            raise CollectorError("Unsupported following sort", code="INVALID_SOURCE_TYPE")
        if type(count) is not int or not 1 <= count <= 50:
            raise CollectorError("Page size must be between 1 and 50", code="INVALID_COUNT")
        sec_uid = _sec_uid(credentials.sec_uid or "", code="MISSING_SEC_UID")
        uid = credentials.uid or ""
        if uid and not _CURSOR.fullmatch(uid):
            raise CollectorError("Invalid Douyin account UID", code="MISSING_SEC_UID")
        current = _following_cursor(cursor, source_type)
        try:
            payload, _ = await self._request(
                credentials, "USER_FOLLOWING", "UserFollowing", user_id=uid, sec_user_id=sec_uid,
                count=count, source_type=source_type, **current,
            )
        except CollectorError as error:
            if error.upstream_status_code == 2096:
                raise CollectorError(
                    "The following list is private", code="FOLLOWING_LIST_PRIVATE",
                    upstream_status_code=2096,
                ) from None
            raise
        has_more, users = _page_items(payload, "followings")
        next_cursor = _next_following_cursor(payload, current, source_type) if has_more else None
        return PageResult(
            [_normalize_profile(user) for user in users], next_cursor, has_more,
            {"total": _cursor_number(payload.get("total"))},
        )

    async def fetch_work_detail(
        self, credentials: AccountCredentials, aweme_id: str
    ) -> CollectedWork:
        try:
            validate_aweme_id(aweme_id)
        except ValueError:
            raise CollectorError("Invalid Douyin work ID", code="INVALID_WORK_ID") from None
        payload, ua = await self._request(
            credentials, "POST_DETAIL", "PostDetail", aweme_id=aweme_id, expect_work_detail=True
        )
        work = _normalize_work(payload["aweme_detail"], ua)
        if work.aweme_id != aweme_id:
            raise CollectorError("Douyin returned a different work", code="UNEXPECTED_WORK_ID")
        return work

    async def set_work_like(
        self, credentials: AccountCredentials, aweme_id: str, *, liked: bool
    ) -> None:
        try:
            validate_aweme_id(aweme_id)
        except ValueError:
            raise CollectorError("Invalid Douyin work ID", code="INVALID_WORK_ID") from None
        await self._post_form_action(
            credentials,
            _ITEM_DIGG_URL,
            {
                "aweme_id": aweme_id,
                "item_type": "0",
                "type": "1" if liked else "0",
            },
        )

    async def set_work_bookmark(
        self,
        credentials: AccountCredentials,
        aweme_id: str,
        *,
        bookmarked: bool,
        aweme_type: int = 0,
    ) -> None:
        try:
            validate_aweme_id(aweme_id)
        except ValueError:
            raise CollectorError("Invalid Douyin work ID", code="INVALID_WORK_ID") from None
        normalized_type = aweme_type if type(aweme_type) is int and aweme_type >= 0 else 0
        await self._post_form_action(
            credentials,
            _AWEME_COLLECT_URL,
            {
                "action": "1" if bookmarked else "0",
                "aweme_id": aweme_id,
                "aweme_type": str(normalized_type),
            },
        )
