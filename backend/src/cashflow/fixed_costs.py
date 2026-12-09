"""The fixed income and expenses that currently apply, as an amount per month.

Every fixed rule of an account with a booking counts with the amount of its last booking.
Quarterly and yearly ones count with their monthly share. A counterparty that missed its due
date by a whole interval has stopped and is left out.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from cashflow.expected import Plan, schedules
from cashflow.fixvar import Fixvar

CENT = Decimal("0.01")


@dataclass(frozen=True)
class FixedCost:
    rule_id: uuid.UUID
    counterparty_name: str
    amount: Decimal
    """Amount of the last booking."""
    interval: int
    monthly: Decimal
    last_booking: date
    next_due: date


@dataclass(frozen=True)
class FixedCosts:
    items: list[FixedCost] = field(default_factory=list)

    @property
    def income(self) -> Decimal:
        return sum((c.monthly for c in self.items if c.monthly > 0), Decimal(0))

    @property
    def expense(self) -> Decimal:
        """Positive, like the expenses of the monthly summary."""
        return sum((-c.monthly for c in self.items if c.monthly < 0), Decimal(0))

    @property
    def difference(self) -> Decimal:
        return self.income - self.expense


def fixed_costs(plans: Sequence[Plan], today: date) -> FixedCosts:
    items = [
        FixedCost(
            rule.id,
            plan.last.counterparty_name,
            plan.last.amount,
            plan.interval,
            (plan.last.amount / plan.interval).quantize(CENT, ROUND_HALF_UP),
            plan.last.date,
            plan.next_due,
        )
        for rule, plan in plans
        if rule.value == Fixvar.FIXED and plan.active(today)
    ]
    # Income first, then the largest amounts.
    items.sort(key=lambda c: (c.monthly < 0, -abs(c.monthly), c.counterparty_name))
    return FixedCosts(items)


def account_fixed_costs(session: Session, account_id: uuid.UUID, today: date) -> FixedCosts:
    return fixed_costs(schedules(session, account_id), today)
