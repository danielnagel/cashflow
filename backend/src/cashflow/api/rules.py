import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from cashflow.api.accounts import supported_account
from cashflow.api.auth import CurrentUser
from cashflow.classify import RULE_TYPE, Scope, change_rule, delete_rule, fixvar_rules
from cashflow.db import DbSession
from cashflow.fixvar import Direction, Fixvar
from cashflow.models import Rule, Transaction

router = APIRouter()


class RuleOut(BaseModel):
    id: uuid.UUID
    value: Fixvar
    direction: Direction
    counterparty_name: str
    """Name of the newest transaction the rule decided, or its name key."""
    match_creditor_id: str | None
    match_iban: str | None
    match_name: str
    match_purpose_keyword: str | None
    transaction_count: int
    created_at: datetime


class RuleChange(BaseModel):
    value: Fixvar
    keyword: str | None = Field(default=None, max_length=100)
    scope: Scope = Scope.FUTURE


def _rule(session: Session, rule_id: uuid.UUID) -> Rule:
    rule = session.get(Rule, rule_id, with_for_update=True)
    if rule is None or rule.type != RULE_TYPE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="rule_not_found")
    return rule


@router.get("/rules")
def list_rules(account_id: uuid.UUID, _: CurrentUser, session: DbSession) -> list[RuleOut]:
    supported_account(session, account_id)
    rules = fixvar_rules(session, account_id)
    counts = dict(
        session.execute(
            select(Transaction.rule_id, func.count())
            .where(Transaction.account_id == account_id, Transaction.rule_id.is_not(None))
            .group_by(Transaction.rule_id)
        ).all()
    )
    # Oldest first, so the newest name of each rule remains.
    names = dict(
        session.execute(
            select(Transaction.rule_id, Transaction.counterparty_name)
            .where(Transaction.account_id == account_id, Transaction.rule_id.is_not(None))
            .order_by(Transaction.booking_date, Transaction.seq)
        ).all()
    )
    result = [
        RuleOut(
            id=r.id,
            value=Fixvar(r.value),
            direction=Direction(r.direction),
            counterparty_name=names.get(r.id, r.match_name),
            match_creditor_id=r.match_creditor_id,
            match_iban=r.match_iban,
            match_name=r.match_name,
            match_purpose_keyword=r.match_purpose_keyword,
            transaction_count=counts.get(r.id, 0),
            created_at=r.created_at,
        )
        for r in rules
    ]
    return sorted(result, key=lambda r: r.counterparty_name.casefold())


@router.patch("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def update_rule(rule_id: uuid.UUID, body: RuleChange, _: CurrentUser, session: DbSession) -> None:
    """Changes a rule for future transactions, or with scope "all" also for past ones."""
    with session.begin():
        change_rule(session, _rule(session, rule_id), body.value, body.keyword, body.scope)


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_rule(rule_id: uuid.UUID, _: CurrentUser, session: DbSession) -> None:
    with session.begin():
        delete_rule(session, _rule(session, rule_id))
