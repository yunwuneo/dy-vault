"""Identifiers shared by collector, subscription and import entry points."""

import re
import unicodedata

from app.security.redaction import redact_text

SEC_UID_RE = re.compile(r"\A[A-Za-z0-9_-]{1,256}\Z")
BARE_SEC_UID_RE = re.compile(r"\AMS4wLjAB[A-Za-z0-9_-]{16,248}\Z")
RESERVED_SEC_UIDS = frozenset({"self", "detail", "profile"})
_CONTROL_CATEGORIES = {"Cc", "Cf", "Cs"}


def validate_sec_uid(value: str, *, require_prefix: bool = False) -> str:
    value = value.strip()
    pattern = BARE_SEC_UID_RE if require_prefix else SEC_UID_RE
    if not pattern.fullmatch(value) or value.lower() in RESERVED_SEC_UIDS:
        raise ValueError("Invalid Douyin sec_uid")
    return value


def _without_controls(value: str) -> str:
    return "".join(c for c in value if unicodedata.category(c) not in _CONTROL_CATEGORIES)


def normalize_creator_nickname(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", _without_controls(value))
    return " ".join(normalized.split()).casefold()


def clean_creator_display_name(value: str, max_len: int = 256) -> str | None:
    normalized = unicodedata.normalize("NFC", _without_controls(value))
    return redact_text(" ".join(normalized.split()))[:max_len].strip() or None
