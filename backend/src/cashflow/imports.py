"""Import of account statements (PDF): check, preview and store, one statement at a time.

A statement is imported completely or not at all. Its transactions are compared with what is
stored: the same statement again is recognised by its file or its period, transactions a fetch
already delivered by the tolerance match. Those stay as fetched and are only linked to the
statement.
"""

import hashlib
import json
import uuid
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from cashflow import coverage
from cashflow.classify import classify
from cashflow.models import Account, Statement, Transaction
from cashflow.normalize import CARD_PREFIX
from cashflow.statement_pdf import ParsedBooking, ParsedStatement, UnreadableStatementError, parse
from cashflow.tolerance import Candidate, pair

MAX_FILE_SIZE = 10 * 1024 * 1024
SOURCE = "pdf"


class ImportStatus(StrEnum):
    NEW = "new"
    """Passed all checks; the preview would import it."""
    IMPORTED = "imported"
    ALREADY_IMPORTED = "already_imported"
    REJECTED = "rejected"


class RejectReason(StrEnum):
    TOO_LARGE = "too_large"
    UNREADABLE = "unreadable"
    UNKNOWN_LAYOUT = "unknown_layout"
    NOT_BALANCED = "not_balanced"
    OUTSIDE_PERIOD = "outside_period"
    UNKNOWN_ACCOUNT = "unknown_account"


@dataclass(frozen=True)
class ToleranceMatch:
    """A transaction of the statement that a fetch already delivered with other texts."""

    booking_date: str
    amount: Decimal
    statement_name: str
    statement_purpose: str
    fetched_name: str
    fetched_purpose: str


@dataclass(frozen=True)
class _Planned:
    booking: ParsedBooking
    hash: str
    known: bool
    """Stored with exactly this hash already."""
    fetched_id: uuid.UUID | None
    """The fetched transaction that is the same by tolerance."""


@dataclass(frozen=True)
class StatementCheck:
    file_name: str
    file_hash: str
    status: ImportStatus
    reason: RejectReason | None = None
    statement: ParsedStatement | None = None
    account_id: uuid.UUID | None = None
    account_name: str | None = None
    matches: tuple[ToleranceMatch, ...] = ()
    planned: tuple[_Planned, ...] = field(default=(), repr=False)

    @property
    def new_count(self) -> int:
        return sum(1 for p in self.planned if not p.known and p.fetched_id is None)

    @property
    def known_count(self) -> int:
        return sum(1 for p in self.planned if p.known)


def file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def booking_hash(iban: str, booking: ParsedBooking, occurrence: int) -> str:
    """Built from the lines as printed, like the hash of fetched transactions from the raw
    fields. The source is part of it, so the two kinds never collide."""
    fields = [
        SOURCE,
        iban,
        booking.booking_date.isoformat(),
        f"{booking.amount:.2f}",
        "\n".join(booking.lines),
        str(occurrence),
    ]
    payload = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _with_hashes(
    iban: str, bookings: Sequence[ParsedBooking]
) -> Iterator[tuple[ParsedBooking, str]]:
    seen: Counter[tuple[str, str, str]] = Counter()
    for booking in bookings:
        identity = (
            booking.booking_date.isoformat(),
            f"{booking.amount:.2f}",
            "\n".join(booking.lines),
        )
        yield booking, booking_hash(iban, booking, seen[identity])
        seen[identity] += 1


def _counterparty(booking: ParsedBooking) -> tuple[str, bool]:
    name = booking.counterparty_name.strip()
    if name.startswith(CARD_PREFIX):
        return name.removeprefix(CARD_PREFIX).strip(), True
    return name, False


def _purpose(booking: ParsedBooking) -> str:
    return " ".join(booking.purpose_lines)


def check(session: Session, file_name: str, data: bytes, lock: bool = False) -> StatementCheck:
    """Reads a statement and compares it with what is stored, without changing anything.
    With `lock`, the account stays locked until the end of the transaction, so that no fetch
    stores transactions between this check and the import."""
    result = StatementCheck(file_name, file_hash(data), ImportStatus.REJECTED)
    if len(data) > MAX_FILE_SIZE:
        return replace(result, reason=RejectReason.TOO_LARGE)
    try:
        statement = parse(data)
    except UnreadableStatementError as error:
        return replace(result, reason=RejectReason(error.reason))

    query = select(Account).where(Account.iban == statement.iban)
    account = session.scalar(query.with_for_update() if lock else query)
    result = replace(
        result,
        statement=statement,
        account_id=account.id if account else None,
        account_name=account.name if account else None,
    )
    if account is None or not account.supports_transactions:
        return replace(result, reason=RejectReason.UNKNOWN_ACCOUNT)
    if not statement.balanced:
        return replace(result, reason=RejectReason.NOT_BALANCED)
    if not statement.within_period:
        return replace(result, reason=RejectReason.OUTSIDE_PERIOD)

    duplicate = session.scalar(
        select(Statement.id).where(
            or_(
                Statement.file_hash == result.file_hash,
                (Statement.account_id == account.id)
                & (Statement.period_start == statement.period_start)
                & (Statement.period_end == statement.period_end),
            )
        )
    )
    if duplicate is not None:
        return replace(result, status=ImportStatus.ALREADY_IMPORTED)

    planned, matches = _plan(session, account, statement)
    return replace(result, status=ImportStatus.NEW, matches=tuple(matches), planned=tuple(planned))


