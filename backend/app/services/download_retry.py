from typing import Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased

from app.db.models import Account, DownloadTask, MediaAsset, Work

FAILED_DOWNLOAD_STATUSES = ("failed", "url_expired")
RETRYABLE_DOWNLOAD_ERROR_CODES = frozenset(
    {
        "DOWNLOAD_TIMEOUT",
        "DOWNLOAD_NETWORK_ERROR",
        "DOWNLOAD_RATE_LIMITED",
        "DOWNLOAD_UPSTREAM_5XX",
        "DOWNLOAD_INCOMPLETE",
        "DOWNLOAD_URL_EXPIRED",
        "DOWNLOAD_NO_CANDIDATE_URL",
        "DOWNLOAD_REFRESH_FAILED",
    }
)
type RetryState = Literal["none", "scheduled", "paused_account", "exhausted", "non_retryable"]


def download_retry_state(
    task: DownloadTask, account: Account | None, *, pending: bool = True,
) -> RetryState:
    if task.status not in FAILED_DOWNLOAD_STATUSES:
        return "none"
    if task.next_retry_at is not None:
        if not pending:
            return "none"
        if account is not None and account.archived_at is None and account.auth_status == "active":
            return "scheduled"
        return "paused_account"
    if (
        task.error_code in RETRYABLE_DOWNLOAD_ERROR_CODES
        and task.attempt_count >= task.max_attempts
    ):
        return "exhausted"
    return "non_retryable"


def retry_summary(task: DownloadTask, account: Account | None, *, pending: bool = True) -> dict:
    state = download_retry_state(task, account, pending=pending)
    scheduled = state in {"scheduled", "paused_account"}
    return {
        "error_code": task.error_code,
        "attempt_count": task.attempt_count,
        "max_attempts": task.max_attempts,
        "next_retry_at": task.next_retry_at if scheduled else None,
        "retry_state": state,
        "retry_scheduled": scheduled,
    }


def scheduled_retry_condition():
    return and_(
        DownloadTask.status.in_(FAILED_DOWNLOAD_STATUSES),
        DownloadTask.next_retry_at.is_not(None),
    )


def pending_retry_condition():
    active = aliased(DownloadTask)
    return and_(
        scheduled_retry_condition(),
        MediaAsset.status.in_(("failed", "pending")),
        Work.availability == "active",
        ~Work.aweme_id.startswith("local_", autoescape=True),
        ~select(active.id).where(
            active.asset_id == DownloadTask.asset_id,
            active.status.in_(("queued", "running")),
        ).exists(),
    )


def due_retry_conditions(now: str):
    return (
        pending_retry_condition(),
        DownloadTask.next_retry_at <= now,
        Account.archived_at.is_(None),
        Account.auth_status == "active",
        or_(Account.cooldown_until.is_(None), Account.cooldown_until <= now),
    )
