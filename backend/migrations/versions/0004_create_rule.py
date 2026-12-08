"""create rule, fixed/variable of transactions and budget anchor of accounts

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rule",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("value", sa.String(), nullable=False),
        sa.Column("match_creditor_id", sa.String(), nullable=True),
        sa.Column("match_iban", sa.String(length=34), nullable=True),
        sa.Column("match_name", sa.String(), nullable=False),
        sa.Column("match_purpose_keyword", sa.String(), nullable=True),
        sa.Column("created_from_transaction_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("type IN ('fixvar', 'label')", name=op.f("ck_rule_type")),
        sa.ForeignKeyConstraint(
            ["account_id"], ["account.id"], name=op.f("fk_rule_account_id_account")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rule")),
    )
    op.create_index("ix_rule_account_id_type", "rule", ["account_id", "type"], unique=False)

    op.add_column("transaction", sa.Column("fixvar", sa.String(), nullable=True))
    op.add_column(
        "transaction",
        sa.Column("fixvar_status", sa.String(), server_default="uncategorized", nullable=False),
    )
    op.add_column("transaction", sa.Column("fixvar_confidence", sa.String(), nullable=True))
    op.add_column("transaction", sa.Column("rule_id", sa.Uuid(), nullable=True))
    op.add_column(
        "transaction",
        sa.Column("manual_override", sa.Boolean(), server_default="false", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_transaction_fixvar"), "transaction", "fixvar IN ('fixed', 'variable')"
    )
    op.create_check_constraint(
        op.f("ck_transaction_fixvar_status"),
        "transaction",
        "fixvar_status IN ('uncategorized', 'suggested', 'confirmed')",
    )
    op.create_check_constraint(
        op.f("ck_transaction_fixvar_confidence"),
        "transaction",
        "fixvar_confidence IN ('high', 'medium')",
    )
    op.create_index(op.f("ix_transaction_rule_id"), "transaction", ["rule_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_transaction_rule_id_rule"),
        "transaction",
        "rule",
        ["rule_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "account",
        sa.Column("budget_anchor", sa.String(), server_default="none", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_account_budget_anchor"),
        "account",
        "budget_anchor IN ('none', 'salary', 'deposit')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_account_budget_anchor"), "account", type_="check")
    op.drop_column("account", "budget_anchor")
    op.drop_constraint(op.f("fk_transaction_rule_id_rule"), "transaction", type_="foreignkey")
    op.drop_index(op.f("ix_transaction_rule_id"), table_name="transaction")
    for name in ("fixvar_confidence", "fixvar_status", "fixvar"):
        op.drop_constraint(op.f(f"ck_transaction_{name}"), "transaction", type_="check")
    for column in ("manual_override", "rule_id", "fixvar_confidence", "fixvar_status", "fixvar"):
        op.drop_column("transaction", column)
    op.drop_index("ix_rule_account_id_type", table_name="rule")
    op.drop_table("rule")
