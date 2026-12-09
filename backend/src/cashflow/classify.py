"""Decides for every transaction whether it is fixed or variable.

Order: a decision for the single transaction stays, then a rule confirms, then the recognition
suggests. Transactions confirmed once keep their value; only rules changed with "also past"
rewrite them.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from cashflow.counterparty import Counterparty, same_name
from cashflow.fixvar import (
    Booking,
    Direction,
    Fixvar,
    Suggestion,
    direction_of,
    group_keys,
    suggest,
)
from cashflow.models import CoverageGap, Rule, Transaction

RULE_TYPE = "fixvar"


class Status(StrEnum):
    UNCATEGORIZED = "uncategorized"
    SUGGESTED = "suggested"
    CONFIRMED = "confirmed"


class Strength(StrEnum):
    CREDITOR = "creditor"
    IBAN = "iban"
    NAME = "name"


STRENGTH_ORDER = {Strength.CREDITOR: 0, Strength.IBAN: 1, Strength.NAME: 2}


def rule_match(
    rule: Rule, counterparty: Counterparty, purpose: str, amount: Decimal
) -> Strength | None:
    """How a rule matches a transaction, or None. A fixed rule matches its direction only, a
    variable one also refunds in the other direction. Creditor ID and IBAN decide where both
    sides have one; the name only when they do not."""
    if rule.direction != direction_of(amount) and rule.value == Fixvar.FIXED:
        return None
    keyword = rule.match_purpose_keyword
    if keyword and keyword.casefold() not in purpose.casefold():
        return None
    if rule.match_creditor_id and counterparty.creditor_id:
        return Strength.CREDITOR if rule.match_creditor_id == counterparty.creditor_id else None
    if rule.match_iban and counterparty.iban:
        return Strength.IBAN if rule.match_iban == counterparty.iban else None
    return Strength.NAME if same_name(rule.match_name, counterparty.name) else None


def best_rule(
    rules: Iterable[Rule], counterparty: Counterparty, purpose: str, amount: Decimal
) -> Rule | None:
    """The most specific matching rule: of the own direction before the other, with keyword
    before without, then by how it matches, then the newest."""
    best: tuple[tuple[int, int, int, float], Rule] | None = None
    for rule in rules:
        strength = rule_match(rule, counterparty, purpose, amount)
        if strength is None:
            continue
        rank = (
            0 if rule.direction == direction_of(amount) else 1,
            0 if rule.match_purpose_keyword else 1,
            STRENGTH_ORDER[strength],
            -rule.created_at.timestamp(),
        )
        if best is None or rank < best[0]:
            best = rank, rule
    return best[1] if best else None


def counterparty_of(row: Any) -> Counterparty:
    return Counterparty.of(
        row.creditor_id, row.mandate_ref, row.counterparty_iban, row.counterparty_name
    )


def fixvar_rules(session: Session, account_id: uuid.UUID) -> list[Rule]:
    return list(
        session.scalars(
            select(Rule)
            .where(Rule.account_id == account_id, Rule.type == RULE_TYPE)
            .order_by(Rule.created_at)
        )
    )


COLUMNS = (
    Transaction.id,
    Transaction.booking_date,
    Transaction.amount,
    Transaction.creditor_id,
    Transaction.mandate_ref,
    Transaction.counterparty_iban,
    Transaction.counterparty_name,
    Transaction.purpose,
    Transaction.posting_text,
    Transaction.fixvar,
    Transaction.fixvar_status,
    Transaction.fixvar_confidence,
    Transaction.rule_id,
    Transaction.manual_override,
)


def _rows(session: Session, account_id: uuid.UUID) -> Sequence[Any]:
    """Rows with the columns in COLUMNS."""
    return session.execute(
        select(*COLUMNS)
        .where(Transaction.account_id == account_id)
        .order_by(Transaction.booking_date, Transaction.seq)
    ).all()


def _sections(rows: Sequence[Any], gaps: Sequence[CoverageGap]) -> list[list[Any]]:
    sections: list[list[Any]] = [[] for _ in range(len(gaps) + 1)]
    for row in rows:
        index = sum(1 for g in gaps if row.booking_date > g.gap_to)
        sections[index].append(row)
    return sections


def _suggestions(
    rows: Sequence[Any], gaps: Sequence[CoverageGap]
) -> dict[uuid.UUID, Suggestion | None]:
    result: dict[uuid.UUID, Suggestion | None] = {}
    for section in _sections(rows, gaps):
        bookings = [
            Booking(r.id, r.booking_date, r.amount, counterparty_of(r), r.posting_text)
            for r in section
        ]
        result.update(suggest(bookings))  # type: ignore[arg-type]
    return result


def classify(session: Session, account_id: uuid.UUID) -> None:
    """Applies rules and recognition to every transaction of the account that is not
    confirmed yet."""
    gaps = list(
        session.scalars(
            select(CoverageGap)
            .where(CoverageGap.account_id == account_id)
            .order_by(CoverageGap.gap_from)
        )
    )
    rows = _rows(session, account_id)
    rules = fixvar_rules(session, account_id)
    suggestions: dict[uuid.UUID, Suggestion | None] | None = None
    changes = []
    for row in rows:
        if row.manual_override or row.fixvar_status == Status.CONFIRMED:
            continue
        rule = best_rule(rules, counterparty_of(row), row.purpose, row.amount)
        target: tuple[str | None, str, str | None, uuid.UUID | None]
        if rule is not None:
            target = (rule.value, Status.CONFIRMED.value, None, rule.id)
        else:
            if suggestions is None:
                suggestions = _suggestions(rows, gaps)
            suggestion = suggestions.get(row.id)
            if suggestion is None:
                target = (None, Status.UNCATEGORIZED.value, None, None)
            else:
                confidence = suggestion.confidence.value if suggestion.confidence else None
                target = (suggestion.value.value, Status.SUGGESTED.value, confidence, None)
        if target != (row.fixvar, row.fixvar_status, row.fixvar_confidence, row.rule_id):
            fixvar, status, confidence, rule_id = target
            changes.append(
                {
                    "id": row.id,
                    "fixvar": fixvar,
                    "fixvar_status": status,
                    "fixvar_confidence": confidence,
                    "rule_id": rule_id,
                }
            )
    if changes:
        session.execute(update(Transaction), changes)
    session.flush()


@dataclass(frozen=True)
class ReviewItem:
    id: uuid.UUID
    booking_date: date
    amount: Any
    counterparty_name: str
    purpose: str
    fixvar: str | None
    fixvar_status: str
    fixvar_confidence: str | None


@dataclass(frozen=True)
class ReviewGroup:
    key: str
    direction: Direction
    counterparty_name: str
    suggestion: Fixvar | None
    confidence: str | None
    items: list[ReviewItem]


def review_groups(session: Session, account_id: uuid.UUID) -> list[ReviewGroup]:
    """Transactions still to be reviewed, one group per counterparty and direction, newest group
    first. The
    suggestion of a group is the one of its newest transaction."""
    rows = _rows(session, account_id)
    keys = group_keys(counterparty_of(r) for r in rows)
    grouped: defaultdict[str, list[Any]] = defaultdict(list)
    for row in rows:
        if not row.manual_override and row.fixvar_status != Status.CONFIRMED:
            grouped[f"{keys[counterparty_of(row)]}>{direction_of(row.amount)}"].append(row)
    groups = []
    for key, members in grouped.items():
        newest = members[-1]
        groups.append(
            ReviewGroup(
                key=key,
                direction=direction_of(newest.amount),
                counterparty_name=newest.counterparty_name,
                suggestion=Fixvar(newest.fixvar)
                if newest.fixvar_status == Status.SUGGESTED and newest.fixvar
                else None,
                confidence=newest.fixvar_confidence,
                items=[
                    ReviewItem(
                        r.id,
                        r.booking_date,
                        r.amount,
                        r.counterparty_name,
                        r.purpose,
                        r.fixvar,
                        r.fixvar_status,
                        r.fixvar_confidence,
                    )
                    for r in reversed(members)
                ],
            )
        )
    groups.sort(key=lambda g: (g.items[0].booking_date, g.key), reverse=True)
    return groups


def review_count(session: Session, account_id: uuid.UUID) -> int:
    return (
        session.scalar(
            select(func.count()).where(
                Transaction.account_id == account_id,
                Transaction.fixvar_status != Status.CONFIRMED.value,
                Transaction.manual_override.is_(False),
            )
        )
        or 0
    )


class Decision(StrEnum):
    ACCEPT = "accept"
    """Take over the suggestion of each group."""
    FIXED = "fixed"
    VARIABLE = "variable"
    NONE = "none"
    """Leave uncategorised; reviewed, but without rule."""


def _rule_for(
    session: Session, account_id: uuid.UUID, row: Any, value: Fixvar, now: datetime
) -> Rule:
    """The rule for the counterparty of the transaction: an existing one with the same keys gets
    the new value, otherwise a new one is created."""
    counterparty = counterparty_of(row)
    direction = direction_of(row.amount)
    for rule in fixvar_rules(session, account_id):
        if (
            rule.direction == direction
            and rule.match_purpose_keyword is None
            and rule.match_creditor_id == counterparty.creditor_id
            and rule.match_iban == counterparty.iban
            and rule.match_name == counterparty.name
        ):
            rule.value = value.value
            return rule
    rule = Rule(
        account_id=account_id,
        type=RULE_TYPE,
        value=value.value,
        direction=direction.value,
        match_creditor_id=counterparty.creditor_id,
        match_iban=counterparty.iban,
        match_name=counterparty.name,
        match_purpose_keyword=None,
        created_from_transaction_id=row.id,
        created_at=now,
    )
    session.add(rule)
    session.flush()
    return rule


def _confirm(session: Session, ids: Sequence[uuid.UUID], value: str | None, **extra: Any) -> None:
    if ids:
        session.execute(
            update(Transaction)
            .where(Transaction.id.in_(ids))
            .values(
                fixvar=value,
                fixvar_status=Status.CONFIRMED.value,
                fixvar_confidence=None,
                **extra,
            )
        )


def decide(
    session: Session, account_id: uuid.UUID, keys: Sequence[str], decision: Decision, now: datetime
) -> int:
    """Applies a decision to review groups. Every decision but NONE becomes a rule, which then
    also confirms other open transactions of the counterparty. Returns the number of groups
    decided."""
    groups = {g.key: g for g in review_groups(session, account_id)}
    decided = 0
    for key in keys:
        group = groups.get(key)
        if group is None:
            continue
        ids = [item.id for item in group.items]
        if decision is Decision.NONE:
            _confirm(session, ids, None, rule_id=None, manual_override=True)
            decided += 1
            continue
        value = group.suggestion if decision is Decision.ACCEPT else Fixvar(decision.value)
        if value is None:
            continue
        newest = session.execute(select(*COLUMNS).where(Transaction.id == ids[0])).one()
        rule = _rule_for(session, account_id, newest, value, now)
        _confirm(session, ids, rule.value, rule_id=rule.id)
        decided += 1
    classify(session, account_id)
    return decided


class Scope(StrEnum):
    SINGLE = "single"
    """Only this transaction."""
    FUTURE = "future"
    """The rule of the counterparty; past confirmed transactions stay."""
    ALL = "all"
    """The rule of the counterparty, applied to its past transactions as well."""


def _apply_to_past(session: Session, account_id: uuid.UUID, rule: Rule) -> None:
    """Confirms the past transactions the rule decides: those it is the best rule for."""
    rows = _rows(session, account_id)
    rules = fixvar_rules(session, account_id)

    def decides(r: Any) -> bool:
        best = best_rule(rules, counterparty_of(r), r.purpose, r.amount)
        return best is not None and best.id == rule.id

    ids = [r.id for r in rows if not r.manual_override and (r.rule_id == rule.id or decides(r))]
    _confirm(session, ids, rule.value, rule_id=rule.id)


def change_transaction(
    session: Session, transaction: Transaction, value: Fixvar, scope: Scope, now: datetime
) -> None:
    account_id = transaction.account_id
    if scope is Scope.SINGLE:
        _confirm(session, [transaction.id], value.value, rule_id=None, manual_override=True)
    else:
        rules = fixvar_rules(session, account_id)
        row = session.execute(select(*COLUMNS).where(Transaction.id == transaction.id)).one()
        rule = best_rule(rules, counterparty_of(row), row.purpose, row.amount)
        if rule is None:
            rule = _rule_for(session, account_id, row, value, now)
        rule.value = value.value
        session.flush()
        _confirm(session, [transaction.id], value.value, rule_id=rule.id, manual_override=False)
        if scope is Scope.ALL:
            _apply_to_past(session, account_id, rule)
    session.expire(transaction)
    classify(session, account_id)


def change_rule(
    session: Session, rule: Rule, value: Fixvar, keyword: str | None, scope: Scope
) -> None:
    rule.value = value.value
    rule.match_purpose_keyword = keyword or None
    session.flush()
    if scope is Scope.ALL:
        _apply_to_past(session, rule.account_id, rule)
    classify(session, rule.account_id)


def delete_rule(session: Session, rule: Rule) -> None:
    """Transactions it confirmed stay as they are; the next ones are reviewed again."""
    account_id = rule.account_id
    session.execute(update(Transaction).where(Transaction.rule_id == rule.id).values(rule_id=None))
    session.delete(rule)
    session.flush()
    classify(session, account_id)
