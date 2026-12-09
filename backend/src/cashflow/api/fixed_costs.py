import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel

from cashflow.api.accounts import supported_account
from cashflow.api.auth import CurrentUser
from cashflow.db import DbSession
from cashflow.fetching import today_in_berlin
from cashflow.fixed_costs import account_fixed_costs
from cashflow.runtime import RuntimeDep

router = APIRouter()


class FixedCostOut(BaseModel):
    rule_id: uuid.UUID
    counterparty_name: str
    amount: Decimal
    interval: int
    monthly: Decimal
    last_booking: date
    next_due: date


class FixedCostsOut(BaseModel):
    income: Decimal
    expense: Decimal
    difference: Decimal
    items: list[FixedCostOut]


@router.get("/fixed-costs")
def get_fixed_costs(
    account_id: uuid.UUID, _: CurrentUser, session: DbSession, runtime: RuntimeDep
) -> FixedCostsOut:
    """The fixed income and expenses of the account that currently apply, per month."""
    supported_account(session, account_id)
    costs = account_fixed_costs(session, account_id, today_in_berlin(runtime.clock))
    return FixedCostsOut(
        income=costs.income,
        expense=costs.expense,
        difference=costs.difference,
        items=[FixedCostOut.model_validate(c, from_attributes=True) for c in costs.items],
    )
