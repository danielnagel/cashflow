"""create statement and fetch_period

Revision ID: 0003
Revises: 0002
"""

import uuid
from collections.abc import Sequence
from datetime import date, timedelta

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "statement",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("layout", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("issued", sa.Date(), nullable=False),
        sa.Column("opening_balance", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("closing_balance", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("file_hash", sa.String(length=64), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('month', 'year')", name=op.f("ck_statement_kind")),
        sa.ForeignKeyConstraint(
            ["account_id"], ["account.id"], name=op.f("fk_statement_account_id_account")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_statement")),
        sa.UniqueConstraint(
            "account_id",
            "period_start",
            "period_end",
            name=op.f("uq_statement_account_id"),
        ),
        sa.UniqueConstraint("file_hash", name=op.f("uq_statement_file_hash")),
    )
    op.create_index(op.f("ix_statement_account_id"), "statement", ["account_id"], unique=False)
    op.add_column("transaction", sa.Column("statement_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_transaction_statement_id"), "transaction", ["statement_id"], unique=False
    )
    op.create_foreign_key(
        op.f("fk_transaction_statement_id_statement"),
        "transaction",
        "statement",
        ["statement_id"],
        ["id"],
    )
    op.create_table(
        "fetch_period",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"], ["account.id"], name=op.f("fk_fetch_period_account_id_account")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fetch_period")),
    )
    op.create_index(
        op.f("ix_fetch_period_account_id"), "fetch_period", ["account_id"], unique=False
    )
    _fetch_periods_from_coverage()


def _fetch_periods_from_coverage() -> None:
    """Until now only fetches covered days: everything from the oldest fetched day to the end of
    the coverage, except the gaps, was delivered by the bank."""
    connection = op.get_bind()
    accounts = connection.execute(
        sa.text(
            "SELECT a.id, a.covered_from, a.covered_to,"
            " (SELECT min(booking_date) FROM transaction t WHERE t.account_id = a.id)"
            " FROM account a WHERE a.covered_from IS NOT NULL AND a.covered_to IS NOT NULL"
        )
    ).all()
    for account_id, covered_from, covered_to, oldest_booking in accounts:
        start: date = min(covered_from, oldest_booking or covered_from)
        gaps = connection.execute(
            sa.text(
                "SELECT gap_from, gap_to FROM coverage_gap WHERE account_id = :id ORDER BY gap_from"
            ),
            {"id": account_id},
        ).all()
        for gap_from, gap_to in [*gaps, (covered_to + timedelta(days=1), None)]:
            if start < gap_from:
                connection.execute(
                    sa.text(
                        "INSERT INTO fetch_period (id, account_id, period_start, period_end)"
                        " VALUES (:id, :account_id, :start, :end)"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "account_id": account_id,
                        "start": start,
                        "end": gap_from - timedelta(days=1),
                    },
                )
            if gap_to is not None:
                start = max(start, gap_to + timedelta(days=1))
        connection.execute(
            sa.text("UPDATE account SET covered_from = :start WHERE id = :id"),
            {"start": min(covered_from, oldest_booking or covered_from), "id": account_id},
        )


def downgrade() -> None:
    op.drop_index(op.f("ix_fetch_period_account_id"), table_name="fetch_period")
    op.drop_table("fetch_period")
    op.drop_constraint(
        op.f("fk_transaction_statement_id_statement"), "transaction", type_="foreignkey"
    )
    op.drop_index(op.f("ix_transaction_statement_id"), table_name="transaction")
    op.drop_column("transaction", "statement_id")
    op.drop_index(op.f("ix_statement_account_id"), table_name="statement")
    op.drop_table("statement")
