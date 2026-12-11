from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from app.security.redaction import redact_text

type Unavailability = Literal[
    "deleted_upstream", "private_upstream", "story_25_filtered", "restricted_upstream"
]


class CollectorError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        http_status: int | None = None,
        upstream_status_code: int | None = None,
    ) -> None:
        super().__init__(redact_text(message))
        self.code = code
        self.http_status = http_status
        self.upstream_status_code = upstream_status_code


class SessionExpiredError(CollectorError):
    pass


class VerificationRequiredError(CollectorError):
    pass


class RateLimitedError(CollectorError):
    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        code: str | None = None,
        http_status: int | None = None,
        upstream_status_code: int | None = None,
    ) -> None:
        super().__init__(
            message, code=code, http_status=http_status, upstream_status_code=upstream_status_code
        )
        self.retry_after_seconds = retry_after_seconds
        seconds = min(3600.0, max(60.0, retry_after_seconds or 0.0))
        self.account_cooldown_until = datetime.now(UTC) + timedelta(seconds=seconds)


class CreatorUnavailableError(CollectorError):
    def __init__(
        self, upstream_status: Literal["not_found", "banned"], *, code: str = "CREATOR_NOT_FOUND"
    ) -> None:
        super().__init__("Douyin creator is unavailable", code=code)
        self.upstream_status = upstream_status


class ContentUnavailableError(CollectorError):
    def __init__(
        self,
        availability: Unavailability,
        upstream_reason: str,
        raw_payload: dict[str, Any] | None = None,
        *,
        http_status: int | None = None,
        upstream_status_code: int | None = None,
    ) -> None:
        super().__init__(
            "Douyin work is unavailable",
            code="CONTENT_UNAVAILABLE",
            http_status=http_status,
            upstream_status_code=upstream_status_code,
        )
        self.availability = availability
        self.upstream_reason = redact_text(upstream_reason)
        self.raw_payload = raw_payload


class CookieParseError(ValueError):
    def __init__(self, message: str, *, format_hint: str, line_number: int | None = None) -> None:
        super().__init__(message)
        self.format_hint = format_hint
        self.line_number = line_number
