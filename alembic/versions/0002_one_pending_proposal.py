"""At most one pending proposal per payment; proposal evidence fingerprint.

Upgrade refuses to run, changing nothing, if any payment already has more than
one pending proposal. Those records need an owner decision; they are never
deleted or closed automatically.

Downgrade drops the index and the fingerprint column. Fingerprints are lost;
proposals without one fall back to the eligibility recheck at approval.
"""

import sqlalchemy as sa
from alembic import op

from ops_agent.migration_errors import MigrationBlocked

revision = "0002_one_pending_proposal"
down_revision = "0001_simulated_refunds"
branch_labels = None
depends_on = None

MAX_REPORTED = 10


def upgrade():
    conflicts = op.get_bind().execute(sa.text(
        "SELECT payment_id, count(*) FROM refund_proposals WHERE status = 'pending' "
        "GROUP BY payment_id HAVING count(*) > 1 ORDER BY payment_id"
    )).all()
    if conflicts:
        shown = ", ".join(f"{payment_id} ({count} pending)" for payment_id, count in conflicts[:MAX_REPORTED])
        more = f" and {len(conflicts) - MAX_REPORTED} more" if len(conflicts) > MAX_REPORTED else ""
        raise MigrationBlocked(
            f"Migration {revision} stopped: {len(conflicts)} payment(s) have more than one pending refund "
            f"proposal: {shown}{more}. No records were changed. Decide which proposal to keep for each "
            "payment, then rerun the migration."
        )
    op.add_column("refund_proposals", sa.Column("evidence_fingerprint", sa.String(64), nullable=True))
    op.create_index(
        "uq_refund_proposals_one_pending", "refund_proposals", ["payment_id"], unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade():
    op.drop_index("uq_refund_proposals_one_pending", table_name="refund_proposals")
    op.drop_column("refund_proposals", "evidence_fingerprint")
