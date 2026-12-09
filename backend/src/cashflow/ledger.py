"""Stores what a fetch delivered and checks it against the balances the bank reports."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import cast

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from cashflow import coverage
from cashflow.camt import CamtEntry, CamtError, CamtReport, parse
from cashflow.classify import classify
from cashflow.models import (
    Account,
    BalanceSnapshot,
    PendingTransaction,
    Transaction,
)
from cashflow.normalize import normalize, with_hashes
from cashflow.sources.base import Balance, BankAccount, Statement
from cashflow.tolerance import Candidate, pair

HISTORY_DAYS = 90
"""How far back the bank delivers transactions."""
OVERLAP_DAYS = 14
REFETCH_INTERVAL = timedelta(minutes=15)


class FetchWarning(StrEnum):
    STATEMENT_INCONSISTENT = "statement_inconsistent"
    BALANCE_MISMATCH = "balance_mismatch"


def earliest_available(today: date) -> date:
    return today - timedelta(days=HISTORY_DAYS - 1)


def fetch_start(covered_to: date | None, today: date) -> date:
    """First day to request: everything since the last fetch with some overlap, but never more
    than the bank delivers."""
    earliest = earliest_available(today)
    if covered_to is None:
        return earliest
    return max(covered_to - timedelta(days=OVERLAP_DAYS), earliest)


def fetch_due(last_fetched_at: datetime | None, now: datetime) -> bool:
    return last_fetched_at is None or now - last_fetched_at >= REFETCH_INTERVAL


def statement_consistent(report: CamtReport) -> bool:
    if report.opening_balance is None or report.closing_balance is None:
        return True
    booked = sum((e.amount for e in report.entries if e.booked), Decimal(0))
    return report.opening_balance + booked == report.closing_balance


def balance_difference(
    current_balance: Decimal, booked_since_start: Decimal, reported_opening: Decimal
) -> Decimal:
    """Difference between the opening balance calculated back from the current balance and the
    stored transactions, and the opening balance the bank reported."""
    return current_balance - booked_since_start - reported_opening


@dataclass(frozen=True)
class FetchResult:
    new_count: int
    skipped_count: int
    warning: FetchWarning | None


def upsert_accounts(session: Session, accounts: Sequence[BankAccount]) -> list[Account]:
    stored = {a.iban: a for a in session.scalars(select(Account))}
    result = []
    for bank_account in accounts:
        account = stored.get(bank_account.iban)
        if account is None:
            account = Account(iban=bank_account.iban)
            session.add(account)
        account.name = bank_account.product_name or bank_account.iban
        account.bank_code = bank_account.bank_code
        account.product_name = bank_account.product_name
        account.owner_name = bank_account.owner_name
        account.supports_transactions = bank_account.supports_transactions
        result.append(account)
    session.flush()
    return result


def _reports(documents: Sequence[str], iban: str) -> list[CamtReport]:
    reports = [report for document in documents for report in parse(document)]
    for report in reports:
        if report.iban.replace(" ", "") != iban:
            raise CamtError(f"statement for another account: {report.iban}")
    return reports


def _transaction_row(
    account_id: uuid.UUID, entry: CamtEntry, hash_: str, source: str, now: datetime
) -> dict[str, object]:
    normalized = normalize(entry)
    return {
        "id": uuid.uuid4(),
        "account_id": account_id,
        "booking_date": entry.booking_date,
        "value_date": entry.value_date,
        "amount": entry.amount,
        "currency": entry.currency,
        "counterparty_name": normalized.counterparty_name,
        "counterparty_iban": entry.counterparty_iban,
        "purpose": normalized.purpose,
        "posting_text": entry.posting_text,
        "creditor_id": normalized.creditor_id,
        "mandate_ref": normalized.mandate_ref,
        "end_to_end_ref": normalized.end_to_end_ref,
        "card_payment": normalized.card_payment,
        "raw": {"camt": entry.xml},
        "hash": hash_,
        "source": source,
        "imported_at": now,
    }


def store_statement(
    session: Session,
    account: Account,
    start: date,
    statement: Statement,
    balance: Balance,
    source: str,
    today: date,
    now: datetime,
) -> FetchResult:
    """Stores one fetch of one account. Raises CamtError for unreadable statements."""
    booked_reports = _reports(statement.booked, account.iban)
    pending_reports = _reports(statement.pending, account.iban)
    booked = [e for report in booked_reports for e in report.entries if e.booked]
    pending = [e for report in booked_reports + pending_reports for e in report.entries]
    pending = [e for e in pending if not e.booked]

    rows = [
        _transaction_row(account.id, entry, hash_, source, now)
        for entry, hash_ in with_hashes(account.iban, booked)
    ]
    unknown = _without_known_hashes(session, rows)
    unknown = _replace_imported(session, account.id, unknown)
    new_count = 0
    if unknown:
        inserted = session.execute(
            insert(Transaction)
            .values(unknown)
            .on_conflict_do_nothing(index_elements=["hash"])
            .returning(Transaction.id)
        )
        new_count = len(inserted.all())

    session.execute(delete(PendingTransaction).where(PendingTransaction.account_id == account.id))
    for entry in pending:
        normalized = normalize(entry)
        session.add(
            PendingTransaction(
                account_id=account.id,
                booking_date=entry.booking_date,
                amount=entry.amount,
                counterparty_name=normalized.counterparty_name,
                purpose=normalized.purpose,
                creditor_id=normalized.creditor_id,
                raw={"camt": entry.xml},
                fetched_at=now,
            )
        )

    # A second fetch at the same moment replaces the balance of the first, so the latest stays
    # unambiguous.
    session.execute(
        delete(BalanceSnapshot).where(
            BalanceSnapshot.account_id == account.id, BalanceSnapshot.fetched_at == now
        )
    )
    session.add(
        BalanceSnapshot(
            account_id=account.id, date=balance.date, balance=balance.amount, fetched_at=now
        )
    )

    warning = None
    openings = [r.opening_balance for r in booked_reports if r.opening_balance is not None]
    if not all(statement_consistent(report) for report in booked_reports):
        warning = FetchWarning.STATEMENT_INCONSISTENT
    elif openings:
        session.flush()
        booked_since_start = session.scalar(
            select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.account_id == account.id, Transaction.booking_date >= start
            )
        )
        # Reports come in chronological order; the first opening balance is the one at start.
        if balance_difference(balance.amount, Decimal(booked_since_start or 0), openings[0]):
            warning = FetchWarning.BALANCE_MISMATCH

    coverage.add_fetch_period(session, account.id, start, today)
    coverage.refresh(session, account, now)
    classify(session, account.id)
    account.last_fetched_at = now

    return FetchResult(new_count=new_count, skipped_count=len(rows) - new_count, warning=warning)


def _without_known_hashes(
    session: Session, rows: list[dict[str, object]]
) -> list[dict[str, object]]:
    if not rows:
        return []
    known = set(
        session.scalars(
            select(Transaction.hash).where(Transaction.hash.in_([r["hash"] for r in rows]))
        )
    )
    return [r for r in rows if r["hash"] not in known]


# Fields a fetch brings for a transaction that so far only came from an account statement.
FETCHED_FIELDS = (
    "value_date",
    "currency",
    "counterparty_name",
    "counterparty_iban",
    "purpose",
    "posting_text",
    "creditor_id",
    "mandate_ref",
    "end_to_end_ref",
    "card_payment",
    "raw",
    "hash",
    "source",
)


def _replace_imported(
    session: Session, account_id: uuid.UUID, rows: list[dict[str, object]]
) -> list[dict[str, object]]:
    """Overwrites transactions imported from account statements with the fetched data of the
    same transaction, which carries more details. Keeps their id, order and statement. Returns
    the rows that are not known in any form."""
    if not rows:
        return []
    imported = list(
        session.scalars(
            select(Transaction)
            .where(
                Transaction.account_id == account_id,
                Transaction.source == "pdf",
                Transaction.booking_date.in_({r["booking_date"] for r in rows}),
            )
            .order_by(Transaction.booking_date, Transaction.seq)
        )
    )
    pairs = pair(
        [_candidate(r) for r in rows],
        [Candidate(t.booking_date, t.amount, t.counterparty_name, t.purpose) for t in imported],
    )
    for row_index, imported_index in pairs.items():
        row = rows[row_index]
        session.execute(
            update(Transaction)
            .where(Transaction.id == imported[imported_index].id)
            .values({field: row[field] for field in FETCHED_FIELDS})
        )
    return [r for i, r in enumerate(rows) if i not in pairs]


def _candidate(row: dict[str, object]) -> Candidate:
    return Candidate(
        cast(date, row["booking_date"]),
        cast(Decimal, row["amount"]),
        cast(str, row["counterparty_name"]),
        cast(str, row["purpose"]),
    )
