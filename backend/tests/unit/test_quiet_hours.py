from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.services.quiet_hours import (
    DEFAULT_TZ_OFFSET_MINUTES,
    QuietHoursStatus,
    QuietWindow,
    evaluate_quiet_hours,
    is_account_in_quiet_hours,
    merge_daily_intervals,
    parse_quiet_hours_json,
    parse_time_minutes,
    serialize_quiet_hours,
    validate_quiet_hours_policy,
    validate_quiet_windows,
    validate_tz_offset_minutes,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("00:00", 0),
        ("00:01", 1),
        ("09:30", 570),
        ("12:00", 720),
        ("23:59", 1439),
    ],
)
def test_parse_time_minutes_valid(raw, expected):
    assert parse_time_minutes(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "9:00",
        "09:0",
        "24:00",
        "23:60",
        "-01:00",
        "09:00:00",
        " 09:00",
        "09:00 ",
        "０９:００",  # full-width digits must be rejected
        "09:０0",
        None,
        900,
    ],
)
def test_parse_time_minutes_invalid(raw):
    with pytest.raises(ValueError):
        parse_time_minutes(raw)  # type: ignore[arg-type]


def test_validate_tz_offset_minutes():
    assert validate_tz_offset_minutes(-720) == -720
    assert validate_tz_offset_minutes(0) == 0
    assert validate_tz_offset_minutes(DEFAULT_TZ_OFFSET_MINUTES) == 480
    assert validate_tz_offset_minutes(840) == 840
    for bad in (True, False, -721, 841, 480.0, "480", None):
        with pytest.raises(ValueError):
            validate_tz_offset_minutes(bad)  # type: ignore[arg-type]


def test_validate_quiet_windows_accepts_up_to_three_and_preserves_order():
    windows = validate_quiet_windows(
        [
            {"start": "23:00", "end": "07:00"},
            ("12:00", "14:00"),
            {"start": "13:30", "end": "15:00"},
        ]
    )
    assert [(w.start, w.end) for w in windows] == [
        ("23:00", "07:00"),
        ("12:00", "14:00"),
        ("13:30", "15:00"),
    ]
    assert serialize_quiet_hours(windows) == (
        '[{"start":"23:00","end":"07:00"},'
        '{"start":"12:00","end":"14:00"},'
        '{"start":"13:30","end":"15:00"}]'
    )


def test_validate_quiet_windows_rejections():
    with pytest.raises(ValueError, match="At most 3"):
        validate_quiet_windows(
            [
                ("01:00", "02:00"),
                ("03:00", "04:00"),
                ("05:00", "06:00"),
                ("07:00", "08:00"),
            ]
        )
    with pytest.raises(ValueError, match="equal"):
        validate_quiet_windows([("09:00", "09:00")])
    with pytest.raises(ValueError, match="Duplicate"):
        validate_quiet_windows([("23:00", "07:00"), ("23:00", "07:00")])
    with pytest.raises(ValueError, match="cover all 24 hours"):
        validate_quiet_windows([("00:00", "12:00"), ("12:00", "00:00")])
    with pytest.raises(ValueError, match="cover all 24 hours"):
        validate_quiet_windows(
            [("22:00", "06:00"), ("06:00", "14:00"), ("14:00", "22:00")]
        )
    with pytest.raises(ValueError, match="cover all 24 hours"):
        validate_quiet_windows([("08:00", "20:00"), ("19:00", "09:00")])
    with pytest.raises(ValueError, match="cover all 24 hours"):
        validate_quiet_windows(
            [("00:00", "10:00"), ("09:00", "18:00"), ("17:00", "01:00")]
        )
    with pytest.raises(ValueError):
        validate_quiet_windows("23:00-07:00")  # type: ignore[arg-type]


def test_validate_and_evaluate_almost_full_day_00_00_to_23_59():
    windows = validate_quiet_windows([("00:00", "23:59")])
    assert merge_daily_intervals(windows) == [(0, 1439)]

    tz = timezone(timedelta(minutes=480))
    expected_until = datetime(2026, 12, 12, 23, 59, 0, tzinfo=tz).astimezone(UTC)

    assert evaluate_quiet_hours(
        True, windows, 480, datetime(2026, 12, 12, 0, 0, 0, tzinfo=tz)
    ) == QuietHoursStatus(True, expected_until)
    assert evaluate_quiet_hours(
        True, windows, 480, datetime(2026, 12, 12, 23, 58, 59, 999999, tzinfo=tz)
    ) == QuietHoursStatus(True, expected_until)
    assert evaluate_quiet_hours(
        True, windows, 480, datetime(2026, 12, 12, 23, 59, 0, 0, tzinfo=tz)
    ) == QuietHoursStatus(False, None)
    assert evaluate_quiet_hours(
        True, windows, 480, datetime(2026, 12, 12, 23, 59, 59, 999999, tzinfo=tz)
    ) == QuietHoursStatus(False, None)


