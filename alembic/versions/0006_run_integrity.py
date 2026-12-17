"""Preserve investigation provenance, refusal links and historical evidence."""
import sqlalchemy as sa
from alembic import op

from ops_agent.migration_errors import MigrationBlocked

revision = "0006_run_integrity"
down_revision = "0005_investigations"
branch_labels = depends_on = None


def upgrade():
    op.add_column("runs", sa.Column("blocking_proposal_id", sa.Uuid()))
    op.add_column("runs", sa.Column("stale_reason", sa.String(64)))
    op.add_column("runs", sa.Column("decision_reason", sa.String(64)))
    op.create_foreign_key("fk_run_blocker", "runs", "refund_proposals", ["blocking_proposal_id"], ["id"])
    op.create_check_constraint("ck_run_blocker", "runs", """
        (blocking_proposal_id IS NULL) = (stale_reason IS NULL)
        AND (blocking_proposal_id IS NULL OR proposal_id IS NULL)
    """)

    # Pin each ownership edge with a composite FK. A trigger alone on runs
    # would miss a concurrent or later reassignment of a parent record.
    op.create_unique_constraint("uq_case_customer", "cases", ["id", "customer_id"])
    op.create_unique_constraint("uq_invoice_customer", "invoices", ["id", "customer_id"])
    op.create_unique_constraint("uq_payment_invoice", "payments", ["id", "invoice_id"])
    for name in ("linked_payment", "linked_invoice", "linked_customer"):
        op.add_column("runs", sa.Column(name, sa.Uuid()))
    op.execute("""
        CREATE FUNCTION set_run_provenance() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            SELECT p.id, i.id, i.customer_id
            INTO NEW.linked_payment, NEW.linked_invoice, NEW.linked_customer
            FROM refund_proposals rp JOIN payments p ON p.id = rp.payment_id
            JOIN invoices i ON i.id = p.invoice_id
            WHERE rp.id = coalesce(NEW.proposal_id, NEW.blocking_proposal_id);
            RETURN NEW;
        END $$
    """)
    op.execute("""CREATE TRIGGER run_provenance BEFORE INSERT OR UPDATE OF proposal_id, blocking_proposal_id
                  ON runs FOR EACH ROW EXECUTE FUNCTION set_run_provenance()""")
    # ALTER TABLE holds an exclusive lock until the migration commits. Only
    # populate derived keys here, retaining the original attempt and evidence.
    op.execute("ALTER TABLE runs DISABLE TRIGGER terminal_run_guard")
    op.execute("UPDATE runs SET proposal_id = proposal_id WHERE proposal_id IS NOT NULL")
    op.execute("ALTER TABLE runs ENABLE TRIGGER terminal_run_guard")
    if op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT FROM runs r JOIN cases c ON c.id=r.case_id
                       WHERE r.proposal_id IS NOT NULL AND r.linked_customer IS DISTINCT FROM c.customer_id)
    """)):
        raise MigrationBlocked("Proposal customer mismatch in investigation history. Check ownership before retrying.")
    op.create_check_constraint("ck_run_links", "runs", """
        (coalesce(proposal_id, blocking_proposal_id) IS NULL AND
         linked_payment IS NULL AND linked_invoice IS NULL AND linked_customer IS NULL)
        OR (coalesce(proposal_id, blocking_proposal_id) IS NOT NULL AND
            linked_payment IS NOT NULL AND linked_invoice IS NOT NULL AND linked_customer IS NOT NULL)
    """)
    for name, table, local, remote in (
        ("case", "cases", ["case_id", "linked_customer"], ["id", "customer_id"]),
        ("invoice", "invoices", ["linked_invoice", "linked_customer"], ["id", "customer_id"]),
        ("payment", "payments", ["linked_payment", "linked_invoice"], ["id", "invoice_id"]),
        ("proposal", "refund_proposals", ["proposal_id", "linked_payment"], ["id", "payment_id"]),
        ("blocked", "refund_proposals", ["blocking_proposal_id", "linked_payment"], ["id", "payment_id"]),
    ):
        op.create_foreign_key("fk_run_" + name, "runs", table, local, remote)

    op.execute("""
        CREATE FUNCTION protect_tool_history() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                RAISE EXCEPTION 'Tool history is immutable';
            END IF;
            PERFORM 1 FROM runs WHERE id = NEW.run_id AND state = 'running' FOR SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Tool history requires a running investigation';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""CREATE TRIGGER tool_history_guard BEFORE INSERT OR UPDATE OR DELETE ON tool_events
                  FOR EACH ROW EXECUTE FUNCTION protect_tool_history()""")


def downgrade():
    if op.get_bind().scalar(sa.text(
            "SELECT EXISTS (SELECT FROM runs WHERE blocking_proposal_id IS NOT NULL OR decision_reason IS NOT NULL)")):
        raise MigrationBlocked("Downgrade would discard investigation history. Restore a pre-upgrade backup.")
    op.execute("DROP TRIGGER tool_history_guard ON tool_events")
    op.execute("DROP FUNCTION protect_tool_history()")
    op.execute("DROP TRIGGER run_provenance ON runs")
    op.execute("DROP FUNCTION set_run_provenance()")
    for name in ("case", "invoice", "payment", "proposal", "blocked", "blocker"):
        op.drop_constraint("fk_run_" + name, "runs", type_="foreignkey")
    for name in ("ck_run_links", "ck_run_blocker"):
        op.drop_constraint(name, "runs", type_="check")
    for name in ("linked_payment", "linked_invoice", "linked_customer", "blocking_proposal_id",
                 "stale_reason", "decision_reason"):
        op.drop_column("runs", name)
    op.drop_constraint("uq_payment_invoice", "payments", type_="unique")
    op.drop_constraint("uq_invoice_customer", "invoices", type_="unique")
    op.drop_constraint("uq_case_customer", "cases", type_="unique")
