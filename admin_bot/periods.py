"""Разбор и валидация временных периодов для выгрузки переписок.

Все периоды внутри приложения хранятся как полуинтервал `[start, end)` в UTC:
- `start` включается в выборку (`date >= start`);
- `end` исключается (`date < end`).

Если пользователь передал дату окончания без времени (например, `2026-12-19`),
к ней автоматически прибавляется 1 день, чтобы сообщения за весь этот день
попали в выгрузку.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo

from db.dto import ensure_utc

_FORMATS: tuple[tuple[str, bool], ...] = (
    ("%Y-%m-%d", False),
    ("%d.%m.%Y", False),
    ("%Y-%m-%dT%H:%M", True),
)


class PeriodError(ValueError):
    """Ошибка разбора или валидации периода дат."""


@dataclass(frozen=True)
class Period:
    """Временной полуинтервал `[start, end)` в часовом поясе UTC."""

    start: datetime
    end: datetime

    def describe(self, tz: tzinfo) -> str:
        """Возвращает человекочитаемое описание периода в указанном часовом поясе."""
        start_str = self.start.astimezone(tz).strftime("%d.%m.%Y %H:%M")
        end_str = self.end.astimezone(tz).strftime("%d.%m.%Y %H:%M")
        return f"{start_str} — {end_str}"


def parse_point(text: str, tz: tzinfo) -> tuple[datetime, bool]:
    """Разбирает одну точку времени в часовом поясе `tz`.

    Returns:
        Кортеж `(локальный_aware_datetime, указано_ли_время)`.
    """
    cleaned = text.strip()
    if not cleaned:
        raise PeriodError("Пустое значение даты.")

    for fmt, has_time in _FORMATS:
        try:
            naive = datetime.strptime(cleaned, fmt)
            return naive.replace(tzinfo=tz), has_time
        except ValueError:
            continue

    raise PeriodError(
        f"Неверный формат даты '{cleaned}'. "
        "Используйте ГГГГ-ММ-ДД, ДД.ММ.ГГГГ или ГГГГ-ММ-ДДTЧЧ:ММ."
    )


def parse_period(start_text: str, end_text: str, tz: tzinfo) -> Period:
    """Разбирает две границы периода и возвращает `Period` в UTC."""
    start_local, _ = parse_point(start_text, tz)
    end_local, end_has_time = parse_point(end_text, tz)

    if not end_has_time:
        end_local = end_local + timedelta(days=1)

    start_utc = start_local.astimezone(timezone.utc)
    end_utc = end_local.astimezone(timezone.utc)

    if start_utc >= end_utc:
        raise PeriodError("Начало периода должно быть строго раньше его окончания.")

    return Period(start=start_utc, end=end_utc)


def parse_period_text(text: str, tz: tzinfo) -> Period:
    """Разбирает пользовательский ввод из одного или двух токенов.

    - 1 токен (дата без времени): весь указанный день;
    - 2 токена через пробел: период от первого до второго значения.
    """
    tokens = text.strip().split()
    if len(tokens) == 1:
        point_local, has_time = parse_point(tokens[0], tz)
        if has_time:
            raise PeriodError(
                "Если указываете точное время, задайте и начало, и конец периода через пробел."
            )
        end_local = point_local + timedelta(days=1)
        return Period(
            start=point_local.astimezone(timezone.utc),
            end=end_local.astimezone(timezone.utc),
        )

    if len(tokens) == 2:
        return parse_period(tokens[0], tokens[1], tz)

    raise PeriodError(
        "Укажите одну дату (например: 2026-12-19) или две даты через пробел "
        "(например: 2026-12-01 2026-12-19)."
    )


def last_days(
    days: int,
    tz: tzinfo,
    now: datetime | None = None,
) -> Period:
    """Формирует период за последние N дней или с начала текущих суток (`days=0`)."""
    if days < 0:
        raise PeriodError("Количество дней не может быть отрицательным.")

    now_utc = ensure_utc(now) if now is not None else datetime.now(tz=timezone.utc)

    if days == 0:
        now_local = now_utc.astimezone(tz)
        midnight_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        start_utc = midnight_local.astimezone(timezone.utc)
        end_utc = now_utc if now_utc > start_utc else start_utc + timedelta(seconds=1)
        return Period(start=start_utc, end=end_utc)

    start_utc = now_utc - timedelta(days=days)
    return Period(start=start_utc, end=now_utc)
