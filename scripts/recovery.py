"""Exercise recovery and shared access in network-isolated containers with disposable databases."""
import argparse
import json
import secrets
from pathlib import Path

from scripts.local_checks import container, database_url, docker, local_context, postgres
from scripts.shared_checks import shared_drill

IMAGE = "ops-agent:verify-f9"
PROBE = Path(__file__).with_name("recovery_probe.py")
RUNTIME = ("--read-only", "--tmpfs", "/tmp", "-e", "APP_ENV=local", "-e", "AUTH_MODE=local_demo",
           "-e", "DATABASE_URL", "-e", "MODEL_PROVIDER=mock", "-e", "ALLOW_HOSTED_CALLS=false")


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def probe(api, action, *ids):
    print(f"Checking {action}...", flush=True)
    output = docker("exec", "-i", "-e", "OPS_AGENT_ISOLATED_DRILL=1", api, "python", "-", action, *ids,
                    data=PROBE.read_bytes(), expected=72 if action == "crash" else 0)
    return output if action == "crash" else json.loads(output)


def metrics(api, events):
    snapshot = json.loads(docker("exec", api, "python", "-m", "scripts.operations"))
    summary = json.loads(docker("exec", "-i", api, "python", "-m", "scripts.operations", "--events", data=events))
    latency = snapshot["case_latency_ms"]
    model = summary["model_latency_ms"]["mock"]
    check(latency["samples"] == 1 and snapshot["ledger_inconsistencies"] == 0, "Unexpected case or ledger count.")
    check(summary["approval_conflicts"] == 1, "Expected exactly one approval conflict.")
    check(summary["worker_retries"] == 1, "Expected one expired lease reclaim.")
    check(model["cold"]["samples"] == model["warm"]["samples"] == 1, "Missing model observations.")
    print(json.dumps({"case_latency_ms": latency, "mock_latency_ms": model,
                      "approval_conflicts": summary["approval_conflicts"], "worker_retries": summary["worker_retries"],
                      "ledger_inconsistencies": snapshot["ledger_inconsistencies"]}), flush=True)


def drill(api, image, env, password):
    with postgres(password, share_network=api) as db:
        for module in ("scripts.migrate", "scripts.seed", "scripts.seed"):
            docker("exec", api, "python", "-m", module)
        run = probe(api, "queue")
        events = probe(api, "crash", run)
        proposal = probe(api, "committed", run)
        with container("--network", "container:" + api, *RUNTIME, image, "python", "-m", "ops_agent.worker",
                       env=env) as worker:
            check(probe(api, "restart", run) == proposal, "The worker changed the pending proposal.")
            events += docker("logs", worker)
        print("PASS worker exited 72 after commit. Restart recovered one proposal and zero refunds.", flush=True)
        before = probe(api, "approve", proposal)
        print("PASS unread response, same-key replay and different-key conflict. One simulated refund.", flush=True)
        metrics(api, events + docker("logs", api))
        backup = docker("exec", db, "pg_dump", "-U", "postgres", "-d", "ops_agent_test", "-Fc",
                        "--no-owner", "--no-acl", "--exclude-table-data=public.worker_heartbeats")
        check(backup.startswith(b"PGDMP"), "Backup did not produce a custom PostgreSQL archive.")
    probe(api, "outage")
    print("PASS database stopped, readiness 503 and liveness 200.", flush=True)
    with postgres(password, share_network=api) as fresh:
        check(fresh != db, "Expected a new database container.")
        docker("exec", "-i", fresh, "pg_restore", "--exit-on-error", "--single-transaction", "--no-owner",
               "--no-acl", "-U", "ops_agent", "-d", "ops_agent_test", data=backup)
        after = probe(api, "restore", proposal)
        check(after == before, "Restore changed the proposal, receipt or approval audit identity.")
        print("PASS fresh restore, ready 200. One proposal, refund, approval and replay record survived.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="Build the local verification image first")
    args = parser.parse_args()
    context = local_context()
    if args.build:
        print("Building the API and worker image...", flush=True)
        docker("build", "--builder", context, "--tag", IMAGE, ".", timeout=600)
    image = docker("image", "inspect", "--format", "{{.Id}}", IMAGE).decode().strip()
    password = secrets.token_hex(32)
    env = {"DATABASE_URL": database_url(password)}
    with container("--network", "none", *RUNTIME, image, env=env) as api:
        drill(api, image, env, password)
    shared_drill(image)


if __name__ == "__main__":
    main()
