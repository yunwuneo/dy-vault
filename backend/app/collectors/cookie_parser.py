from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import dataclass
from typing import Any, Literal

from app.collectors.base import AccountCredentials
from app.collectors.errors import CookieParseError

MAX_CREDENTIALS_BYTES = 512 * 1024
type CookieFormat = Literal[
    "auto", "header", "cookie_editor_json", "storage_state_json", "netscape_txt"
]

_FORMATS = {"auto", "header", "cookie_editor_json", "storage_state_json", "netscape_txt"}
_DOMAINS = {"douyin.com", ".douyin.com", "www.douyin.com", ".www.douyin.com"}
_API_PATH = "/aweme/v1/web/"
_RECOMMENDED_KEYS = ("sessionid", "sessionid_ss", "ttwid", "uifid", "msToken")
_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_OCTETS = r"[\x21\x23-\x3a\x3c-\x5b\x5d-\x7e]*"
_VALUE = re.compile(rf'{_OCTETS}|"{_OCTETS}"')
_HEADER_PREFIX = re.compile(r"^cookie: *", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_NETSCAPE_EXPIRATION = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")

type _CookieChoices = dict[str, tuple[tuple[bool, int], str]]


@dataclass(frozen=True)
class ParsedCredentials:
    credentials: AccountCredentials
    meta: dict[str, Any]
    detected_format: str


def _detect_format(text: str) -> str:
    starts = text.lstrip()
    if starts.startswith("["):
        return "cookie_editor_json"
    if starts.startswith("{"):
        return "storage_state_json"
    if starts.startswith("#") or "\t" in starts.partition("\n")[0]:
        return "netscape_txt"
    return "header"


def _cookie_pair(
    name: Any, value: Any, format_hint: str, line: int | None = None
) -> tuple[str, str]:
    if (
        not isinstance(name, str)
        or not _NAME.fullmatch(name)
        or not isinstance(value, str)
        or not _VALUE.fullmatch(value)
    ):
        raise CookieParseError(
            "Invalid cookie name or value", format_hint=format_hint, line_number=line
        )
    return name, value


def _header_cookies(text: str) -> dict[str, str]:
    text = text.strip(" \t\r\n")
    if _CONTROL.search(text):
        raise CookieParseError("Cookie header contains a control character", format_hint="header")
    text = _HEADER_PREFIX.sub("", text, count=1)
    cookies = {}
    for part in text.split(";"):
        if not part.strip(" "):
            continue
        name, separator, value = part.strip(" ").partition("=")
        if not separator:
            raise CookieParseError("Expected a cookie name and value", format_hint="header")
        name, value = _cookie_pair(name.rstrip(" "), value.lstrip(" "), "header")
        cookies[name] = value
    return cookies


def _expired(value: Any, now: float, format_hint: str, line: int | None = None) -> bool:
    if value is None:
        return False
    try:
        expires = float(value) if type(value) in (str, int, float) else math.nan
    except (ValueError, OverflowError):
        expires = math.nan
    if not math.isfinite(expires):
        raise CookieParseError(
            "Invalid cookie expiration", format_hint=format_hint, line_number=line
        )
    if format_hint == "netscape_txt":
        return expires > 0 and math.floor(expires) < now
    return 0 < expires < now


def _covers_api(path: Any) -> bool:
    if not isinstance(path, str) or not path.startswith("/"):
        return False
    # A prefix must match to a slash boundary, just as it does in a browser.
    return _API_PATH.startswith(path if path.endswith("/") else path + "/")


def _keep_cookie(
    choices: _CookieChoices, name: str, value: str, *, domain: str, path: str
) -> None:
    priority = (domain.lstrip(".") == "www.douyin.com", len(path))
    if name not in choices or priority >= choices[name][0]:
        choices[name] = (priority, value)


def _json_cookies(text: str, format_hint: str, now: float) -> dict[str, str]:
    invalid_line = None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        data = None
        invalid_line = getattr(exc, "lineno", None)
    if data is None:
        raise CookieParseError(
            "Invalid cookies JSON", format_hint=format_hint, line_number=invalid_line
        )
    if format_hint == "storage_state_json":
        data = data.get("cookies") if isinstance(data, dict) else None
    if not isinstance(data, list):
        raise CookieParseError("Expected a JSON cookie list", format_hint=format_hint)
    choices: _CookieChoices = {}
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get("domain"), str):
            raise CookieParseError("Invalid JSON cookie entry", format_hint=format_hint)
        domain = item["domain"].lower()
        path = item.get("path", "/")
        if domain not in _DOMAINS or not _covers_api(path):
            continue
        expires = item.get("expires")
        if expires is None:
            expires = item.get("expirationDate")
        if _expired(expires, now, format_hint):
            continue
        name, value = _cookie_pair(item.get("name"), item.get("value"), format_hint)
        _keep_cookie(choices, name, value, domain=domain, path=path)
    return {name: value for name, (_, value) in choices.items()}


