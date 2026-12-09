"""What is still expected in a period: transactions the bank has announced (pending) and fixed
transactions by rule that are due but not booked yet.

A rule is due on the usual day of its counterparty, in the month that follows its last booking
by the interval of the rule (monthly, quarterly, yearly). One counterparty can have several
schedules, e.g. two standing orders with different amounts; a changed amount replaces the old
schedule. A booking a few days early or late
still counts for the month it was due in. A due date whose month passed without booking is
dropped: the counterparty has probably stopped.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from cashflow.classify import best_rule, fixvar_rules
from cashflow.counterparty import Counterparty
from cashflow.fixvar import (
    DAY_TOLERANCE,
    INTERVALS,
    Fixvar,
    amount_fits,
    day_fits,
    day_in,
    month_index,
)
from cashflow.models import PendingTransaction, Rule, Transaction

USUAL_DAY_HISTORY = 6
"""Bookings that decide the usual day of a counterparty."""
PENDING_MATCH_DAYS = 15
"""A bank-pending transaction this close to a due date is that due transaction."""


class ExpectedSource(StrEnum):
    BANK = "bank"
    """Announced by the bank."""
    RULE = "rule"
    """Fixed by rule, amount of its last booking."""


@dataclass(frozen=True)
class ExpectedItem:
    date: date
    counterparty_name: str
    amount: Decimal
    source: ExpectedSource
    fixed: bool
    rule_id: uuid.UUID | None = None
    interval: int | None = None
    """Months between two bookings, for items by rule."""


@dataclass(frozen=True)
class Occurrence:
    date: date
    amount: Decimal
    counterparty_name: str


@dataclass(frozen=True)
class Schedule:
    """When a fixed counterparty books."""

    interval: int
    day: int
    last: Occurrence
    last_due_month: int
    """Month index of the due date the last booking belongs to."""

    @property
    def next_due(self) -> date:
        return _due_in(self.day, self.last_due_month + self.interval)

    @property
    def ends(self) -> date:
        """The last day it is active: one whole interval after a missed due date the counterparty
        has stopped."""
        return _due_in(self.day, self.last_due_month + 2 * self.interval)

    def active(self, today: date) -> bool:
        return today <= self.ends


def _due_in(day: int, month: int) -> date:
    """The given day in the month with the given month index."""
    year, zero_based = divmod(month - 1, 12)
    return day_in(year, zero_based + 1, day)


def schedule(occurrences: Sequence[Occurrence]) -> Schedule | None:
    """The schedule of a counterparty from its bookings, oldest first."""
    if not occurrences:
        return None
    last = occurrences[-1]
    if len(occurrences) > 1:
        months = (last.date - occurrences[-2].date).days / 30.44
        interval = min(INTERVALS, key=lambda i: abs(i - months))
    else:
        interval = 1
    recent = [o.date for o in occurrences[-USUAL_DAY_HISTORY:]]
    # The day closest to all recent bookings, measured to the nearest month, so that the 30th,
    # 31st and 1st are close to each other. On a tie the newer day wins.
    newest_first = list(dict.fromkeys([*(d.day for d in reversed(recent)), 31]))
    day = min(
        newest_first,
        key=lambda candidate: sum(_distance(candidate, d) for d in recent),
    )
    return Schedule(interval, day, last, _nearest_due_month(day, last.date))


Plan = tuple[Rule, Schedule]
"""A schedule of a rule. A rule can have several."""


def _series(occurrences: Sequence[Occurrence]) -> list[list[Occurrence]]:
    """Bookings split by amount: each joins the series whose last amount it fits best."""
    series: list[list[Occurrence]] = []
    for occurrence in occurrences:
        fitting = [s for s in series if amount_fits(occurrence.amount, s[-1].amount)]
        if fitting:
            min(fitting, key=lambda s: abs(s[-1].amount - occurrence.amount)).append(occurrence)
        else:
            series.append([occurrence])
    return series


def _regular(series: Sequence[Occurrence]) -> bool:
    """Whether the last two bookings lie one interval apart, give or take a few days."""
    if len(series) < 2:
        return True
    previous, last = series[-2].date, series[-1].date
    return any(day_fits(last, previous, interval) for interval in INTERVALS)


def series_schedules(occurrences: Sequence[Occurrence]) -> list[Schedule]:
    """The schedules of one counterparty from its bookings, oldest first.

    Only series whose last two bookings lie one interval apart count. A series whose first
    booking falls on the missed due date of an older series replaces it (a
    changed amount). A single booking is a schedule of its own only if it replaces another one
    or is all there is, otherwise it is a one-off.
    """
    found = [(s[0].date, len(s), schedule(s)) for s in _series(occurrences) if _regular(s)]
    plans = [(first, count, plan) for first, count, plan in found if plan is not None]
    replaced: set[int] = set()
    replacing: set[int] = set()
    for i, (_, _, old) in enumerate(plans):
        for j, (first, _, _) in enumerate(plans):
            if first > old.last.date and abs((first - old.next_due).days) <= DAY_TOLERANCE:
                replaced.add(i)
                replacing.add(j)
    return [
        plan
        for i, (_, count, plan) in enumerate(plans)
        if i not in replaced and (count > 1 or len(plans) == 1 or i in replacing)
    ]


def _nearest_due_month(day: int, booked: date) -> int:
    """The month of the due date nearest to a booking: early or late bookings count for the
    month they were due in."""
    month = month_index(booked)
    return min((month - 1, month, month + 1), key=lambda m: abs((_due_in(day, m) - booked).days))


def _distance(day: int, booked: date) -> int:
    return abs((_due_in(day, _nearest_due_month(day, booked)) - booked).days)


def due_in_period(plan: Schedule, start: date, end: date) -> date | None:
    """The due date of the next booking if it lies in the period. Only the next one counts: one
    missed due date means the counterparty has stopped."""
    due = plan.next_due
    return due if start <= due <= end else None


@dataclass(frozen=True)
class PendingEntry:
    date: date
    amount: Decimal
    counterparty_name: str
    rule: Rule | None


def outstanding(
    schedules: Sequence[Plan],
    pending: Sequence[PendingEntry],
    start: date,
    end: date,
) -> list[ExpectedItem]:
    """Bank-pending transactions in the period, and fixed transactions by rule that are due in
    the period and neither booked nor pending."""
    items = [
        ExpectedItem(
            date=p.date,
            counterparty_name=p.counterparty_name,
            amount=p.amount,
            source=ExpectedSource.BANK,
            fixed=p.rule is not None and p.rule.value == Fixvar.FIXED,
            rule_id=p.rule.id if p.rule else None,
        )
        for p in pending
        if start <= p.date <= end
    ]
    # A pending transaction stands for the schedule of its rule due nearby with the closest amount.
    covered: set[int] = set()
    for p in pending:
        rule_of_p = p.rule
        if rule_of_p is None:
            continue
        candidates = [
            i
            for i, (rule, plan) in enumerate(schedules)
            if rule.id == rule_of_p.id
            and i not in covered
            and abs((p.date - plan.next_due).days) <= PENDING_MATCH_DAYS
        ]
        if candidates:
            covered.add(min(candidates, key=lambda i: abs(schedules[i][1].last.amount - p.amount)))
    for i, (rule, plan) in enumerate(schedules):
        if rule.value != Fixvar.FIXED or i in covered:
            continue
        due = due_in_period(plan, start, end)
        if due is None:
            continue
        items.append(
            ExpectedItem(
                date=due,
                counterparty_name=plan.last.counterparty_name,
                amount=plan.last.amount,
                source=ExpectedSource.RULE,
                fixed=True,
                rule_id=rule.id,
                interval=plan.interval,
            )
        )
    items.sort(key=lambda i: (i.date, i.counterparty_name))
    return items


def schedules(session: Session, account_id: uuid.UUID) -> list[Plan]:
    """The schedules of every rule of the account, from the bookings it confirmed."""
    rules = {r.id: r for r in fixvar_rules(session, account_id)}
    if not rules:
        return []
    rows = session.execute(
        select(
            Transaction.rule_id,
            Transaction.booking_date,
            Transaction.amount,
            Transaction.counterparty_name,
        )
        .where(Transaction.account_id == account_id, Transaction.rule_id.in_(rules))
        .order_by(Transaction.booking_date, Transaction.seq)
    ).all()
    occurrences: defaultdict[uuid.UUID, list[Occurrence]] = defaultdict(list)
    for rule_id, booking_date, amount, name in rows:
        if rule_id is not None:
            occurrences[rule_id].append(Occurrence(booking_date, amount, name))
    return [
        (rules[rule_id], plan)
        for rule_id, found in occurrences.items()
        for plan in series_schedules(found)
    ]


def pending_entries(session: Session, account_id: uuid.UUID) -> list[PendingEntry]:
    rules = fixvar_rules(session, account_id)
    rows = session.scalars(
        select(PendingTransaction)
        .where(PendingTransaction.account_id == account_id)
        .order_by(PendingTransaction.booking_date, PendingTransaction.id)
    ).all()
    return [
        PendingEntry(
            p.booking_date,
            p.amount,
            p.counterparty_name,
            best_rule(
                rules,
                Counterparty.of(p.creditor_id, None, None, p.counterparty_name),
                p.purpose,
                p.amount,
            ),
        )
        for p in rows
    ]


def expected_items(
    session: Session, account_id: uuid.UUID, start: date, end: date
) -> list[ExpectedItem]:
    return outstanding(
        schedules(session, account_id), pending_entries(session, account_id), start, end
    )
