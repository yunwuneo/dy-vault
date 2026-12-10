import logging
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote

_MASK = "[REDACTED]"
_HEADERS = {"cookie", "set-cookie", "authorization", "x-api-key", "x-dy-vault-signature"}
_FIELDS = {
    "sessionid",
    "sessionid_ss",
    "sid_tt",
    "sid_guard",
    "uid_tt",
    "uid_tt_ss",
    "sid_ucp_v1",
    "ssid_ucp_v1",
    "ttwid",
    "uifid",
    "mstoken",
    "odin_tt",
    "passport_csrf_token",
    "passport_auth_status",
    "passport_auth_status_ss",
    "s_v_web_id",
    "csrf_session_id",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "apikey",
    "password",
    "admin_password",
    "admin_password_hash",
    "secret_key",
    "credentials_enc",
    "signing_secret",
    "bot_token",
    "device_key",
    "bark_key",
    "webhook_key",
    "webhook_url",
    "config_enc",
    "dy_vault_session",
}
_SENSITIVE = _HEADERS | _FIELDS
_HEADER_NAMES = "|".join(sorted(_HEADERS))
_FIELD_NAMES = "|".join(sorted(_FIELDS))
_SENSITIVE_NAMES = f"{_HEADER_NAMES}|{_FIELD_NAMES}"
_KEY = rf"""(?<![\w-])(?:b(?=["']))?(?P<quote>["']?)(?:{_SENSITIVE_NAMES})(?P=quote)"""
_QUOTED_VALUE = r"""(?:"(?:\\[\s\S]|[^"\\])*+"|'(?:\\[\s\S]|[^'\\])*+')"""
_UNQUOTED_VALUE = re.escape(_MASK) + r"""|[^\s&;'"}\])]+"""

_QUOTED_PAIR = re.compile(
    rf"(?P<key>{_KEY}[ \t]*(?::\s*|=[ \t]*)b?)(?P<value>{_QUOTED_VALUE})",
    re.IGNORECASE,
)
_TUPLE_HEADER = re.compile(
    rf"""(?P<key>\(\s*b?(?P<quote>["'])(?:{_HEADER_NAMES})(?P=quote)\s*,\s*b?)"""
    rf"(?P<value>{_QUOTED_VALUE})(?=\s*(?:,\s*)?\))",
    re.IGNORECASE,
)
_MAPPING_PAIR = re.compile(rf"(?P<key>{_KEY}[ \t]*(?::\s*|=[ \t]*))\{{", re.IGNORECASE)
_NON_STRING_FIELD = re.compile(
    rf"""(?P<key>(?P<quote>["'])(?:{_SENSITIVE_NAMES})(?P=quote)[ \t]*:[ \t]*)"""
    r"""(?!b["'])[^"' \t\r\n][^\r\n]*""",
    re.IGNORECASE,
)
_HEADER_LINE = re.compile(
    rf"(?P<key>(?<![\w-])(?:{_HEADER_NAMES})[ \t]*:[ \t]*)[^\r\n]*"
    r"(?:\r?\n[ \t]+[^\r\n]*)*",
    re.IGNORECASE,
)
_ASSIGNMENT = re.compile(
    rf"(?P<key>(?<![\w-])(?:{_SENSITIVE_NAMES})[ \t]*=[ \t]*)(?:{_UNQUOTED_VALUE})",
    re.IGNORECASE,
)
_UNQUOTED_FIELD = re.compile(
    rf"(?P<key>(?<![\w-])(?:{_FIELD_NAMES})[ \t]*:[ \t]*)(?P<value>[^\r\n]+)",
    re.IGNORECASE,
)
# Include percent-encoded field names found in request targets.
_QUERY_PAIR = re.compile(
    rf"(?P<key>[?&][^=?&#\s]+=)(?P<value>{_QUOTED_VALUE}|{_UNQUOTED_VALUE})"
)
_BEARER = re.compile(r"(?P<prefix>\bBearer[ \t\r\n]+)\S+", re.IGNORECASE)
_QUERY_SECRETS = _SENSITIVE | {"key", "secret", "sign", "x-signature", "signature", "x-bogus", "a_bogus"}
_NOTIFICATION_URL_SECRETS = (
    re.compile(r"(/bot)[0-9]{5,20}(?::|%3a)[A-Za-z0-9_-]+", re.IGNORECASE),
    re.compile(r"""(/open-apis/bot/v2/hook/)[^/?#\s"']+""", re.IGNORECASE),
    re.compile(r"""(https?://api\.day\.app/)(?!push(?:/|\?|#|$))[^/?#\s"']+""", re.IGNORECASE),
)
_API_TOKEN = re.compile(r"dyv_[A-Za-z0-9_-]+")