def _netscape_cookies(text: str, now: float) -> dict[str, str]:
    format_hint = "netscape_txt"
    choices: _CookieChoices = {}
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if line.startswith("#HttpOnly_"):
            line = line.removeprefix("#HttpOnly_")
        elif not line.strip(" \t") or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 7:
            raise CookieParseError(
                "Expected seven Netscape cookie columns",
                format_hint=format_hint,
                line_number=number,
            )
        domain, subdomains, path, secure, expires, name, value = parts
        domain = domain.lower()
        if domain and domain not in _DOMAINS:
            continue
        if (
            not domain
            or not path.startswith("/")
            or subdomains.upper() not in {"TRUE", "FALSE"}
            or secure.upper() not in {"TRUE", "FALSE"}
            or not _NETSCAPE_EXPIRATION.fullmatch(expires)
            or any(_CONTROL.search(part) for part in parts)
        ):
            raise CookieParseError(
                "Invalid Netscape cookie attributes", format_hint=format_hint, line_number=number
            )
        if not _covers_api(path) or _expired(expires, now, format_hint, number):
            continue
        name, value = _cookie_pair(name, value, format_hint, number)
        _keep_cookie(choices, name, value, domain=domain, path=path)
    return {name: value for name, (_, value) in choices.items()}


def parse_credentials(
    raw: str | bytes,
    format: CookieFormat = "auto",
    *,
    user_agent: str | None = None,
    sec_uid: str | None = None,
    uid: str | None = None,
    now: float | None = None,
) -> ParsedCredentials:
    if format not in _FORMATS:
        raise CookieParseError("Unsupported cookie format", format_hint="auto")
    invalid_utf8 = False
    try:
        raw_bytes = raw.encode("utf-8") if isinstance(raw, str) else raw
        if len(raw_bytes) > MAX_CREDENTIALS_BYTES:
            raise CookieParseError("Cookie input exceeds 512 KiB", format_hint=format)
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeError:
        invalid_utf8 = True
    if invalid_utf8:
        raise CookieParseError("Cookie input must be UTF-8", format_hint=format)

    detected = _detect_format(text) if format == "auto" else format
    if user_agent is not None and not re.fullmatch(r"[\x20-\x7e]+", user_agent):
        raise CookieParseError("Invalid User-Agent header", format_hint=detected)
    timestamp = time.time() if now is None else now
    if detected == "header":
        cookies = _header_cookies(text)
    elif detected == "netscape_txt":
        cookies = _netscape_cookies(text, timestamp)
    else:
        cookies = _json_cookies(text, detected, timestamp)
    if not cookies:
        raise CookieParseError("No usable Douyin cookies were found", format_hint=detected)

    names = sorted(cookies)
    header = "; ".join(f"{name}={cookies[name]}" for name in names)
    lowercase_names = {name.lower() for name in names}
    return ParsedCredentials(
        credentials=AccountCredentials(header, cookies, user_agent, sec_uid, uid),
        meta={
            "present_keys": names,
            "missing_recommended_keys": [
                name for name in _RECOMMENDED_KEYS if name.lower() not in lowercase_names
            ],
            "cookie_count": len(cookies),
            "fingerprint_sha256_8": hashlib.sha256(header.encode("ascii")).hexdigest()[:8],
            "detected_format": detected,
        },
        detected_format=detected,
    )
