"""Durable investigations. Existing customers and receipts are preserved."""
from alembic import op
import sqlalchemy as sa

from ops_agent.migration_errors import MigrationBlocked

revision = "0005_investigations"
down_revision = "0004_workspace_identity"
branch_labels = depends_on = None


def upgrade():
    op.create_unique_constraint("uq_customer_workspace", "customers", ["workspace_id", "id"])
    op.execute("""
        CREATE TABLE cases (
            id UUID NOT NULL,
            workspace_id VARCHAR(100) NOT NULL,
            customer_id UUID NOT NULL,
            request VARCHAR(500) NOT NULL,
            created_by VARCHAR(200) NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            version INTEGER NOT NULL,
            PRIMARY KEY (id),
            FOREIGN KEY(workspace_id, customer_id) REFERENCES customers (workspace_id, id)
        )
    """)
    op.execute("""
        CREATE INDEX ix_case_queue ON cases (workspace_id, updated_at, id)
    """)
    op.execute("""
        CREATE TABLE runs (
            id UUID NOT NULL,
            case_id UUID NOT NULL,
            actor_id VARCHAR(200) NOT NULL,
            issuer VARCHAR(512),
            subject VARCHAR(255),
            attempt INTEGER NOT NULL,
            provider VARCHAR(20) NOT NULL,
            requested_model VARCHAR(50) NOT NULL,
            observed_model VARCHAR(50),
            prompt_version VARCHAR(50) NOT NULL,
            state VARCHAR(20) NOT NULL,
            decision VARCHAR(30),
            error_code VARCHAR(64),
            proposal_id UUID,
            lease_token UUID,
            lease_until TIMESTAMP WITH TIME ZONE,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
            started_at TIMESTAMP WITH TIME ZONE,
            finished_at TIMESTAMP WITH TIME ZONE,
            deadline TIMESTAMP WITH TIME ZONE DEFAULT now() + interval '180 seconds' NOT NULL,
            PRIMARY KEY (id),
            CONSTRAINT uq_run_attempt UNIQUE (case_id, attempt),
            FOREIGN KEY(case_id) REFERENCES cases (id),
            FOREIGN KEY(proposal_id) REFERENCES refund_proposals (id)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_active_run ON runs (case_id) WHERE state IN ('queued','running')
    """)
    op.execute("""
        CREATE INDEX ix_run_queue ON runs (state, created_at)
    """)
    op.execute("""
        CREATE TABLE tool_events (
            run_id UUID NOT NULL,
            step INTEGER NOT NULL,
            call_id VARCHAR(80) NOT NULL,
            tool VARCHAR(32) NOT NULL,
            target UUID,
            outcome VARCHAR(20) NOT NULL,
            reason VARCHAR(64),
            duration_ms INTEGER NOT NULL,
            occurred_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
            evidence JSONB,
            PRIMARY KEY (run_id, step),
            CONSTRAINT uq_run_call UNIQUE (run_id, call_id),
            FOREIGN KEY(run_id) REFERENCES runs (id)
        )
    """)
    op.create_check_constraint("ck_run_state", "runs", """
        (state IN ('queued','running') AND finished_at IS NULL OR
         state IN ('completed','failed','timed_out','cancelled') AND finished_at IS NOT NULL)
        AND (lease_token IS NOT NULL) = (state = 'running')
        AND (lease_until IS NOT NULL) = (state = 'running')
        AND (issuer IS NULL) = (subject IS NULL)
        AND provider = 'mock' AND attempt > 0
    """)
    op.execute("""
        CREATE FUNCTION protect_terminal_run() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.state NOT IN ('queued','running') THEN
                RAISE EXCEPTION 'Terminal run is immutable';
            END IF;
            IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""CREATE TRIGGER terminal_run_guard BEFORE UPDATE OR DELETE ON runs
                  FOR EACH ROW EXECUTE FUNCTION protect_terminal_run()""")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT FROM cases)")):
        raise MigrationBlocked("Downgrade would discard investigation history. Restore a pre-upgrade backup.")
    op.drop_table("tool_events")
    op.drop_table("runs")
    op.execute("DROP FUNCTION protect_terminal_run()")
    op.drop_table("cases")
    op.drop_constraint("uq_customer_workspace", "customers", type_="unique")
