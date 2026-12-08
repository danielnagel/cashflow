"""What is still expected in a period: transactions the bank has announced (pending) and fixed
transactions by rule that are due but not booked yet.

A rule is due on the usual day of its counterparty, in the month that follows its last booking
by the interval of the rule (monthly, quarterly, yearly). A booking a few days early or late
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
from cashflow.fixvar import INTERVALS, Fixvar, day_in, month_index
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
    schedules: dict[uuid.UUID, tuple[Rule, Schedule]],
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
    pending_by_rule: defaultdict[uuid.UUID, list[date]] = defaultdict(list)
    for p in pending:
        if p.rule is not None:
            pending_by_rule[p.rule.id].append(p.date)
    for rule_id, (rule, plan) in schedules.items():
        if rule.value != Fixvar.FIXED:
            continue
        due = due_in_period(plan, start, end)
        if due is None:
            continue
        if any(abs((d - due).days) <= PENDING_MATCH_DAYS for d in pending_by_rule[rule_id]):
            continue
        items.append(
            ExpectedItem(
                date=due,
                counterparty_name=plan.last.counterparty_name,
                amount=plan.last.amount,
                source=ExpectedSource.RULE,
                fixed=True,
                rule_id=rule_id,
                interval=plan.interval,
            )
        )
    items.sort(key=lambda i: (i.date, i.counterparty_name))
    return items


def schedules(session: Session, account_id: uuid.UUID) -> dict[uuid.UUID, tuple[Rule, Schedule]]:
    """The schedule of every rule of the account, from the bookings it confirmed."""
    rules = {r.id: r for r in fixvar_rules(session, account_id)}
    if not rules:
        return {}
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
    result = {}
    for rule_id, found in occurrences.items():
        plan = schedule(found)
        if plan is not None:
            result[rule_id] = (rules[rule_id], plan)
    return result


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
                rules, Counterparty.of(p.creditor_id, None, None, p.counterparty_name), p.purpose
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
