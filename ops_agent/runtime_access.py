"""Shared PostgreSQL privilege contract for the API and investigation worker."""
import re
from typing import Literal

from sqlalchemy import text

Service = Literal["api", "worker"]

COMMON_READ = (
    "alembic_version", "memberships", "customers", "invoices", "payments", "refund_proposals",
    "refunds", "cases", "runs", "audit_events", "tool_events", "provider_calls", "worker_heartbeats",
)
READ = {"api": (*COMMON_READ, "login_sessions", "idempotency_keys"), "worker": COMMON_READ}
INSERT = {
    "api": ("login_sessions", "cases", "runs", "refund_proposals", "audit_events", "refunds", "idempotency_keys"),
    "worker": ("refund_proposals", "audit_events", "tool_events", "provider_calls", "worker_heartbeats"),
}
COMMON_UPDATE = {
    "memberships": ("lock_guard",), "customers": ("lock_guard",),
    "invoices": ("lock_guard",), "payments": ("lock_guard",),
    "cases": ("updated_at", "version"),
}
UPDATE = {
    "api": {
        **COMMON_UPDATE, "login_sessions": ("lock_guard",),
        "refund_proposals": ("status", "version", "decision_reason", "decided_by", "decided_at"),
    },
    "worker": {
        **COMMON_UPDATE, "refund_proposals": ("lock_guard",),
        "worker_heartbeats": ("seen_at",),
        "provider_calls": ("duration_ms", "finish_reason", "input_tokens", "output_tokens"),
        "runs": ("state", "started_at", "lease_token", "lease_until", "finished_at", "decision", "error_code",
                 "proposal_id", "blocking_proposal_id", "decision_reason", "stale_reason", "observed_model"),
    },
}


def grants(api: str, worker: str) -> str:
    """Render SQL for two existing, dedicated roles. Never connect or provision."""
    if api == worker or not all(re.fullmatch("[a-z_][a-z0-9_]{0,62}", n) and n != "public" for n in (api, worker)):
        raise ValueError("Use distinct lowercase PostgreSQL role names.")
    lines = ["BEGIN;"]
    for service, name in (("api", api), ("worker", worker)):
        role = f'"{name}"'
        lines.append(f"GRANT USAGE ON SCHEMA public TO {role};")
        for operation, tables in (("SELECT", READ[service]), ("INSERT", INSERT[service])):
            targets = ", ".join("public." + table for table in tables)
            lines.append(f"GRANT {operation} ON {targets} TO {role};")
        for table, columns in UPDATE[service].items():
            lines.append(f"GRANT UPDATE ({', '.join(columns)}) ON public.{table} TO {role};")
    lines.append(f'GRANT DELETE ON public.login_sessions TO "{api}";')
    return "\n".join([*lines, "COMMIT;"])


# Check effective privileges, including inherited and column grants. Never
# expose role names, database details or credentials in an HTTP response.
_PRIVILEGES = text("""
    SELECT c.relname,
           has_table_privilege(c.oid, 'SELECT') AS readable,
           has_any_column_privilege(c.oid, 'SELECT') AS reads_any,
           has_table_privilege(c.oid, 'INSERT') AS appendable,
           has_any_column_privilege(c.oid, 'INSERT') AS inserts_any,
           has_table_privilege(c.oid, 'DELETE') AS removable,
           has_table_privilege(c.oid, 'TRIGGER,TRUNCATE') AS destructive,
           ARRAY(SELECT a.attname FROM pg_attribute a WHERE a.attrelid = c.oid
                 AND a.attnum > 0 AND NOT a.attisdropped
                 AND has_column_privilege(c.oid, a.attnum, 'UPDATE')) AS updates
    FROM pg_class c JOIN pg_roles r ON r.rolname = current_user
    WHERE current_schema() = 'public' AND c.relnamespace = 'public'::regnamespace
          AND NOT has_schema_privilege(c.relnamespace, 'CREATE')
          AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
          AND c.relname = ANY(:tables)
""")


def permissions_ok(session, service: Service) -> bool:
    tables = (*READ["api"], "workspaces")
    rows = session.execute(_PRIVILEGES, {"tables": list(tables)}).mappings().all()
    if len(rows) != len(tables):
        return False
    for row in rows:
        table = row["relname"]
        read = table in READ[service]
        insert = table in INSERT[service]
        delete = service == "api" and table == "login_sessions"
        if (row["destructive"] or row["removable"] != delete
                or row["readable"] != read or row["reads_any"] != read
                or row["appendable"] != insert or row["inserts_any"] != insert
                or set(row["updates"]) != set(UPDATE[service].get(table, ()))):
            return False
    return True
