"""Sent over stdin to an isolated drill container. Excluded from the runtime image."""
import http.client
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from ops_agent import telemetry, worker
from ops_agent.demo import DEMO_CUSTOMER_ID, demo_id
from ops_agent.models import AuditEvent, IdempotencyKey, RefundProposal

ANALYST = {"X-Demo-Persona": "analyst"}
REVIEWER = {"X-Demo-Persona": "reviewer"}
REPLAY = {**REVIEWER, "Idempotency-Key": "recovery-drill-approval"}
BODY = {"expected_version": 1}


def crash(run_id):
    """Only this child process has the failpoint. Never change a lease or patch app source."""
    @event.listens_for(RefundProposal, "after_insert")
    def mark(mapper, conn, proposal):
        session = Session.object_session(proposal)
        assert session is not None, "Crash drill requires a session-managed proposal"
        session.info["inserted"] = True

    @event.listens_for(Session, "after_commit")
    def terminate(session):
        if session.info.get("inserted") and not session.in_nested_transaction():
            os._exit(72)

    telemetry.configure()
    engine = worker.create_database_engine()
    job = worker.claim(engine)
    assert job and str(job.run_id) == run_id
    worker.execute(engine, job, None, worker.load_settings())
    raise RuntimeError("Expected a committed proposal")


def queue(client):
    assert os.getuid() == os.getgid() == 10001
    for name in (".env*", ".git", "training", "pilot-runs", "tests", "benchmarks", "web/node_modules",
                 "scripts/recovery*", "scripts/shared_*", "data/*-sft-*"):
        assert not list(Path("/app").glob(name))
    for package in ("pytest", "ruff", "transformers", "torch"):
        assert importlib.util.find_spec(package) is None
    assert client.get("/health/live").status_code == client.get("/health/ready").status_code == 200
    html = client.get("/console/").raise_for_status().text
    assets = set(re.findall(r'/console/assets/[\w.-]+\.(?:js|css)', html))
    assert {Path(path).suffix for path in assets} == {".js", ".css"}
    for path in assets:
        assert client.get(path).raise_for_status().content
    glass, = Path("web/dist/assets").glob("*.webp")
    assert client.get("/console/assets/" + glass.name).raise_for_status().content[:4] == b"RIFF"
    reports = client.get("/api/v1/evaluations").raise_for_status().json()["reports"]
    assert {r["id"]: r["status"] for r in reports} == {
        "matched": "verified", "schema": "verified", "prompt": "verified", "hosted": "unavailable"}
    body = {"customer_id": str(DEMO_CUSTOMER_ID), "request": "Check two CAD 29 captures."}
    case = client.post("/api/v1/cases", json=body, headers=ANALYST)
    assert case.status_code == 201
    queued = client.post(f"/api/v1/cases/{case.json()['id']}/runs", json={}, headers=ANALYST)
    assert queued.status_code == 202
    return queued.json()["id"]


def inspect_run(client, run_id, *, restart):
    deadline = time.monotonic() + 50
    while True:
        run = client.get("/api/v1/runs/" + run_id).raise_for_status().json()
        if not restart or run["state"] != "running":
            break
        assert time.monotonic() < deadline
        time.sleep(0.5)
    assert run["state"] == ("completed" if restart else "running")
    assert run["id"] == run_id and run["provider"] == "mock"
    assert [e["outcome"] for e in run["events"]] == ["ok", "created"]
    proposal, = client.get("/refund-proposals").raise_for_status().json()
    assert proposal["id"] == run["proposal_id"] and proposal["status"] == "pending"
    assert proposal["payment_id"] == str(demo_id("duplicate-payment")) and proposal["version"] == 1
    assert proposal["created_by"] == "local-demo:analyst"
    assert client.get("/api/v1/refunds").raise_for_status().json() == []
    return proposal["id"]


def approve_without_reading(client, path):
    pending = http.client.HTTPConnection("127.0.0.1", 8000, timeout=5)
    try:
        pending.request("POST", path, body=json.dumps(BODY), headers={**REPLAY, "Content-Type": "application/json"})
        deadline = time.monotonic() + 10
        while not client.get("/api/v1/refunds").raise_for_status().json():
            assert time.monotonic() < deadline
            time.sleep(0.1)
    finally:
        # Discard the response without ever calling getresponse().
        pending.close()


def verify_receipt(client, proposal_id, *, restored):
    assert client.get("/health/ready").status_code == 200
    if restored:
        progress = client.get("/health/worker")
        assert progress.status_code == 503 and progress.json()["reason"] == "worker_missing"
    path = f"/refund-proposals/{proposal_id}/approve"
    if not restored:
        approve_without_reading(client, path)
    replay = client.post(path, json=BODY, headers=REPLAY)
    assert replay.status_code == 200 and replay.headers["Idempotent-Replayed"] == "true"
    if not restored:
        assert client.post(path, json=BODY, headers={"Idempotency-Key": "different-attempt"}).status_code == 409
    proposal, = client.get("/refund-proposals").raise_for_status().json()
    receipt, = client.get("/api/v1/refunds").raise_for_status().json()
    assert proposal["status"] == "approved" and proposal["id"] == proposal_id
    assert receipt == proposal["refund"] == replay.json()
    assert receipt["proposal_id"] == proposal_id and receipt["payment_id"] == str(demo_id("duplicate-payment"))
    assert (receipt["amount_cents"], receipt["currency"]) == (2900, "CAD")
    with Session(worker.create_database_engine()) as session:
        decision = session.scalars(select(AuditEvent).where(AuditEvent.action == "proposal_approved")).one()
        assert decision.actor_id == "local-demo:reviewer" and decision.actor_type == "human"
        assert decision.target_type == "refund_proposal" and str(decision.target_id) == proposal_id
        assert decision.details["refund_id"] == receipt["id"] and decision.outcome == "committed"
        stored = session.scalars(select(IdempotencyKey)).one()
        assert stored.response_body == receipt and stored.actor_id == decision.actor_id
        return {"receipt": receipt, "proposal": proposal, "audit_id": str(decision.id)}


def probe(client, action, *args):
    if action == "queue":
        return queue(client)
    if action == "crash":
        crash(*args)
    if action in ("committed", "restart"):
        return inspect_run(client, *args, restart=action == "restart")
    if action in ("approve", "restore"):
        return verify_receipt(client, *args, restored=action == "restore")
    if action == "outage":
        for path in ("/health/ready", "/health/worker"):
            ready = client.get(path)
            assert ready.status_code == 503 and ready.json() == {"status": "not_ready", "reason": "database_unavailable"}
        assert client.get("/health/live").status_code == 200
        return True
    raise ValueError("Unknown recovery step")


if __name__ == "__main__":
    if not __debug__ or os.getenv("OPS_AGENT_ISOLATED_DRILL") != "1":
        raise SystemExit("Use scripts.recovery with local Docker.")
    assert os.getenv("APP_ENV") == "local" and os.getenv("AUTH_MODE") == "local_demo"
    assert os.getenv("MODEL_PROVIDER") == "mock" and os.getenv("ALLOW_HOSTED_CALLS") == "false"
    assert {p.name for p in Path("/sys/class/net").iterdir()} == {"lo"}
    assert re.fullmatch(r"postgresql://ops_agent:[0-9a-f]{64}@127\.0\.0\.1:5432/ops_agent_test",
                        os.environ["DATABASE_URL"])
    with httpx.Client(base_url="http://127.0.0.1:8000", headers=REVIEWER, trust_env=False, timeout=12) as client:
        print(json.dumps(probe(client, *sys.argv[1:])))
