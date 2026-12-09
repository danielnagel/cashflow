import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from cashflow.api.accounts import supported_account
from cashflow.api.auth import CurrentUser
from cashflow.classify import Decision, Status, decide, review_count, review_groups
from cashflow.db import DbSession
from cashflow.fixvar import Confidence, Direction, Fixvar
from cashflow.runtime import RuntimeDep

router = APIRouter()

MAX_ITEMS_PER_GROUP = 20


class ReviewItemOut(BaseModel):
    id: uuid.UUID
    booking_date: date
    amount: Decimal
    counterparty_name: str
    purpose: str
    fixvar: Fixvar | None
    fixvar_status: Status
    fixvar_confidence: Confidence | None


class ReviewGroupOut(BaseModel):
    key: str
    direction: Direction
    counterparty_name: str
    suggestion: Fixvar | None
    confidence: Confidence | None
    count: int
    items: list[ReviewItemOut]
    """The newest transactions of the group."""


class ReviewOut(BaseModel):
    count: int
    """Transactions to review."""
    groups: list[ReviewGroupOut]


class DecisionIn(BaseModel):
    account_id: uuid.UUID
    keys: list[str] = Field(min_length=1, max_length=10_000)
    decision: Decision


class DecisionOut(BaseModel):
    decided: int


@router.get("/review")
def review(account_id: uuid.UUID, _: CurrentUser, session: DbSession) -> ReviewOut:
    """Transactions still to be reviewed, grouped by counterparty."""
    supported_account(session, account_id)
    groups = review_groups(session, account_id)
    return ReviewOut(
        count=review_count(session, account_id),
        groups=[
            ReviewGroupOut(
                key=g.key,
                direction=g.direction,
                counterparty_name=g.counterparty_name,
                suggestion=g.suggestion,
                confidence=Confidence(g.confidence) if g.confidence else None,
                count=len(g.items),
                items=[
                    ReviewItemOut.model_validate(i, from_attributes=True)
                    for i in g.items[:MAX_ITEMS_PER_GROUP]
                ],
            )
            for g in groups
        ],
    )


@router.post("/review/decide")
def decide_groups(
    body: DecisionIn, _: CurrentUser, session: DbSession, runtime: RuntimeDep
) -> DecisionOut:
    """Decides whole groups: accept their suggestions, fixed or variable (each becomes a rule)
    or leave them uncategorised."""
    with session.begin():
        supported_account(session, body.account_id)
        decided = decide(session, body.account_id, body.keys, body.decision, runtime.clock())
    return DecisionOut(decided=decided)
