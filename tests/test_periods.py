"""Тесты разбора периодов и часовых поясов (`admin_bot/periods.py`)."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from admin_bot.periods import PeriodError, last_days, parse_period, parse_period_text

MSK = ZoneInfo("Europe/Moscow")


def test_parse_period_date_formats_end_inclusive_and_tz() -> None:
    period = parse_period("2026-12-01", "2026-12-19", MSK)
    # 01.12.2026 00:00 MSK -> 30.11.2026 21:00 UTC
    # 19.12.2026 (включительно) -> 20.12.2026 00:00 MSK -> 19.12.2026 21:00 UTC
    assert period.start == datetime(2026, 11, 30, 21, 0, tzinfo=timezone.utc)
    assert period.end == datetime(2026, 12, 19, 21, 0, tzinfo=timezone.utc)
    assert period.describe(MSK) == "01.12.2026 00:00 — 20.12.2026 00:00"

    dotted = parse_period("01.12.2026", "19.12.2026", MSK)
    assert dotted == period


def test_parse_period_with_exact_time() -> None:
    period = parse_period("2026-12-19T09:00", "2026-12-19T18:30", MSK)
    assert period.start == datetime(2026, 12, 19, 6, 0, tzinfo=timezone.utc)
    assert period.end == datetime(2026, 12, 19, 15, 30, tzinfo=timezone.utc)


def test_parse_period_invalid_boundaries_and_garbage() -> None:
    with pytest.raises(PeriodError):
        parse_period("2026-12-19T18:00", "2026-12-19T18:00", MSK)

    with pytest.raises(PeriodError):
        parse_period("2026-12-20", "2026-12-19", MSK)

    with pytest.raises(PeriodError):
        parse_period("not-a-date", "2026-12-19", MSK)


def test_parse_period_text_one_two_and_three_tokens() -> None:
    one_day = parse_period_text("2026-12-19", MSK)
    assert one_day.start == datetime(2026, 12, 18, 21, 0, tzinfo=timezone.utc)
    assert one_day.end == datetime(2026, 12, 19, 21, 0, tzinfo=timezone.utc)

    two_days = parse_period_text("2026-12-01 2026-12-02", MSK)
    assert two_days.start == datetime(2026, 11, 30, 21, 0, tzinfo=timezone.utc)
    assert two_days.end == datetime(2026, 12, 2, 21, 0, tzinfo=timezone.utc)

    with pytest.raises(PeriodError):
        parse_period_text("2026-12-01 2026-12-02 2026-12-03", MSK)


def test_last_days_today_and_week() -> None:
    fixed_now = datetime(2026, 12, 19, 12, 30, tzinfo=timezone.utc)  # 15:30 MSK

    today = last_days(0, MSK, now=fixed_now)
    assert today.start == datetime(2026, 12, 18, 21, 0, tzinfo=timezone.utc)
    assert today.end == fixed_now

    week = last_days(7, MSK, now=fixed_now)
    assert week.start == datetime(2026, 12, 12, 12, 30, tzinfo=timezone.utc)
    assert week.end == fixed_now
