"""direction of rules: a rule applies to incoming or outgoing transactions only

Existing rules take the direction of the transaction they were created from, or of most of
their transactions. A fixed rule applies to its direction only: transactions of the other
direction are released from it and classified again at the next start. A variable rule keeps
covering refunds.

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("rule", sa.Column("direction", sa.String(), nullable=True))
    op.execute(
        """
        UPDATE rule SET direction = CASE WHEN COALESCE(
            (SELECT t.amount FROM transaction t WHERE t.id = rule.created_from_transaction_id),
            (SELECT SUM(SIGN(t.amount)) FROM transaction t WHERE t.rule_id = rule.id),
            -1
        ) > 0 THEN 'in' ELSE 'out' END
        """
    )
    op.alter_column("rule", "direction", nullable=False)
    op.create_check_constraint(op.f("ck_rule_direction"), "rule", "direction IN ('in', 'out')")
    op.execute(
        """
        UPDATE transaction t
        SET rule_id = NULL, fixvar = NULL, fixvar_status = 'uncategorized',
            fixvar_confidence = NULL
        FROM rule r
        WHERE t.rule_id = r.id
          AND r.value = 'fixed'
          AND (CASE WHEN t.amount > 0 THEN 'in' ELSE 'out' END) <> r.direction
        """
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_rule_direction"), "rule", type_="check")
    op.drop_column("rule", "direction")
