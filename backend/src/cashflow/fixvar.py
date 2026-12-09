"""Recognises fixed and variable transactions from their history.

A transaction is fixed if the same counterparty books once a month, a quarter or a year and the
neighbouring booking fits: the day within three days or the amount within ten percent. Both
together give high confidence, one of them medium. Bookings of a counterparty less than
MIN_SPACING days apart are variable, a single booking without history stays uncategorised.
Salary is recognised by its posting text.
"""

import calendar
from collections import defaultdict
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from cashflow.counterparty import MIN_PREFIX, Counterparty

SALARY_POSTING_TEXT = "Gehalt/Rente"
DAY_TOLERANCE = 3
AMOUNT_TOLERANCE = Decimal("0.10")
INTERVALS = (1, 3, 12)
"""Monthly, quarterly and yearly, in months."""
MIN_SPACING = 20
"""Days between two bookings of a fixed counterparty at least, even when one is booked early,
e.g. before a weekend."""


class Fixvar(StrEnum):
    FIXED = "fixed"
    VARIABLE = "variable"


class Direction(StrEnum):
    IN = "in"
    OUT = "out"


def direction_of(amount: Decimal) -> Direction:
    return Direction.IN if amount > 0 else Direction.OUT


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"


@dataclass(frozen=True)
class Booking:
    id: Hashable
    booking_date: date
    amount: Decimal
    counterparty: Counterparty
    posting_text: str = ""


@dataclass(frozen=True)
class Suggestion:
    value: Fixvar
    confidence: Confidence | None = None


def day_in(year: int, month: int, day: int) -> date:
    """The given day of the month, or its last day if the month is shorter."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def add_months(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return day_in(year, month + 1, day.day)


def month_index(day: date) -> int:
    return day.year * 12 + day.month


def amount_fits(amount: Decimal, previous: Decimal) -> bool:
    return (amount > 0) == (previous > 0) and abs(amount - previous) <= AMOUNT_TOLERANCE * abs(
        previous
    )


def day_fits(day: date, previous: date, interval: int) -> bool:
    return abs((day - add_months(previous, interval)).days) <= DAY_TOLERANCE


def recurrence(previous: Booking, booking: Booking) -> tuple[int, Confidence] | None:
    """The interval in months and the confidence, if the two bookings form a pattern."""
    best: tuple[int, Confidence] | None = None
    for interval in INTERVALS:
        day = day_fits(booking.booking_date, previous.booking_date, interval)
        months = month_index(booking.booking_date) - month_index(previous.booking_date)
        if not day and months != interval:
            continue
        amount = amount_fits(booking.amount, previous.amount)
        if day and amount:
            return interval, Confidence.HIGH
        if (day or amount) and best is None:
            best = interval, Confidence.MEDIUM
    return best


def _canonical_names(names: Iterable[str]) -> dict[str, str]:
    """Maps every name to the shortest name it starts with, so a name cut off in a statement
    and the full name are one."""
    known = set(names)
    result = {}
    for name in known:
        canonical = name
        for length in range(MIN_PREFIX, len(name)):
            if name[:length] in known:
                canonical = name[:length]
                break
        result[name] = canonical
    return result


def group_keys(counterparties: Iterable[Counterparty]) -> dict[Counterparty, str]:
    """One key per counterparty. A counterparty known only by name joins the one counterparty
    with creditor ID or IBAN of the same name, e.g. imported bookings that lack the creditor ID
    a fetch delivers. With two such counterparties it stays on its own."""
    distinct = set(counterparties)
    canonical = _canonical_names(c.name for c in distinct)
    strong_by_name: defaultdict[str, set[str]] = defaultdict(set)
    for counterparty in distinct:
        if counterparty.creditor_id or counterparty.iban:
            strong_by_name[canonical[counterparty.name]].add(counterparty.key)
    result = {}
    for counterparty in distinct:
        name = canonical[counterparty.name]
        if counterparty.creditor_id or counterparty.iban:
            result[counterparty] = counterparty.key
        elif len(strong_by_name[name]) == 1:
            result[counterparty] = next(iter(strong_by_name[name]))
        else:
            result[counterparty] = f"name:{name}"
    return result


def _alone(group: Sequence[Booking]) -> list[bool]:
    """Whether each booking of a group sorted by date has no neighbour closer than MIN_SPACING.
    A counterparty booking more often is variable, even if one booking fits the month before."""
    result = []
    for i, booking in enumerate(group):
        before = i > 0 and (booking.booking_date - group[i - 1].booking_date).days < MIN_SPACING
        after = (
            i + 1 < len(group)
            and (group[i + 1].booking_date - booking.booking_date).days < MIN_SPACING
        )
        result.append(not (before or after))
    return result


def suggest(bookings: Sequence[Booking]) -> dict[Hashable, Suggestion | None]:
    """A suggestion for every booking. The bookings must not span a gap in the coverage."""
    keys = group_keys(b.counterparty for b in bookings)
    groups: defaultdict[tuple[str, bool], list[Booking]] = defaultdict(list)
    for booking in bookings:
        groups[(keys[booking.counterparty], booking.amount > 0)].append(booking)

    result: dict[Hashable, Suggestion | None] = {}
    for group in groups.values():
        group.sort(key=lambda b: b.booking_date)
        single = _alone(group)
        confidence: list[Confidence | None] = [None] * len(group)
        for i in range(1, len(group)):
            if not (single[i - 1] and single[i]):
                continue
            found = recurrence(group[i - 1], group[i])
            if found is None:
                continue
            for j in (i - 1, i):
                if confidence[j] is not Confidence.HIGH:
                    confidence[j] = found[1]
        for booking, level in zip(group, confidence, strict=True):
            if booking.amount > 0 and booking.posting_text == SALARY_POSTING_TEXT:
                result[booking.id] = Suggestion(Fixvar.FIXED, Confidence.HIGH)
            elif level is not None:
                result[booking.id] = Suggestion(Fixvar.FIXED, level)
            elif len(group) > 1:
                result[booking.id] = Suggestion(Fixvar.VARIABLE)
            else:
                result[booking.id] = None
    return result