def test_validate_quiet_hours_policy():
    validate_quiet_hours_policy(False, ())
    validate_quiet_hours_policy(True, validate_quiet_windows([("23:00", "07:00")]))
    with pytest.raises(ValueError, match="At least one quiet hours window"):
        validate_quiet_hours_policy(True, ())


def test_parse_quiet_hours_json_fault_tolerance(caplog):
    assert parse_quiet_hours_json(None) == ()
    assert parse_quiet_hours_json("") == ()
    assert parse_quiet_hours_json("[]") == ()
    parsed = parse_quiet_hours_json('[{"start":"23:00","end":"07:00"}]')
    assert len(parsed) == 1 and (parsed[0].start, parsed[0].end) == ("23:00", "07:00")

    for corrupt in (
        "{not-json",
        '{"start":"23:00","end":"07:00"}',
        '[["23:00","07:00"]]',
        '[{"start":"25:00","end":"07:00"}]',
        '[{"start":"00:00","end":"12:00"},{"start":"12:00","end":"00:00"}]',
    ):
        caplog.clear()
        assert parse_quiet_hours_json(corrupt) == ()
        assert any(record.levelname == "WARNING" for record in caplog.records)


def test_merge_daily_intervals_and_midnight_edge():
    # 22:00 -> 00:00 must not emit an empty (0, 0) interval
    windows = validate_quiet_windows([("22:00", "00:00")])
    assert merge_daily_intervals(windows) == [(1320, 1440)]

    # Adjacent & overlapping merge
    windows2 = validate_quiet_windows(
        [("22:00", "00:00"), ("00:00", "06:00"), ("05:30", "07:00")]
    )
    assert merge_daily_intervals(windows2) == [(0, 420), (1320, 1440)]


def test_evaluate_quiet_hours_cross_midnight_and_boundaries():
    windows = validate_quiet_windows([("23:00", "07:00")])
    tz8 = 480

    # 2026-12-12 22:59:59+08:00 == 2026-12-12 14:59:59Z -> inactive
    assert evaluate_quiet_hours(
        True, windows, tz8, datetime(2026, 12, 12, 14, 59, 59, tzinfo=UTC)
    ) == QuietHoursStatus(False, None)

    # 2026-12-12 23:00:00+08:00 == 2026-12-12 15:00:00Z -> active until 2026-12-13 07:00+08:00 (2026-12-12 23:00Z)
    status = evaluate_quiet_hours(
        True, windows, tz8, datetime(2026, 12, 12, 15, 0, 0, tzinfo=UTC)
    )
    assert status == QuietHoursStatus(True, datetime(2026, 12, 12, 23, 0, 0, tzinfo=UTC))

    # Naive datetime is treated as UTC
    status_naive = evaluate_quiet_hours(True, windows, tz8, datetime(2026, 12, 12, 18, 30, 15))
    assert status_naive == QuietHoursStatus(True, datetime(2026, 12, 12, 23, 0, 0, tzinfo=UTC))

    # 2026-12-13 07:00:00+08:00 == 2026-12-12 23:00:00Z -> inactive (half-open)
    assert evaluate_quiet_hours(
        True, windows, tz8, datetime(2026, 12, 12, 23, 0, 0, tzinfo=UTC)
    ) == QuietHoursStatus(False, None)

    # Disabled returns inactive
    assert evaluate_quiet_hours(
        False, windows, tz8, datetime(2026, 12, 12, 15, 30, 0, tzinfo=UTC)
    ) == QuietHoursStatus(False, None)


def test_evaluate_quiet_hours_adjacent_midnight_and_negative_offset():
    # 22:00-00:00 + 00:00-06:00 merges seamlessly across midnight
    windows = validate_quiet_windows([("22:00", "00:00"), ("00:00", "06:00")])
    # Local 2026-12-12 22:30-05:00 == 2026-12-13 03:30Z -> ends local 2026-12-13 06:00-05:00 == 2026-12-13 11:00Z
    now_local = datetime(2026, 12, 12, 22, 30, tzinfo=timezone(timedelta(minutes=-300)))
    status = evaluate_quiet_hours(True, windows, -300, now_local)
    assert status == QuietHoursStatus(True, datetime(2026, 12, 13, 11, 0, tzinfo=UTC))

    # 22:00-00:00 alone ends at next local midnight (2026-12-13 00:00-05:00 == 2026-12-13 05:00Z)
    single = validate_quiet_windows([("22:00", "00:00")])
    assert evaluate_quiet_hours(True, single, -300, now_local) == QuietHoursStatus(
        True, datetime(2026, 12, 13, 5, 0, tzinfo=UTC)
    )


