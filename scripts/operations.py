"""Read-only operator metrics. Pass --events for a stream of application JSON lines instead of SQL."""
import argparse
import json
import math
import sys
import time

from sqlalchemy import text

from ops_agent import worker_health
from ops_agent.database import create_database_engine
from ops_agent.review import APPROVE_OPERATION
from ops_agent.settings import load_settings
from ops_agent.telemetry import PROVIDERS


def snapshot(connection):
    """Use one statement for a consistent view. No workspace or customer labels."""
    row = connection.execute(text("""
        WITH latest AS (
            -- Use the same proposal link as investigations.queue for stale evidence.
            SELECT DISTINCT ON (case_id) case_id, state, finished_at, decision,
                   COALESCE(proposal_id, blocking_proposal_id) AS proposal_id
            FROM runs ORDER BY case_id, attempt DESC
        ), resolved AS (
            SELECT EXTRACT(epoch FROM
                (CASE WHEN r.decision = 'no_refund' THEN r.finished_at ELSE p.decided_at END - c.created_at)
            ) * 1000 AS ms
            FROM cases c JOIN latest r ON r.case_id = c.id
            LEFT JOIN refund_proposals p ON p.id = r.proposal_id
            WHERE r.state NOT IN ('queued', 'running')
              AND (r.decision = 'no_refund' OR p.status IN ('approved','rejected'))
        ), receipts AS (
            SELECT DISTINCT ON (response_body->>'proposal_id') response_body AS body, actor_id, response_status,
                   count(*) OVER (PARTITION BY response_body->>'proposal_id') AS copies
            FROM idempotency_keys WHERE operation = :operation
        ), inconsistent AS (
            SELECT 1 FROM refund_proposals p FULL JOIN refunds f ON f.proposal_id = p.id
            FULL JOIN receipts k ON k.body->>'proposal_id' = CAST(p.id AS text)
            WHERE (p.status = 'approved') IS DISTINCT FROM (f.id IS NOT NULL)
               OR (f.id IS NOT NULL AND p.payment_id IS DISTINCT FROM f.payment_id)
               -- Approvals predating migration 0003 have no decision or replay record.
               OR (p.status = 'approved' AND p.version > 1 AND k.copies IS NULL)
               OR (k.copies IS NOT NULL AND (
                   f.id IS NULL OR k.copies <> 1 OR k.actor_id IS DISTINCT FROM p.decided_by
                   OR k.response_status <> 200 OR k.body IS DISTINCT FROM jsonb_build_object(
                       'id', f.id, 'proposal_id', f.proposal_id, 'payment_id', f.payment_id,
                       'amount_cents', f.amount_cents, 'currency', f.currency)))
        )
        SELECT
            count(*) FILTER (WHERE state = 'queued') AS queued,
            count(*) FILTER (WHERE state = 'running') AS running,
            count(*) FILTER (WHERE state = 'running' AND lease_until < now()) AS expired_leases,
            EXTRACT(epoch FROM now() - min(created_at) FILTER (WHERE state = 'queued'))::float AS oldest_queued_s,
            count(*) FILTER (WHERE error_code = 'provider_timeout') AS model_timeouts,
            count(*) FILTER (WHERE state = 'timed_out') AS timed_out_runs,
            (SELECT count(*) FROM tool_events WHERE outcome = 'failed') AS tool_failures,
            (SELECT count(*) FROM tool_events WHERE outcome = 'blocked') AS policy_blocks,
            (SELECT count(*) FROM inconsistent) AS ledger_inconsistencies,
            (SELECT count(*) FROM resolved WHERE ms >= 0) AS resolved_cases,
            (SELECT percentile_cont(ARRAY[0.5,0.95]) WITHIN GROUP (ORDER BY ms)
                FROM resolved WHERE ms >= 0) AS case_ms,
            (SELECT count(*) FROM resolved WHERE ms < 0) AS invalid_case_times
        FROM runs
    """), {"operation": APPROVE_OPERATION}).mappings().one()
    data = dict(row)
    p50, p95 = data.pop("case_ms") or (None, None)
    data["case_latency_ms"] = dict(samples=data.pop("resolved_cases"), p50=p50, p95=p95)
    return data


def distribution(values):
    values.sort()

    def percentile(q):
        if not values:
            return None
        index = q * (len(values) - 1)
        low, high = math.floor(index), math.ceil(index)
        return round(values[low] + (values[high] - values[low]) * (index - low), 3)

    return dict(samples=len(values), p50=percentile(.5), p95=percentile(.95))


def summarize(lines):
    buckets = {p: {"cold": [], "warm": []} for p in PROVIDERS}
    conflicts = retries = ignored = 0
    for line in lines:
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            entry = None
        if not isinstance(entry, dict):
            ignored += 1
            continue
        kind = entry.get("event")
        if kind == "http" and entry.get("operation") == "approve_proposal" and entry.get("status") == 409:
            conflicts += 1
        elif kind == "worker" and entry.get("result") == "retry":
            retries += 1
        elif kind == "model":
            p, ms, cold = entry.get("provider"), entry.get("duration_ms"), entry.get("cold")
            if (p not in PROVIDERS or not isinstance(ms, (int, float)) or isinstance(ms, bool)
                    or not 0 <= ms < 2**31 or type(cold) is not bool):
                ignored += 1
                continue
            buckets[p]["cold" if cold else "warm"].append(ms)
    return {"approval_conflicts": conflicts, "worker_retries": retries, "ignored_lines": ignored,
            "model_latency_ms": {p: {k: distribution(v) for k, v in group.items()}
                                 for p, group in buckets.items()}}


def worker_status(engine, settings):
    try:
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout = 2000"))
            return worker_health.check(conn, settings)
    except Exception:
        return "database_unavailable"


def monitor(engine, settings, watch):
    """One line per change, including initial state and recovery. No delivery credentials."""
    previous = ""
    while True:
        reason = worker_status(engine, settings)
        if reason != previous:
            print(json.dumps({"event": "worker_health", "result": "alert" if reason else "ok",
                              "reason": reason}), flush=True)
            previous = reason
        if not watch:
            return int(bool(reason))
        time.sleep(worker_health.POLL_SECONDS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--events", action="store_true", help="Read JSON event lines on stdin without a database")
    mode.add_argument("--check-worker", action="store_true", help="Exit nonzero on missing progress or backlog")
    mode.add_argument("--watch-worker", action="store_true", help="Emit alert and recovery transitions until stopped")
    args = parser.parse_args()
    if args.events:
        report = summarize(sys.stdin)
    else:
        try:
            engine = create_database_engine()
            try:
                if args.check_worker or args.watch_worker:
                    raise SystemExit(monitor(engine, load_settings(), args.watch_worker))
                with engine.begin() as conn:
                    conn.execute(text("SET TRANSACTION READ ONLY"))
                    conn.execute(text("SET LOCAL statement_timeout = 5000"))
                    report = snapshot(conn)
            finally:
                engine.dispose()
        except Exception:
            raise SystemExit("Metrics unavailable. Check database readiness and access.") from None
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
