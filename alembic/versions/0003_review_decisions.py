"""Review decisions: reject/invalidate states, proposal version, audit events, idempotency keys.

- refund_proposals: status adds 'rejected' and 'invalidated'; new `version`
  (starts at 1, +1 per decision), `decision_reason`, `decided_by`, `decided_at`.
  Existing rows keep their status; approved rows keep version 1 and NULL
  decision fields (decided before review records existed).
- audit_events: append-only (UPDATE/DELETE blocked by trigger).
- idempotency_keys: persisted approval receipts per (workspace, actor, operation, key).

The new tables have no foreign keys into existing tables, so existing resets
that TRUNCATE refunds/proposals keep working.

Downgrade is refused, changing nothing, if any proposal is rejected or
invalidated (the old status constraint cannot represent them). Otherwise it
drops the new tables and columns; audit history and idempotency receipts are lost.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from ops_agent.migration_errors import MigrationBlocked

revision = "0003_review_decisions"
down_revision = "0002_one_pending_proposal"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_proposals_status", "refund_proposals", type_="check")
    op.create_check_constraint(
        "ck_proposals_status", "refund_proposals",
        "status IN ('pending', 'approved', 'rejected', 'invalidated')",
    )
    op.add_column("refund_proposals", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("refund_proposals", sa.Column("decision_reason", sa.String(64), nullable=True))
    op.add_column("refund_proposals", sa.Column("decided_by", sa.String(200), nullable=True))
    op.add_column("refund_proposals", sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("ck_proposals_version_positive", "refund_proposals", "version >= 1")

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("workspace", sa.String(100), nullable=False),
        sa.Column("actor_type", sa.String(20), nullable=False),
        sa.Column("actor_id", sa.String(200), nullable=False),
        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("target_type", sa.String(50), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("correlation_id", sa.String(64), nullable=True),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_audit_events_target", "audit_events", ["target_type", "target_id", "occurred_at"])
    op.create_index("ix_audit_events_workspace_time", "audit_events", ["workspace", "occurred_at", "id"])
    op.execute("""
        CREATE FUNCTION audit_events_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER audit_events_append_only
        BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION audit_events_append_only()
    """)

    op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace", sa.String(100), nullable=False),
        sa.Column("actor_id", sa.String(200), nullable=False),
        sa.Column("operation", sa.String(50), nullable=False),
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=False),
        sa.Column("response_body", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("workspace", "actor_id", "operation", "key", name="uq_idempotency_scope_key"),
    )


def downgrade():
    blocked = op.get_bind().execute(sa.text(
        "SELECT count(*) FROM refund_proposals WHERE status IN ('rejected', 'invalidated')"
    )).scalar_one()
    if blocked:
        raise MigrationBlocked(
            f"Downgrade of {revision} stopped: {blocked} proposal(s) are rejected or invalidated, which the "
            "previous schema cannot represent. No records were changed."
        )
    op.drop_table("idempotency_keys")
    op.execute("DROP TRIGGER audit_events_append_only ON audit_events")
    op.execute("DROP FUNCTION audit_events_append_only()")
    op.drop_table("audit_events")
    op.drop_constraint("ck_proposals_version_positive", "refund_proposals", type_="check")
    op.drop_column("refund_proposals", "decided_at")
    op.drop_column("refund_proposals", "decided_by")
    op.drop_column("refund_proposals", "decision_reason")
    op.drop_column("refund_proposals", "version")
    op.drop_constraint("ck_proposals_status", "refund_proposals", type_="check")
    op.create_check_constraint("ck_proposals_status", "refund_proposals", "status IN ('pending', 'approved')")