def _mask_quoted(match: re.Match[str]) -> str:
    quote = match["value"][0]
    return f"{match['key']}{quote}{_MASK}{quote}"


def _mask_query(match: re.Match[str]) -> str:
    if unquote(match["key"][1:-1]).lower() in _QUERY_SECRETS:
        if match["value"][0] in "\"'":
            return _mask_quoted(match)
        return match["key"] + _MASK
    return match[0]


def _mapping_end(value: str, start: int) -> int:
    depth = 1
    quote = ""
    escaped = False
    for index in range(start, len(value)):
        character = value[index]
        if quote:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == quote:
                quote = ""
        elif character in "\"'":
            quote = character
        elif character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if not depth:
                return index + 1
    return len(value)


def _redact_mapping_values(value: str) -> str:
    parts = []
    end = 0
    while match := _MAPPING_PAIR.search(value, end):
        # Scan balanced braces once, including nested objects and quoted braces.
        quote = match["quote"] or '"'
        parts.extend((value[end : match.start()], match["key"], f"{quote}{_MASK}{quote}"))
        end = _mapping_end(value, match.end())
    if not parts:
        return value
    parts.append(value[end:])
    return "".join(parts)


def redact_text(value: str) -> str:
    value = _TUPLE_HEADER.sub(_mask_quoted, value)
    value = _redact_mapping_values(value)
    value = _QUOTED_PAIR.sub(_mask_quoted, value)
    value = _NON_STRING_FIELD.sub(lambda match: match["key"] + _MASK, value)
    value = _BEARER.sub(lambda match: match["prefix"] + _MASK, value)
    value = _HEADER_LINE.sub(lambda match: match["key"] + _MASK, value)
    value = _UNQUOTED_FIELD.sub(lambda match: match["key"] + _MASK, value)
    value = _QUERY_PAIR.sub(_mask_query, value)
    value = _ASSIGNMENT.sub(lambda match: match["key"] + _MASK, value)
    for pattern in _NOTIFICATION_URL_SECRETS:
        value = pattern.sub(lambda match: match[1] + _MASK, value)
    return _API_TOKEN.sub(_MASK, value)


def _decode_bytes(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="replace")
    return value


def redact_mapping(value: Any) -> Any:
    value = _decode_bytes(value)
    if isinstance(value, Mapping):
        result = {}
        for raw_key, item in value.items():
            key = _decode_bytes(raw_key)
            if isinstance(key, str) and key.lower() in _SENSITIVE:
                result[key] = _MASK
            else:
                safe_key = redact_text(key) if isinstance(key, str) else key
                result[safe_key] = redact_mapping(item)
        return result
    if isinstance(value, list):
        return [redact_mapping(item) for item in value]
    if isinstance(value, tuple):
        if len(value) == 2:
            header = _decode_bytes(value[0])
            if isinstance(header, str) and header.lower() in _HEADERS:
                return (header, _MASK)
        return tuple(redact_mapping(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return type(value)(redact_mapping(item) for item in value)
    if isinstance(value, str):
        return redact_text(value)
    return value


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if (
            record.name == "uvicorn.access"
            and isinstance(record.args, tuple)
            and len(record.args) == 5
        ):
            record.msg = redact_text(str(record.msg))
            record.args = tuple(
                redact_text(item) if isinstance(item, str) else item for item in record.args
            )
        else:
            try:
                message = record.getMessage()
            except (TypeError, ValueError):
                message = "Could not format log message"
            record.msg = redact_text(message)
            record.args = ()
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        record.exc_info = None
        if record.stack_info:
            record.stack_info = redact_text(record.stack_info)
        return True


def install_log_redaction() -> None:
    targets = {logging.lastResort}
    for logger in [logging.getLogger(), *list(logging.Logger.manager.loggerDict.values())]:
        if isinstance(logger, logging.Logger):
            targets.add(logger)
            targets.update(logger.handlers)
    for target in targets:
        if target is not None and not any(
            isinstance(item, RedactingFilter) for item in target.filters
        ):
            target.addFilter(RedactingFilter())