def _plan(
    session: Session, account: Account, statement: ParsedStatement
) -> tuple[list[_Planned], list[ToleranceMatch]]:
    hashed = list(_with_hashes(account.iban, statement.bookings))
    known = set(
        session.scalars(
            select(Transaction.hash).where(Transaction.hash.in_([h for _, h in hashed]))
        )
    )
    open_bookings = [(b, h) for b, h in hashed if h not in known]
    fetched = list(
        session.scalars(
            select(Transaction)
            .where(
                Transaction.account_id == account.id,
                Transaction.source != SOURCE,
                Transaction.statement_id.is_(None),
                Transaction.booking_date.in_({b.booking_date for b, _ in open_bookings}),
            )
            .order_by(Transaction.booking_date, Transaction.seq)
        )
    )
    pairs = pair(
        [
            Candidate(b.booking_date, b.amount, b.counterparty_name, _purpose(b))
            for b, _ in open_bookings
        ],
        [Candidate(t.booking_date, t.amount, t.counterparty_name, t.purpose) for t in fetched],
    )
    by_hash = {h: fetched[pairs[i]] for i, (_, h) in enumerate(open_bookings) if i in pairs}

    planned = []
    matches = []
    for booking, hash_ in hashed:
        match = by_hash.get(hash_)
        planned.append(_Planned(booking, hash_, hash_ in known, match.id if match else None))
        if match is not None:
            matches.append(
                ToleranceMatch(
                    booking_date=booking.booking_date.isoformat(),
                    amount=booking.amount,
                    statement_name=booking.counterparty_name,
                    statement_purpose=_purpose(booking),
                    fetched_name=match.counterparty_name,
                    fetched_purpose=match.purpose,
                )
            )
    return planned, matches


def store(session: Session, file_name: str, data: bytes, now: datetime) -> StatementCheck:
    """Imports the statement if it passes all checks. The caller commits."""
    result = check(session, file_name, data, lock=True)
    if result.status is not ImportStatus.NEW or result.statement is None:
        return result
    account = session.get_one(Account, result.account_id)
    statement = result.statement

    row = Statement(
        account_id=account.id,
        layout=statement.layout,
        kind=statement.kind.value,
        number=statement.number,
        period_start=statement.period_start,
        period_end=statement.period_end,
        issued=statement.issued,
        opening_balance=statement.opening_balance,
        closing_balance=statement.closing_balance,
        file_hash=result.file_hash,
        imported_at=now,
    )
    session.add(row)
    session.flush()

    fetched_ids = [p.fetched_id for p in result.planned if p.fetched_id is not None]
    if fetched_ids:
        session.execute(
            update(Transaction).where(Transaction.id.in_(fetched_ids)).values(statement_id=row.id)
        )
    new_rows = [
        _transaction_row(account.id, row.id, p.booking, p.hash, now)
        for p in result.planned
        if not p.known and p.fetched_id is None
    ]
    if new_rows:
        session.execute(
            insert(Transaction).values(new_rows).on_conflict_do_nothing(index_elements=["hash"])
        )
    coverage.refresh(session, account, now)
    classify(session, account.id)
    return replace(result, status=ImportStatus.IMPORTED)


def _transaction_row(
    account_id: uuid.UUID,
    statement_id: uuid.UUID,
    booking: ParsedBooking,
    hash_: str,
    now: datetime,
) -> dict[str, object]:
    name, card_payment = _counterparty(booking)
    return {
        "id": uuid.uuid4(),
        "account_id": account_id,
        "statement_id": statement_id,
        "booking_date": booking.booking_date,
        "value_date": booking.value_date,
        "amount": booking.amount,
        "currency": "EUR",
        "counterparty_name": name,
        "counterparty_iban": None,
        "purpose": _purpose(booking),
        "posting_text": booking.posting_text,
        "creditor_id": None,
        "mandate_ref": booking.mandate_ref,
        "end_to_end_ref": booking.reference,
        "card_payment": card_payment,
        "raw": {"pdf": list(booking.lines)},
        "hash": hash_,
        "source": SOURCE,
        "imported_at": now,
    }


@dataclass(frozen=True)
class StoredStatement:
    statement: Statement
    transaction_count: int
    chain_broken: bool
    """The opening balance differs from the closing balance of the statement right before."""


def stored_statements(session: Session, account_id: uuid.UUID) -> list[StoredStatement]:
    counts = dict(
        session.execute(
            select(Transaction.statement_id, func.count())
            .where(Transaction.account_id == account_id, Transaction.statement_id.is_not(None))
            .group_by(Transaction.statement_id)
        ).all()
    )
    statements = list(
        session.scalars(
            select(Statement)
            .where(Statement.account_id == account_id)
            .order_by(Statement.period_start)
        )
    )
    result = []
    previous: Statement | None = None
    for statement in statements:
        follows = (
            previous is not None
            and previous.period_end + timedelta(days=1) == statement.period_start
        )
        broken = (
            follows
            and previous is not None
            and (previous.closing_balance != statement.opening_balance)
        )
        result.append(StoredStatement(statement, counts.get(statement.id, 0), broken))
        previous = statement
    return result