def test_evaluate_quiet_hours_microsecond_boundaries():
    windows = validate_quiet_windows([("01:00", "08:00")])
    tz = timezone(timedelta(minutes=480))
    expected_until = datetime(2026, 12, 12, 8, 0, 0, tzinfo=tz).astimezone(UTC)

    assert evaluate_quiet_hours(
        True, windows, 480, datetime(2026, 12, 12, 0, 59, 59, 999999, tzinfo=tz)
    ) == QuietHoursStatus(False, None)
    assert evaluate_quiet_hours(
        True, windows, 480, datetime(2026, 12, 12, 1, 0, 0, 0, tzinfo=tz)
    ) == QuietHoursStatus(True, expected_until)
    assert evaluate_quiet_hours(
        True, windows, 480, datetime(2026, 12, 12, 7, 59, 59, 999999, tzinfo=tz)
    ) == QuietHoursStatus(True, expected_until)
    assert evaluate_quiet_hours(
        True, windows, 480, datetime(2026, 12, 12, 8, 0, 0, 0, tzinfo=tz)
    ) == QuietHoursStatus(False, None)


def test_evaluate_quiet_hours_leap_day_and_year_rollover():
    overnight = validate_quiet_windows([("23:00", "08:00")])
    split_midnight = validate_quiet_windows([("23:00", "00:00"), ("00:00", "08:00")])
    tz8 = timezone(timedelta(minutes=480))

    for windows in (overnight, split_midnight):
        # Leap day rollover: 2028-02-28 23:30+08:00 -> 2028-02-29 08:00+08:00 (2028-02-29 00:00Z)
        assert evaluate_quiet_hours(
            True, windows, 480, datetime(2028, 2, 28, 23, 30, tzinfo=tz8)
        ) == QuietHoursStatus(True, datetime(2028, 2, 29, 0, 0, tzinfo=UTC))
        # Leap day to March 1 in UTC: 2028-02-29 23:30Z -> 2028-03-01 08:00Z
        assert evaluate_quiet_hours(
            True, windows, 0, datetime(2028, 2, 29, 23, 30, tzinfo=UTC)
        ) == QuietHoursStatus(True, datetime(2028, 3, 1, 8, 0, tzinfo=UTC))
        # Year rollover: 2026-12-31 23:30+08:00 -> 2027-01-01 08:00+08:00 (2027-01-01 00:00Z)
        assert evaluate_quiet_hours(
            True, windows, 480, datetime(2026, 12, 31, 23, 30, tzinfo=tz8)
        ) == QuietHoursStatus(True, datetime(2027, 1, 1, 0, 0, tzinfo=UTC))
        # Year rollover in UTC: 2026-12-31 23:30Z -> 2027-01-01 08:00Z
        assert evaluate_quiet_hours(
            True, windows, 0, datetime(2026, 12, 31, 23, 30, tzinfo=UTC)
        ) == QuietHoursStatus(True, datetime(2027, 1, 1, 8, 0, tzinfo=UTC))


@pytest.mark.parametrize("offset_minutes", [-720, -300, 0, 330, 480, 840])
def test_evaluate_quiet_hours_extreme_timezone_offsets(offset_minutes):
    windows = validate_quiet_windows([("23:00", "07:00")])
    tz = timezone(timedelta(minutes=offset_minutes))
    expected_until = datetime(2026, 6, 16, 7, 0, 0, tzinfo=tz).astimezone(UTC)

    assert evaluate_quiet_hours(
        True,
        windows,
        offset_minutes,
        datetime(2026, 6, 15, 22, 59, 59, 999999, tzinfo=tz).astimezone(UTC),
    ) == QuietHoursStatus(False, None)
    assert evaluate_quiet_hours(
        True,
        windows,
        offset_minutes,
        datetime(2026, 6, 15, 23, 0, 0, tzinfo=tz).astimezone(UTC),
    ) == QuietHoursStatus(True, expected_until)
    assert evaluate_quiet_hours(
        True,
        windows,
        offset_minutes,
        datetime(2026, 6, 16, 6, 59, 59, 999999, tzinfo=tz).astimezone(UTC),
    ) == QuietHoursStatus(True, expected_until)
    assert evaluate_quiet_hours(
        True,
        windows,
        offset_minutes,
        datetime(2026, 6, 16, 7, 0, 0, tzinfo=tz).astimezone(UTC),
    ) == QuietHoursStatus(False, None)


def test_evaluate_quiet_hours_defensive_full_day_and_short_circuit():
    full_day = (
        QuietWindow("00:00", "12:00", 0, 720),
        QuietWindow("12:00", "00:00", 720, 0),
    )
    assert evaluate_quiet_hours(
        True, full_day, 0, datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    ) == QuietHoursStatus(True, None)

    overlapping_full_day = (
        QuietWindow("00:00", "10:00", 0, 600),
        QuietWindow("09:00", "18:00", 540, 1080),
        QuietWindow("17:00", "01:00", 1020, 60),
    )
    assert evaluate_quiet_hours(
        True, overlapping_full_day, 480, datetime(2026, 12, 12, 10, 0, tzinfo=UTC)
    ) == QuietHoursStatus(True, None)

    now = datetime(2026, 12, 12, 16, 0, tzinfo=UTC)  # 00:00 UTC+8
    assert is_account_in_quiet_hours(0, '[{"start":"23:00","end":"07:00"}]', 480, now) is False
    assert is_account_in_quiet_hours(1, '[{"start":"23:00","end":"07:00"}]', 480, now) is True
    assert is_account_in_quiet_hours(1, "corrupted", 480, now) is False
