"""The variable allowance: what is left to spend in the budget month, and per week.

A budget month runs from one anchor income to the day before the next. The anchor is set per
account: the salary, or a deposit around the first of the month. Until the next anchor has
arrived, the end of the budget month is estimated.

    available = carried over + expected fixed income - expected fixed expenses
    remaining = available - variable spending so far
    weekly    = remaining / days left in the budget month * 7

The balance at the start of the budget month is carried over, so what remains is what is left
on the account once everything expected has been booked. Fixed transactions count with their
booked amount, or as expected if not booked yet. Everything not fixed counts as variable, refunds
reduce the spending.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from cashflow.classify import counterparty_of
from cashflow.expected import ExpectedItem, ExpectedSource, Plan, outstanding
from cashflow.expected import pending_entries as load_pending
from cashflow.expected import schedules as load_schedules
from cashflow.fixvar import SALARY_POSTING_TEXT, Fixvar, add_months, day_in, group_keys
from cashflow.models import Account, CoverageGap, Transaction
from cashflow.queries import balance_before

DEFAULT_SALARY_DAY = 26
SALARY_HISTORY_DAYS = 183
MIN_BUDGET_MONTH_DAYS = 15
"""A second salary within this many days of the first one does not start a new budget month."""
DEPOSIT_WINDOW = 3
"""A deposit up to this many days before or after the first starts the budget month."""


class Anchor(StrEnum):
    NONE = "none"
    SALARY = "salary"
    DEPOSIT = "deposit"


@dataclass(frozen=True)
class BudgetMonth:
    start: date
    end: date
    end_estimated: bool
    """The next anchor income has not arrived yet."""


@dataclass(frozen=True)
class Income:
    date: date
    amount: Decimal
    key: str
    """Counterparty group."""
    posting_text: str = ""


def salary_starts(incomes: Sequence[Income]) -> list[date]:
    starts: list[date] = []
    for income in sorted(incomes, key=lambda i: i.date):
        if income.posting_text != SALARY_POSTING_TEXT or income.amount <= 0:
            continue
        if not starts or (income.date - starts[-1]).days >= MIN_BUDGET_MONTH_DAYS:
            starts.append(income.date)
    return starts


def earliest_salary_day(starts: Sequence[date], day: date) -> int:
    """The earliest day of the month a salary arrived in the last six months. Salaries that came
    late, at the start of the following month, do not count."""
    recent = [
        s.day for s in starts if day - timedelta(days=SALARY_HISTORY_DAYS) < s <= day and s.day > 15
    ]
    return min(recent, default=DEFAULT_SALARY_DAY)


def salary_month(incomes: Sequence[Income], day: date) -> BudgetMonth | None:
    starts = salary_starts(incomes)
    before = [s for s in starts if s <= day]
    if not before:
        return None
    start = before[-1]
    later = [s for s in starts if s > day]
    if later:
        return BudgetMonth(start, later[0] - timedelta(days=1), end_estimated=False)
    expected_day = earliest_salary_day(starts, day)
    candidate = start + timedelta(days=MIN_BUDGET_MONTH_DAYS)
    expected = day_in(candidate.year, candidate.month, expected_day)
    if expected < candidate:
        following = add_months(date(candidate.year, candidate.month, 1), 1)
        expected = day_in(following.year, following.month, expected_day)
    return BudgetMonth(start, expected - timedelta(days=1), end_estimated=True)


def _window(first: date) -> tuple[date, date]:
    return first - timedelta(days=DEPOSIT_WINDOW), first + timedelta(days=DEPOSIT_WINDOW)


def deposit_start(incomes: Sequence[Income], first: date) -> date | None:
    """The first deposit around the first of the month from a counterparty that also deposits
    around the first of the month before or after; None if none has arrived."""

    def keys_around(day: date) -> set[str]:
        low, high = _window(day)
        return {i.key for i in incomes if low <= i.date <= high and i.amount > 0}

    low, high = _window(first)
    neighbours = keys_around(add_months(first, -1)) | keys_around(add_months(first, 1))
    found = sorted(
        i.date for i in incomes if low <= i.date <= high and i.amount > 0 and i.key in neighbours
    )
    return found[0] if found else None


def deposit_month(incomes: Sequence[Income], day: date, today: date) -> BudgetMonth:
    def start_of(first: date) -> tuple[date, bool]:
        """The start of the budget month that belongs to the given first of the month, and
        whether it is known yet. Without a deposit by the end of the window, it is the first."""
        found = deposit_start(incomes, first)
        if found is not None:
            return found, True
        return first, today > _window(first)[1]

    this_first = date(day.year, day.month, 1)
    next_first = add_months(this_first, 1)
    next_start, next_known = start_of(next_first)
    if next_known and next_start <= day:
        following, following_known = start_of(add_months(next_first, 1))
        return BudgetMonth(next_start, following - timedelta(days=1), not following_known)
    this_start, _ = start_of(this_first)
    if this_start > day:
        previous, _ = start_of(add_months(this_first, -1))
        return BudgetMonth(previous, this_start - timedelta(days=1), end_estimated=False)
    return BudgetMonth(this_start, next_start - timedelta(days=1), not next_known)


@dataclass(frozen=True)
class Booked:
    date: date
    amount: Decimal
    fixvar: str | None


@dataclass(frozen=True)
class Allowance:
    month: BudgetMonth
    today: date
    fixed_income: Decimal
    fixed_expense: Decimal
    """Positive."""
    spent: Decimal
    """Variable spending in the budget month, booked or pending at the bank."""
    spent_this_week: Decimal
    """Variable spending since Monday, or since the start of the budget month."""
    days_left: int
    expected: list[ExpectedItem]
    carried_over: Decimal = Decimal(0)
    """The balance at the start of the budget month."""

    @property
    def available(self) -> Decimal:
        return self.carried_over + self.fixed_income - self.fixed_expense

    @property
    def remaining(self) -> Decimal:
        return self.available - self.spent

    @property
    def weekly(self) -> Decimal | None:
        if self.days_left <= 0:
            return None
        return (self.remaining / self.days_left * 7).quantize(Decimal("0.01"))


def allowance(
    month: BudgetMonth,
    today: date,
    booked: Sequence[Booked],
    expected: Sequence[ExpectedItem],
    carried_over: Decimal = Decimal(0),
) -> Allowance:
    within = [b for b in booked if month.start <= b.date <= month.end]
    fixed = [b.amount for b in within if b.fixvar == Fixvar.FIXED]
    fixed += [e.amount for e in expected if e.fixed]
    variable = [b for b in within if b.fixvar != Fixvar.FIXED]
    pending_variable = [
        e.amount for e in expected if not e.fixed and e.source is ExpectedSource.BANK
    ]
    week_start = max(month.start, today - timedelta(days=today.weekday()))
    over = today > month.end
    days_left = 0 if over else max((month.end - max(today, month.start)).days + 1, 1)
    return Allowance(
        month=month,
        today=today,
        fixed_income=sum((a for a in fixed if a > 0), Decimal(0)),
        fixed_expense=sum((-a for a in fixed if a < 0), Decimal(0)),
        spent=sum((-a for a in [*(b.amount for b in variable), *pending_variable]), Decimal(0)),
        spent_this_week=sum(
            (-b.amount for b in variable if week_start <= b.date <= today), Decimal(0)
        ),
        days_left=days_left,
        expected=list(expected),
        carried_over=carried_over,
    )


@dataclass(frozen=True)
class NonMonthly:
    counterparty_name: str
    amount: Decimal
    interval: int
    next_due: date


def non_monthly(plans: Sequence[Plan], today: date) -> list[NonMonthly]:
    """Active fixed transactions due quarterly or yearly. Shown only, not set aside."""
    result = [
        NonMonthly(plan.last.counterparty_name, plan.last.amount, plan.interval, plan.next_due)
        for rule, plan in plans
        if plan.interval > 1 and rule.value == Fixvar.FIXED and plan.active(today)
    ]
    return sorted(result, key=lambda n: n.next_due)


@dataclass(frozen=True)
class AllowanceView:
    allowance: Allowance
    non_monthly: list[NonMonthly]


def _section_start(session: Session, account_id: uuid.UUID, day: date) -> date | None:
    """The first day after the newest gap before the day: budget months do not reach across."""
    return session.scalar(
        select(CoverageGap.gap_to)
        .where(CoverageGap.account_id == account_id, CoverageGap.gap_to < day)
        .order_by(CoverageGap.gap_to.desc())
        .limit(1)
    )


def account_allowance(
    session: Session, account: Account, day: date, today: date
) -> AllowanceView | None:
    """The allowance of the budget month that contains the day, or None without anchor."""
    anchor = Anchor(account.budget_anchor)
    if anchor is Anchor.NONE:
        return None
    rows = session.execute(
        select(
            Transaction.id,
            Transaction.booking_date,
            Transaction.amount,
            Transaction.fixvar,
            Transaction.posting_text,
            Transaction.creditor_id,
            Transaction.mandate_ref,
            Transaction.counterparty_iban,
            Transaction.counterparty_name,
        ).where(Transaction.account_id == account.id)
    ).all()
    gap_end = _section_start(session, account.id, day)
    keys = group_keys(counterparty_of(r) for r in rows)
    incomes = [
        Income(r.booking_date, r.amount, keys[counterparty_of(r)], r.posting_text)
        for r in rows
        if r.amount > 0 and (gap_end is None or r.booking_date > gap_end)
    ]
    if anchor is Anchor.SALARY:
        month = salary_month(incomes, day)
    else:
        month = deposit_month(incomes, day, today)
    if month is None:
        return None
    if gap_end is not None and month.start <= gap_end:
        month = BudgetMonth(gap_end + timedelta(days=1), month.end, month.end_estimated)

    plans = load_schedules(session, account.id)
    if month.end >= today:
        expected = outstanding(plans, load_pending(session, account.id), month.start, month.end)
    else:
        expected = []
    booked = [Booked(r.booking_date, r.amount, r.fixvar) for r in rows]
    carried_over = balance_before(session, account.id, month.start) or Decimal(0)
    return AllowanceView(
        allowance=allowance(month, today, booked, expected, carried_over),
        non_monthly=non_monthly(plans, today),
    )
