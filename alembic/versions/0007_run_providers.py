"""Pin each investigation's provider and reserve external turns before dispatch."""
import sqlalchemy as sa
from alembic import op

from ops_agent.migration_errors import MigrationBlocked

revision = "0007_run_providers"
down_revision = "0006_run_integrity"
branch_labels = depends_on = None

STATE = """
    (state IN ('queued','running') AND finished_at IS NULL OR
     state IN ('completed','failed','timed_out','cancelled') AND finished_at IS NOT NULL)
    AND (lease_token IS NOT NULL) = (state = 'running')
    AND (lease_until IS NOT NULL) = (state = 'running')
    AND (issuer IS NULL) = (subject IS NULL) AND attempt > 0
"""


def upgrade():
    op.add_column("runs", sa.Column("requested_revision", sa.String(128)))
    op.drop_constraint("ck_run_state", "runs", type_="check")
    op.create_check_constraint("ck_run_state", "runs", STATE + """
        AND provider IN ('mock', 'local', 'openai')
        AND (provider = 'local') = (requested_revision IS NOT NULL)
        AND requested_model <> '' AND (requested_revision IS NULL OR requested_revision <> '')
    """)
    op.execute("""
        CREATE FUNCTION protect_run_provider() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF (NEW.provider, NEW.requested_model, NEW.requested_revision, NEW.prompt_version)
               IS DISTINCT FROM (OLD.provider, OLD.requested_model, OLD.requested_revision, OLD.prompt_version)
            THEN RAISE EXCEPTION 'Run provider and prompt are immutable'; END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""CREATE TRIGGER run_provider_guard BEFORE UPDATE ON runs
                  FOR EACH ROW EXECUTE FUNCTION protect_run_provider()""")
    op.create_table(
        "provider_calls",
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("runs.id"), primary_key=True),
        sa.Column("step", sa.Integer(), primary_key=True),
        sa.Column("reserved_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("clock_timestamp()")),
        sa.Column("finish_reason", sa.String(40)),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.CheckConstraint("step IN (1, 2) AND duration_ms >= 0 AND input_tokens >= 0 AND output_tokens >= 0",
                           name="ck_provider_call_bounds"),
        sa.CheckConstraint("""(finish_reason IS NULL AND duration_ms IS NULL AND input_tokens IS NULL
                            AND output_tokens IS NULL) OR (finish_reason IS NOT NULL AND duration_ms IS NOT NULL)""",
                           name="ck_provider_call_summary"),
    )
    op.create_index("ix_provider_calls_reserved_at", "provider_calls", ["reserved_at"])
    op.execute("""
        CREATE FUNCTION protect_provider_call() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Provider reservations cannot be deleted';
            ELSIF TG_OP = 'INSERT' THEN
                IF NEW.finish_reason IS NOT NULL THEN
                    RAISE EXCEPTION 'Reserve provider call before recording an outcome';
                END IF;
                NEW.reserved_at := clock_timestamp();
            ELSIF OLD.finish_reason IS NOT NULL OR NEW.finish_reason IS NULL
                  OR (NEW.run_id, NEW.step, NEW.reserved_at)
                     IS DISTINCT FROM (OLD.run_id, OLD.step, OLD.reserved_at) THEN
                RAISE EXCEPTION 'Provider call history is immutable';
            END IF;
            PERFORM 1 FROM runs WHERE id = NEW.run_id AND state = 'running'
                AND provider IN ('local', 'openai') FOR SHARE;
            IF NOT FOUND THEN RAISE EXCEPTION 'Provider call requires a running external investigation'; END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""CREATE TRIGGER provider_call_guard BEFORE INSERT OR UPDATE OR DELETE ON provider_calls
                  FOR EACH ROW EXECUTE FUNCTION protect_provider_call()""")


def downgrade():
    if op.get_bind().scalar(sa.text(
            "SELECT EXISTS (SELECT FROM runs WHERE provider <> 'mock') OR EXISTS (SELECT FROM provider_calls)")):
        raise MigrationBlocked("Downgrade would lose provider history. Restore a pre-upgrade backup.")
    op.drop_table("provider_calls")
    op.execute("DROP FUNCTION protect_provider_call()")
    op.execute("DROP TRIGGER run_provider_guard ON runs")
    op.execute("DROP FUNCTION protect_run_provider()")
    op.drop_constraint("ck_run_state", "runs", type_="check")
    op.create_check_constraint("ck_run_state", "runs", STATE + " AND provider = 'mock'")
    op.drop_column("runs", "requested_revision")
