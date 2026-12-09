from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

from app.collectors.errors import (
    CollectorError,
    ContentUnavailableError,
    RateLimitedError,
    SessionExpiredError,
    VerificationRequiredError,
)
from app.collectors.normalizer import work_unavailability

_AUTH_CODES = {401, 2483}
_CHALLENGE_CODES = {8, 2154, 2156, 10000, 10001}
_CHALLENGE_KEYS = {"verify_ticket", "verify_center_decision_conf", "captcha", "verify_page"}
_CONTROL_NODES = {"data", "extra", "verify_data"}
_CHALLENGE_MARKERS = re.compile(r"verify_ticket|verify_center|captcha|verify_page", re.IGNORECASE)
_HTML_CHALLENGE_MARKERS = re.compile(r"secsdk|ttwid|bdturing|_wafchallengeid", re.IGNORECASE)
_LOGIN_MARKERS = re.compile(
    r"未登录|未登陆|登录失效|登录已过期|登录过期|需要登录|请先登录|请登录|重新登录"
    r"|not[ _-]?logg?ed[ _-]?in|login[ _-]?required|please[ _-]?(?:log[ _-]?in|login)"
    r"|session[ _-]?expired|login[ _-]?expired|unauthorized",
    re.IGNORECASE,
)
_ARGUS_MARKERS = re.compile(r"\b(?:ArgusSecurityPlugin|x-tt-argus)\b", re.IGNORECASE)
_INTEGER = re.compile(r"-?[0-9]{1,19}")


def _upstream_code(value: Any) -> int | None:
    if type(value) is int:
        return value
    if isinstance(value, str) and _INTEGER.fullmatch(value):
        return int(value)
    return None


def is_argus_rejection(status_code: int, body_text: str) -> bool:
    return status_code == 403 and _ARGUS_MARKERS.search(body_text) is not None


def _retry_after(headers: Mapping[str, str] | None) -> float | None:
    value = next(
        (value for name, value in (headers or {}).items() if name.lower() == "retry-after"), None
    )
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            retry_at = retry_at.replace(tzinfo=retry_at.tzinfo or UTC)
            seconds = (retry_at - datetime.now(UTC)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    return max(0.0, seconds) if math.isfinite(seconds) else None


def _has_challenge(payload: dict[str, Any]) -> bool:
    pending = [payload]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            for name, value in node.items():
                name = name.lower()
                if name in _CHALLENGE_KEYS and value:
                    return True
                if name in _CONTROL_NODES and isinstance(value, (dict, list)):
                    pending.append(value)
        elif isinstance(node, list):
            pending.extend(item for item in node if isinstance(item, (dict, list)))
    return False


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _logged_out(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"false", "0"}
    return value is False or type(value) is int and value == 0


def _invalid_json_constant(_: str) -> Any:
    raise ValueError("Invalid JSON numeric constant")


def _finite_json_number(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Invalid JSON number")
    return number


def classify_response(
    status_code: int,
    body_text: str,
    headers: Mapping[str, str] | None = None,
    *,
    expect_work_detail: bool = False,
) -> dict[str, Any]:
    if status_code == 401:
        raise SessionExpiredError(
            "Douyin session expired", code="SESSION_EXPIRED", http_status=status_code
        )
    if status_code == 429:
        raise RateLimitedError(
            "Douyin rate limit reached",
            code="RATE_LIMITED",
            http_status=status_code,
            retry_after_seconds=_retry_after(headers),
        )

    body_text = body_text.removeprefix("\ufeff")
    try:
        raw = json.loads(
            body_text, parse_constant=_invalid_json_constant, parse_float=_finite_json_number
        )
    except (ValueError, RecursionError):
        raw = None
    payload = raw if isinstance(raw, dict) else None
    upstream_code = None
    codes = ()
    if payload is not None:
        envelope = (payload, _mapping(payload.get("data")))
        statuses = [_upstream_code(node.get("status_code")) for node in envelope]
        upstream_code = next((code for code in statuses if code is not None), None)
        codes = (*statuses, *(_upstream_code(node.get("error_code")) for node in envelope))
        messages = " ".join(
            node[key]
            for node in envelope
            for key in ("status_msg", "status_message", "message", "msg", "error", "error_code")
            if isinstance(node.get(key), str)
        )
        challenge = _has_challenge(payload) or _CHALLENGE_MARKERS.search(messages)
        logged_out = any(
            _logged_out(node.get(key))
            for node in envelope
            for key in ("is_login", "is_logged_in")
        )
    else:
        messages = body_text
        challenge = _CHALLENGE_MARKERS.search(body_text) or (
            body_text.lstrip().startswith("<") and _HTML_CHALLENGE_MARKERS.search(body_text)
        )
        logged_out = False
    auth_code = next((code for code in codes if code in _AUTH_CODES), None)
    challenge_code = next((code for code in codes if code in _CHALLENGE_CODES), None)
    if auth_code is None and (challenge_code is not None or challenge):
        raise VerificationRequiredError(
            "Douyin requires manual verification",
            code="VERIFICATION_REQUIRED",
            http_status=status_code,
            upstream_status_code=challenge_code if challenge_code is not None else upstream_code,
        )
    if auth_code is not None or logged_out or _LOGIN_MARKERS.search(messages):
        raise SessionExpiredError(
            "Douyin session expired",
            code="SESSION_EXPIRED",
            http_status=status_code,
            upstream_status_code=auth_code if auth_code is not None else upstream_code,
        )
    if status_code == 403 or not body_text.strip():
        if is_argus_rejection(status_code, body_text):
            message, code = "Douyin Argus gateway rejected the request", "ARGUS_REJECTED"
        elif status_code == 403:
            message, code = "Douyin gateway rejected the request", "GATEWAY_REJECTED"
        else:
            message, code = "Douyin returned an empty response", "EMPTY_RESPONSE"
        raise RateLimitedError(
            message,
            code=code,
            http_status=status_code,
            upstream_status_code=upstream_code,
            retry_after_seconds=_retry_after(headers),
        )

    if not 200 <= status_code < 300:
        raise CollectorError(
            "Douyin returned an unexpected HTTP status",
            code="UPSTREAM_HTTP_ERROR",
            http_status=status_code,
            upstream_status_code=upstream_code,
        )
    if payload is None:
        raise CollectorError(
            "Douyin response was not a JSON object",
            code="INVALID_RESPONSE",
            http_status=status_code,
        )

    detail = payload.get("aweme_detail")
    business_error = next((code for code in codes if code not in (None, 0)), None)
    if expect_work_detail:
        unavailable = work_unavailability(_mapping(detail), envelope=payload)
        if (
            unavailable is None
            and detail in (None, {})
            and upstream_code == 0
            and business_error is None
        ):
            unavailable = ("deleted_upstream", "missing_aweme_detail")
        if unavailable is not None:
            raise ContentUnavailableError(
                *unavailable,
                raw_payload=payload,
                http_status=status_code,
                upstream_status_code=upstream_code,
            )
    if business_error is not None or any(
        node.get("status_code") is not None and _upstream_code(node["status_code"]) is None
        for node in envelope
    ):
        raise CollectorError(
            "Douyin returned an unexpected business status",
            code="UPSTREAM_STATUS_ERROR",
            http_status=status_code,
            upstream_status_code=business_error,
        )
    if expect_work_detail and (not isinstance(detail, dict) or not detail):
        raise CollectorError(
            "Douyin work detail was not a JSON object",
            code="INVALID_RESPONSE",
            http_status=status_code,
            upstream_status_code=upstream_code,
        )
    return payload
