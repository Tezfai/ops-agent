"""Progress of the worker pool serving this installation, measured by PostgreSQL."""
import hashlib
import json

from sqlalchemy import text

from ops_agent.settings import Settings

POLL_SECONDS = 5
# Each external provider turn has a 60 s ceiling. Refresh before sending.
MAX_SILENCE_SECONDS = 90
MAX_QUEUE_SECONDS = 30
LEASE_GRACE_SECONDS = 10


def pool(settings: Settings) -> str:
    identity = [settings.app_env, settings.auth_mode, settings.oidc_issuer, settings.oidc_client_id,
                settings.model_provider]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def heartbeat(session, settings: Settings) -> None:
    # Called in a worker transaction, never from a timer thread that could
    # keep reporting a stalled worker as healthy.
    session.execute(text("""
        INSERT INTO worker_heartbeats (pool, seen_at) VALUES (:pool, clock_timestamp())
        ON CONFLICT (pool) DO UPDATE SET seen_at = clock_timestamp()
    """), {"pool": pool(settings)})


def check(session, settings: Settings) -> str | None:
    row = session.execute(text("""
        SELECT
          (SELECT CASE WHEN seen_at < pg_postmaster_start_time() THEN -1
                       ELSE EXTRACT(epoch FROM statement_timestamp() - seen_at) END
           FROM worker_heartbeats WHERE pool = :pool) AS age,
          EXISTS (SELECT FROM runs WHERE state = 'queued'
                  AND created_at <= statement_timestamp() - :queue * interval '1 second') AS backlog,
          EXISTS (SELECT FROM runs WHERE state = 'running'
                  AND lease_until <= statement_timestamp() - :grace * interval '1 second') AS expired
    """), {"pool": pool(settings), "queue": MAX_QUEUE_SECONDS, "grace": LEASE_GRACE_SECONDS}).mappings().one()
    if row.age is None:
        return "worker_missing"
    if not 0 <= row.age < MAX_SILENCE_SECONDS:
        return "worker_stale"
    if row.expired:
        return "worker_lease_expired"
    if row.backlog:
        return "worker_backlog"
    return None
