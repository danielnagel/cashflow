import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from cashflow.api.accounts import supported_account
from cashflow.api.auth import CurrentUser
from cashflow.classify import Scope, Status, change_transaction
from cashflow.db import DbSession
from cashflow.expected import ExpectedSource, expected_items
from cashflow.fetching import today_in_berlin
from cashflow.fixvar import Confidence, Fixvar
from cashflow.models import Transaction
from cashflow.queries import (
    Kind,
    Month,
    MonthSummary,
    SortField,
    SortOrder,
    TransactionFilter,
    monthly_summary,
    pending_transactions,
    transactions,
)
from cashflow.runtime import RuntimeDep

router = APIRouter()

MAX_MONTHS = 120
MAX_PAGE_SIZE = 200


class ExpectedOut(BaseModel):
    date: date
    counterparty_name: str
    amount: Decimal
    source: ExpectedSource
    fixed: bool
    rule_id: uuid.UUID | None
    interval: int | None


class MonthOut(BaseModel):
    month: str
    income: Decimal
    expense: Decimal
    diff: Decimal
    complete: bool
    pending_income: Decimal | None = None
    """Only for the current month: still expected until its end."""
    pending_expense: Decimal | None = None
    forecast: Decimal | None = None
    """Difference at the end of the month, with everything expected."""
    pending_items: list[ExpectedOut] | None = None


class TransactionOut(BaseModel):
    id: uuid.UUID
    booking_date: date
    value_date: date | None
    amount: Decimal
    currency: str
    counterparty_name: str
    counterparty_iban: str | None
    purpose: str
    posting_text: str
    card_payment: bool
    balance_after: Decimal | None
    fixvar: Fixvar | None
    fixvar_status: Status
    fixvar_confidence: Confidence | None
    rule_id: uuid.UUID | None
    manual_override: bool


class FixvarChange(BaseModel):
    value: Fixvar
    scope: Scope


class PendingOut(BaseModel):
    id: uuid.UUID
    booking_date: date
    amount: Decimal
    counterparty_name: str
    purpose: str


class TransactionList(BaseModel):
    items: list[TransactionOut]
    total: int
    page: int
    page_size: int
    pending: list[PendingOut]


def _month(value: str) -> Month:
    try:
        return Month.parse(value)
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_month") from None


def _month_out(
    session: Session, account_id: uuid.UUID, month: MonthSummary, current: bool
) -> MonthOut:
    out = MonthOut(
        month=str(month.month),
        income=month.income,
        expense=month.expense,
        diff=month.diff,
        complete=month.complete,
    )
    if not current:
        return out
    items = expected_items(session, account_id, month.month.first_day, month.month.last_day)
    pending_income = sum((i.amount for i in items if i.amount > 0), Decimal(0))
    pending_expense = sum((-i.amount for i in items if i.amount < 0), Decimal(0))
    return out.model_copy(
        update={
            "pending_income": pending_income,
            "pending_expense": pending_expense,
            "forecast": month.diff + pending_income - pending_expense,
            "pending_items": [ExpectedOut.model_validate(i, from_attributes=True) for i in items],
        }
    )


@router.get("/summary/monthly")
def summary(
    account_id: uuid.UUID,
    _: CurrentUser,
    session: DbSession,
    runtime: RuntimeDep,
    from_: Annotated[str, Query(alias="from")],
    to: str,
) -> list[MonthOut]:
    """Booked income and expenses per month. The current month also shows what is still
    expected until its end."""
    account = supported_account(session, account_id)
    first, last = _month(from_), _month(to)
    months = (last.year - first.year) * 12 + last.month - first.month + 1
    if not 1 <= months <= MAX_MONTHS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_range")
    current = Month.of(today_in_berlin(runtime.clock))
    return [
        _month_out(session, account_id, m, m.month == current)
        for m in monthly_summary(session, account, first, last)
    ]


@router.get("/transactions")
def list_transactions(
    account_id: uuid.UUID,
    _: CurrentUser,
    session: DbSession,
    month: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    type_: Annotated[Kind, Query(alias="type")] = Kind.ALL,
    q: Annotated[str, Query(max_length=200)] = "",
    sort: SortField = SortField.BOOKING_DATE,
    order: SortOrder = SortOrder.DESC,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> TransactionList:
    supported_account(session, account_id)
    start, end = from_date, to_date
    if month is not None:
        selected = _month(month)
        start, end = selected.first_day, selected.last_day
    where = TransactionFilter(start=start, end=end, kind=type_, search=q)

    result = transactions(session, account_id, where, sort, order, page, page_size)
    pending = pending_transactions(session, account_id, where)
    return TransactionList(
        items=[TransactionOut.model_validate(row, from_attributes=True) for row in result.items],
        total=result.total,
        page=page,
        page_size=page_size,
        pending=[PendingOut.model_validate(p, from_attributes=True) for p in pending],
    )


@router.put("/transactions/{transaction_id}/fixvar", status_code=status.HTTP_204_NO_CONTENT)
def change_fixvar(
    transaction_id: uuid.UUID,
    body: FixvarChange,
    _: CurrentUser,
    session: DbSession,
    runtime: RuntimeDep,
) -> None:
    """Fixed or variable for one transaction alone, or as rule for its counterparty."""
    with session.begin():
        transaction = session.get(Transaction, transaction_id, with_for_update=True)
        if transaction is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="transaction_not_found")
        change_transaction(session, transaction, body.value, body.scope, runtime.clock())
