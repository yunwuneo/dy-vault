from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

logger = logging.getLogger(__name__)

MAX_QUIET_HOURS_WINDOWS = 3
MIN_TZ_OFFSET_MINUTES = -720
MAX_TZ_OFFSET_MINUTES = 840
DEFAULT_TZ_OFFSET_MINUTES = 480
MINUTES_PER_DAY = 1440

_TIME_RE = re.compile(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")


@dataclass(frozen=True)
class QuietWindow:
    start: str
    end: str
    start_minutes: int
    end_minutes: int


@dataclass(frozen=True)
class QuietHoursStatus:
    active: bool
    until: datetime | None


def parse_time_minutes(value: str) -> int:
    if not isinstance(value, str) or _TIME_RE.fullmatch(value) is None:
        raise ValueError("Time must be in strict HH:MM 24-hour format")
    hours = int(value[:2])
    minutes = int(value[3:5])
    return hours * 60 + minutes


def validate_tz_offset_minutes(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("Timezone offset must be an integer")
    if not (MIN_TZ_OFFSET_MINUTES <= value <= MAX_TZ_OFFSET_MINUTES):
        raise ValueError(
            f"Timezone offset must be between {MIN_TZ_OFFSET_MINUTES} and {MAX_TZ_OFFSET_MINUTES}"
        )
    return value


def merge_daily_intervals(windows: Sequence[QuietWindow]) -> list[tuple[int, int]]:
    segments: list[tuple[int, int]] = []
    for window in windows:
        if window.start_minutes < window.end_minutes:
            segments.append((window.start_minutes, window.end_minutes))
        elif window.start_minutes > window.end_minutes:
            segments.append((window.start_minutes, MINUTES_PER_DAY))
            if window.end_minutes > 0:
                segments.append((0, window.end_minutes))
    if not segments:
        return []
    segments.sort()
    merged: list[tuple[int, int]] = [segments[0]]
    for start, end in segments[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def validate_quiet_windows(
    raw_windows: Sequence[tuple[str, str] | dict[str, str] | QuietWindow],
) -> tuple[QuietWindow, ...]:
    if isinstance(raw_windows, (str, bytes)) or not isinstance(raw_windows, Sequence):
        raise ValueError("Quiet hours windows must be a sequence")
    if len(raw_windows) > MAX_QUIET_HOURS_WINDOWS:
        raise ValueError(f"At most {MAX_QUIET_HOURS_WINDOWS} quiet hours windows are allowed")

    windows: list[QuietWindow] = []
    seen: set[tuple[str, str]] = set()
    for item in raw_windows:
        if isinstance(item, QuietWindow):
            start, end = item.start, item.end
        elif isinstance(item, dict):
            if set(item.keys()) != {"start", "end"}:
                raise ValueError("Quiet hours window must contain only 'start' and 'end'")
            start, end = item["start"], item["end"]
        elif isinstance(item, tuple) and len(item) == 2:
            start, end = item
        else:
            raise ValueError("Invalid quiet hours window")

        start_minutes = parse_time_minutes(start)
        end_minutes = parse_time_minutes(end)
        if start_minutes == end_minutes:
            raise ValueError("Quiet hours window start and end cannot be equal")
        pair = (start, end)
        if pair in seen:
            raise ValueError("Duplicate quiet hours window")
        seen.add(pair)
        windows.append(
            QuietWindow(
                start=start,
                end=end,
                start_minutes=start_minutes,
                end_minutes=end_minutes,
            )
        )

    if windows and merge_daily_intervals(windows) == [(0, MINUTES_PER_DAY)]:
        raise ValueError("Quiet hours cannot cover all 24 hours; disable scheduled sync instead.")

    return tuple(windows)


def validate_quiet_hours_policy(enabled: bool, windows: Sequence[QuietWindow]) -> None:
    if enabled and len(windows) == 0:
        raise ValueError("At least one quiet hours window is required when quiet hours are enabled.")


def serialize_quiet_hours(windows: Sequence[QuietWindow]) -> str:
    payload = [{"start": window.start, "end": window.end} for window in windows]
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=True)


def parse_quiet_hours_json(raw: str | None) -> tuple[QuietWindow, ...]:
    if raw is None or raw == "":
        return ()
    if not isinstance(raw, str):
        logger.warning("Ignoring non-string quiet_hours_json value")
        return ()
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        logger.warning("Ignoring malformed quiet_hours_json payload")
        return ()
    if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
        logger.warning("Ignoring invalid quiet_hours_json structure")
        return ()
    try:
        return validate_quiet_windows(parsed)
    except ValueError:
        logger.warning("Ignoring invalid quiet_hours_json windows")
        return ()


def evaluate_quiet_hours(
    enabled: bool,
    windows: Sequence[QuietWindow],
    tz_offset_minutes: int,
    now: datetime,
) -> QuietHoursStatus:
    if not enabled or not windows:
        return QuietHoursStatus(active=False, until=None)
    merged = merge_daily_intervals(windows)
    if not merged:
        return QuietHoursStatus(active=False, until=None)
    if merged == [(0, MINUTES_PER_DAY)]:
        return QuietHoursStatus(active=True, until=None)

    validate_tz_offset_minutes(tz_offset_minutes)
    now_utc = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    local_now = now_utc.astimezone(tz)
    cur_min = local_now.hour * 60 + local_now.minute

    for start, end in merged:
        if start <= cur_min < end:
            if end == MINUTES_PER_DAY and merged[0][0] == 0:
                until_minutes = MINUTES_PER_DAY + merged[0][1]
            else:
                until_minutes = end
            local_midnight = datetime(local_now.year, local_now.month, local_now.day, tzinfo=tz)
            until_utc = (local_midnight + timedelta(minutes=until_minutes)).astimezone(UTC)
            return QuietHoursStatus(active=True, until=until_utc)

    return QuietHoursStatus(active=False, until=None)


def is_account_in_quiet_hours(
    enabled: int | bool,
    quiet_hours_json: str | None,
    tz_offset_minutes: int,
    now: datetime,
) -> bool:
    if not enabled:
        return False
    windows = parse_quiet_hours_json(quiet_hours_json)
    if not windows:
        return False
    try:
        return evaluate_quiet_hours(True, windows, tz_offset_minutes, now).active
    except ValueError:
        logger.warning("Ignoring invalid quiet_hours_tz_offset_minutes value")
        return False
