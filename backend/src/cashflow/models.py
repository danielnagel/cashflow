import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

Money = Numeric(12, 2)
Timestamp = DateTime(timezone=True)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Account(Base):
    __tablename__ = "account"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    iban: Mapped[str] = mapped_column(String(34), unique=True)
    name: Mapped[str]
    bank_code: Mapped[str] = mapped_column(String(11))
    product_name: Mapped[str]
    owner_name: Mapped[str]
    supports_transactions: Mapped[bool]
    covered_from: Mapped[date | None]
    covered_to: Mapped[date | None]
    last_fetched_at: Mapped[datetime | None] = mapped_column(Timestamp)
    budget_anchor: Mapped[str] = mapped_column(default="none", server_default="none")
    """What starts a budget month: none, salary or deposit (around the first of the month)."""

    __table_args__ = (
        CheckConstraint("budget_anchor IN ('none', 'salary', 'deposit')", name="budget_anchor"),
    )


class AppUser(Base):
    __tablename__ = "app_user"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    totp_secret: Mapped[str]
    """Encrypted with the key from TOTP_ENCRYPTION_KEY."""
    created_at: Mapped[datetime] = mapped_column(Timestamp)


class Statement(Base):
    """An imported account statement. The file itself is not kept, only its data and hash."""

    __tablename__ = "statement"
    __table_args__ = (
        CheckConstraint("kind IN ('month', 'year')", name="kind"),
        UniqueConstraint("account_id", "period_start", "period_end"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("account.id"), index=True)
    layout: Mapped[str]
    kind: Mapped[str]
    number: Mapped[int]
    period_start: Mapped[date]
    period_end: Mapped[date]
    issued: Mapped[date]
    opening_balance: Mapped[Decimal] = mapped_column(Money)
    closing_balance: Mapped[Decimal] = mapped_column(Money)
    file_hash: Mapped[str] = mapped_column(String(64), unique=True)
    imported_at: Mapped[datetime] = mapped_column(Timestamp)


class Rule(Base):
    """A decision of the user about a counterparty, applied to its future transactions.

    Matches by creditor ID or IBAN where both sides have one, otherwise by name key, so a rule
    from a fetched transaction also applies to imported ones without creditor ID."""

    __tablename__ = "rule"
    __table_args__ = (
        CheckConstraint("type IN ('fixvar', 'label')", name="type"),
        CheckConstraint("direction IN ('in', 'out')", name="direction"),
        Index("ix_rule_account_id_type", "account_id", "type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("account.id"))
    type: Mapped[str]
    value: Mapped[str]
    direction: Mapped[str]
    """Incoming or outgoing. A fixed rule applies to its direction only, a variable one also to
    refunds in the other direction."""
    match_creditor_id: Mapped[str | None]
    match_iban: Mapped[str | None] = mapped_column(String(34))
    match_name: Mapped[str]
    match_purpose_keyword: Mapped[str | None]
    created_from_transaction_id: Mapped[uuid.UUID | None]
    created_at: Mapped[datetime] = mapped_column(Timestamp)


class Transaction(Base):
    __tablename__ = "transaction"
    __table_args__ = (
        CheckConstraint("source IN ('fints', 'pdf', 'fake')", name="source"),
        CheckConstraint("fixvar IN ('fixed', 'variable')", name="fixvar"),
        CheckConstraint(
            "fixvar_status IN ('uncategorized', 'suggested', 'confirmed')", name="fixvar_status"
        ),
        CheckConstraint("fixvar_confidence IN ('high', 'medium')", name="fixvar_confidence"),
        Index("ix_transaction_account_id_booking_date", "account_id", "booking_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(), unique=True)
    """Insertion order; orders transactions of the same day for the running balance."""
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("account.id"))
    booking_date: Mapped[date]
    value_date: Mapped[date | None]
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3))
    counterparty_name: Mapped[str]
    counterparty_iban: Mapped[str | None] = mapped_column(String(34))
    purpose: Mapped[str]
    posting_text: Mapped[str]
    creditor_id: Mapped[str | None]
    mandate_ref: Mapped[str | None]
    end_to_end_ref: Mapped[str | None]
    card_payment: Mapped[bool]
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)
    hash: Mapped[str] = mapped_column(String(64), unique=True)
    source: Mapped[str]
    imported_at: Mapped[datetime] = mapped_column(Timestamp)
    statement_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("statement.id"), index=True)
    """The account statement that contains this transaction, once one was imported."""
    fixvar: Mapped[str | None]
    fixvar_status: Mapped[str] = mapped_column(
        default="uncategorized", server_default="uncategorized"
    )
    fixvar_confidence: Mapped[str | None]
    rule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("rule.id", ondelete="SET NULL"), index=True
    )
    """The rule that decided fixvar."""
    manual_override: Mapped[bool] = mapped_column(default=False, server_default="false")
    """Decided for this transaction alone; no rule changes it."""


class PendingTransaction(Base):
    """Replaced completely by every fetch of the account."""

    __tablename__ = "pending_transaction"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("account.id"), index=True)
    booking_date: Mapped[date]
    amount: Mapped[Decimal] = mapped_column(Money)
    counterparty_name: Mapped[str]
    purpose: Mapped[str]
    creditor_id: Mapped[str | None]
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)
    fetched_at: Mapped[datetime] = mapped_column(Timestamp)


class BalanceSnapshot(Base):
    __tablename__ = "balance_snapshot"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("account.id"), index=True)
    date: Mapped[date]
    balance: Mapped[Decimal] = mapped_column(Money)
    fetched_at: Mapped[datetime] = mapped_column(Timestamp)


class FetchRun(Base):
    """One fetch of one account. Failures before an account is reached have no account."""

    __tablename__ = "fetch_run"
    __table_args__ = (CheckConstraint("status IN ('running', 'ok', 'error')", name="status"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("account.id"), index=True)
    started_at: Mapped[datetime] = mapped_column(Timestamp)
    finished_at: Mapped[datetime | None] = mapped_column(Timestamp)
    status: Mapped[str]
    new_count: Mapped[int] = mapped_column(default=0)
    skipped_count: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None]
    warning: Mapped[str | None]


class FetchPeriod(Base):
    """Days the bank delivered by fetches. Overlapping and adjacent periods are merged."""

    __tablename__ = "fetch_period"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("account.id"), index=True)
    period_start: Mapped[date]
    period_end: Mapped[date]


class CoverageGap(Base):
    """A period within the coverage of an account without any source: neither a fetch nor an
    account statement. Derived from both after every fetch and import."""

    __tablename__ = "coverage_gap"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("account.id"), index=True)
    gap_from: Mapped[date]
    gap_to: Mapped[date]
    detected_at: Mapped[datetime] = mapped_column(Timestamp)
