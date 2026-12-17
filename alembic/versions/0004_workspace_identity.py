"""Scope customers and bind server-side identities without inventing historical actors."""

import sqlalchemy as sa
from alembic import op

from ops_agent.migration_errors import MigrationBlocked

revision = "0004_workspace_identity"
down_revision = "0003_review_decisions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("workspaces", sa.Column("id", sa.String(100), primary_key=True))
    op.execute("INSERT INTO workspaces (id) VALUES ('local-demo')")
    op.add_column("customers", sa.Column("workspace_id", sa.String(100), nullable=True))
    op.execute("""
        UPDATE customers SET workspace_id = 'local-demo'
        WHERE id = '11111111-1111-4111-8111-111111111111'
    """)
    unknown = op.get_bind().scalar(sa.text("SELECT count(*) FROM customers WHERE workspace_id IS NULL"))
    if unknown:
        raise MigrationBlocked(
            f"Upgrade of {revision} stopped: {unknown} non-demo customer(s) need an explicit workspace "
            "assignment from the owner. No records were changed."
        )
    op.alter_column("customers", "workspace_id", nullable=False)
    op.create_foreign_key("fk_customers_workspace", "customers", "workspaces", ["workspace_id"], ["id"])
    op.create_index("ix_customers_workspace_id", "customers", ["workspace_id"])
    op.add_column("refund_proposals", sa.Column("created_by", sa.String(200), nullable=True))
    op.create_table(
        "memberships",
        sa.Column("issuer", sa.String(512), primary_key=True),
        sa.Column("subject", sa.String(255), primary_key=True),
        sa.Column("workspace_id", sa.String(100), sa.ForeignKey("workspaces.id"), primary_key=True),
        sa.Column("role", sa.String(20), nullable=False),
        sa.CheckConstraint("role IN ('analyst', 'reviewer', 'auditor')", name="ck_memberships_role"),
    )
    op.create_table(
        "login_sessions",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("issuer", sa.String(512), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("workspace_id", sa.String(100), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_login_sessions_expires_at", "login_sessions", ["expires_at"])


def downgrade():
    if op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT FROM memberships)
            OR EXISTS (SELECT FROM login_sessions)
            OR EXISTS (SELECT FROM workspaces WHERE id <> 'local-demo')
            OR EXISTS (SELECT FROM customers WHERE id <> '11111111-1111-4111-8111-111111111111')
            OR EXISTS (SELECT FROM refund_proposals WHERE created_by IS NOT NULL)
    """)):
        raise MigrationBlocked(
            f"Downgrade of {revision} would discard workspace or initiator data. "
            "Restore a pre-upgrade backup instead. No records were changed."
        )
    op.drop_table("login_sessions")
    op.drop_table("memberships")
    op.drop_column("refund_proposals", "created_by")
    op.drop_column("customers", "workspace_id")
    op.drop_table("workspaces")
