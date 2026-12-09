import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel

from cashflow.allowance import Anchor, account_allowance
from cashflow.api.accounts import supported_account
from cashflow.api.auth import CurrentUser
from cashflow.api.ledger import ExpectedOut
from cashflow.db import DbSession
from cashflow.fetching import today_in_berlin
from cashflow.runtime import RuntimeDep

router = APIRouter()


class NonMonthlyOut(BaseModel):
    counterparty_name: str
    amount: Decimal
    interval: int
    next_due: date


class AllowanceOut(BaseModel):
    anchor: Anchor
    today: date
    start: date | None = None
    end: date | None = None
    end_estimated: bool | None = None
    carried_over: Decimal | None = None
    fixed_income: Decimal | None = None
    fixed_expense: Decimal | None = None
    available: Decimal | None = None
    spent: Decimal | None = None
    remaining: Decimal | None = None
    days_left: int | None = None
    weekly: Decimal | None = None
    spent_this_week: Decimal | None = None
    expected: list[ExpectedOut] = []
    non_monthly: list[NonMonthlyOut] = []


@router.get("/allowance")
def get_allowance(
    account_id: uuid.UUID,
    _: CurrentUser,
    session: DbSession,
    runtime: RuntimeDep,
    day: date | None = None,
) -> AllowanceOut:
    """The variable allowance of the budget month that contains the day (default today). Without
    an anchor, or before its first anchor income, only the anchor is returned."""
    account = supported_account(session, account_id)
    today = today_in_berlin(runtime.clock)
    view = account_allowance(session, account, min(day or today, today), today)
    out = AllowanceOut(anchor=Anchor(account.budget_anchor), today=today)
    if view is None:
        return out
    a = view.allowance
    return out.model_copy(
        update={
            "start": a.month.start,
            "end": a.month.end,
            "end_estimated": a.month.end_estimated,
            "carried_over": a.carried_over,
            "fixed_income": a.fixed_income,
            "fixed_expense": a.fixed_expense,
            "available": a.available,
            "spent": a.spent,
            "remaining": a.remaining,
            "days_left": a.days_left,
            "weekly": a.weekly,
            "spent_this_week": a.spent_this_week,
            "expected": [ExpectedOut.model_validate(e, from_attributes=True) for e in a.expected],
            "non_monthly": [
                NonMonthlyOut.model_validate(n, from_attributes=True) for n in view.non_monthly
            ],
        }
    )
