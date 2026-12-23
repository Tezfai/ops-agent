"""Permit row locks without granting application data edits. Record worker progress."""
import sqlalchemy as sa
from alembic import op

revision = "0008_runtime_health"
down_revision = "0007_run_providers"
branch_labels = depends_on = None

LOCKED = ("memberships", "login_sessions", "customers", "invoices", "payments", "refund_proposals")


def upgrade():
    # PostgreSQL requires UPDATE on at least one column for SELECT ... FOR
    # SHARE / UPDATE. Give the service a column with no writable state. No
    # roles or grants are created by migrations. Existing inserts omit it.
    op.execute("""
        CREATE FUNCTION reject_lock_write() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Lock privilege only' USING ERRCODE = '42501';
        END $$
    """)
    for table in LOCKED:
        op.add_column(table, sa.Column("lock_guard", sa.Boolean(), nullable=True))
        op.create_check_constraint("ck_" + table + "_lock_guard", table, "lock_guard IS NULL")
        op.execute(f"""CREATE TRIGGER lock_guard_write BEFORE UPDATE OF lock_guard ON {table}
                       FOR EACH STATEMENT EXECUTE FUNCTION reject_lock_write()""")

    # The ORM includes status and nullable decision columns on INSERT.
    # A proposal writer with no decision grant may only insert pending work.
    op.execute("""
        CREATE FUNCTION require_pending_insert() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT has_column_privilege(TG_RELID, 'status', 'UPDATE') THEN
                RAISE EXCEPTION 'Expected an undecided proposal' USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""CREATE TRIGGER pending_insert BEFORE INSERT ON refund_proposals
                  FOR EACH ROW WHEN (NEW.status <> 'pending' OR NEW.version <> 1 OR
                      NEW.decision_reason IS NOT NULL OR NEW.decided_by IS NOT NULL OR NEW.decided_at IS NOT NULL)
                  EXECUTE FUNCTION require_pending_insert()""")
    op.create_table(
        "worker_heartbeats",
        sa.Column("pool", sa.String(64), primary_key=True),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    # Transient observations only. Business records and receipts are untouched.
    op.drop_table("worker_heartbeats")
    op.execute("DROP TRIGGER pending_insert ON refund_proposals")
    op.execute("DROP FUNCTION require_pending_insert()")
    for table in reversed(LOCKED):
        op.execute(f"DROP TRIGGER lock_guard_write ON {table}")
        op.drop_column(table, "lock_guard")
    op.execute("DROP FUNCTION reject_lock_write()")
