"""Injected through stdin for the disposable shared drill. Never packaged."""
import os
import re
import secrets
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from ops_agent.actors import SESSION_COOKIE, csrf_token, session_digest
from ops_agent.database import create_database_engine
from ops_agent.demo import DEMO_CUSTOMER_ID, demo_id
from ops_agent.models import LoginSession
from ops_agent.runtime_access import permissions_ok
from ops_agent.settings import load_settings
from ops_agent.worker import claim


def denied(engine, statement):
    try:
        with engine.connect() as conn:
            conn.execute(text(statement))
    except DBAPIError as exc:
        assert getattr(exc.orig, "sqlstate", None) == "42501"
    else:
        raise AssertionError("Unexpected write privilege")


def permissions(engine, worker):
    with Session(engine) as session:
        assert permissions_ok(session, "worker" if worker else "api")
        for table in ("memberships", "customers", "payments", "invoices"):
            session.execute(text(f"SELECT 1 FROM {table} LIMIT 1 FOR SHARE"))
    for statement in ("UPDATE memberships SET role='reviewer'", "DELETE FROM memberships",
                      "UPDATE memberships SET lock_guard=NULL", "UPDATE payments SET amount_cents=1",
                      "UPDATE invoices SET amount_cents=1", "UPDATE customers SET name='demo'"):
        denied(engine, statement)
    if worker:
        for statement in ("SELECT digest FROM login_sessions", "UPDATE refund_proposals SET status='approved'",
                          "INSERT INTO refunds DEFAULT VALUES", "INSERT INTO idempotency_keys DEFAULT VALUES",
                          "INSERT INTO refund_proposals (id,payment_id,status) VALUES "
                          "(gen_random_uuid(),gen_random_uuid(),'approved')"):
            denied(engine, statement)


def authenticate(client, engine, subject):
    # Only this fixture creates a pre-verified session. No real identity service.
    settings = load_settings()
    handle = secrets.token_urlsafe(32)
    with Session(engine) as session, session.begin():
        session.add(LoginSession(digest=session_digest(settings, handle), issuer=settings.oidc_issuer, subject=subject,
                                 workspace_id="local-demo", expires_at=datetime.now(timezone.utc) + timedelta(minutes=5)))
    client.headers.update({"Cookie": SESSION_COOKIE + "=" + handle, "Origin": "https://console.example",
                           "X-CSRF-Token": csrf_token(settings, handle)})
    return client.get("/api/v1/me").raise_for_status().json()


def unhealthy(client, reason):
    result = client.get("/health/ready")
    assert result.status_code == 503 and result.json()["reason"] == reason
    assert client.get("/health/live").status_code == 200
    if reason.startswith("worker_"):
        health = client.get("/health/worker")
        assert health.status_code == 503 and health.json()["reason"] == reason


def completed_case(client):
    case, = client.get("/api/v1/cases").raise_for_status().json()["items"]
    assert case["latest_run_id"]
    for _ in range(80):
        run = client.get(f"/api/v1/runs/{case['latest_run_id']}").raise_for_status().json()
        assert run["case_id"] == case["id"] and run["provider"] == "mock" and not run["provider_calls"]
        if run["state"] not in ("queued", "running"):
            assert run["state"] == "completed" and run["decision"] == "proposed"
            detail = client.get(f"/api/v1/cases/{case['id']}").raise_for_status().json()
            assert detail["proposal_id"] == run["proposal_id"] and detail["evidence"]
            return detail
        time.sleep(.25)
    raise AssertionError("Shared worker did not finish the investigation")


def approve(client, engine):
    reviewer = authenticate(client, engine, "r")
    assert reviewer["role"] == "reviewer"
    case = completed_case(client)
    proposal, = client.get("/api/v1/proposals").raise_for_status().json()
    assert proposal["id"] == case["proposal_id"]
    assert proposal["created_by"] != reviewer["actor_id"] and proposal["status"] == "pending"
    for path in ("/health/worker", "/health/ready"):
        assert client.get(path).status_code == 200
    detail = f"/api/v1/proposals/{proposal['id']}"
    review = client.get(detail).raise_for_status().json()
    assert review["case_ids"] == [case["id"]] and "approve" in review["review_actions"]
    path = detail + "/approve"
    headers = {"Idempotency-Key": "shared-drill-approval"}
    body = {"expected_version": 1}
    first = client.post(path, headers=headers, json=body).raise_for_status().json()
    replay = client.post(path, headers=headers, json=body).raise_for_status()
    assert replay.headers["Idempotent-Replayed"] == "true" and replay.json() == first
    assert first["payment_id"] == str(demo_id("duplicate-payment")) and first["proposal_id"] == proposal["id"]
    assert (first["amount_cents"], first["currency"]) == (2900, "CAD")
    assert client.get("/api/v1/refunds").json() == [first]
    assert client.get(detail).raise_for_status().json()["refund"] == first
    with Session(engine) as session:
        actor, target = session.execute(text(
            "SELECT actor_id, target_id FROM audit_events WHERE action='proposal_approved'")).one()
        assert actor == reviewer["actor_id"] and str(target) == proposal["id"]
        assert session.scalar(text("SELECT count(*) FROM idempotency_keys")) == 1
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/api/v1/me").status_code == 401


def run(action, client, engine):
    if action == "missing-grant":
        unhealthy(client, "database_permissions")
    elif action == "permissions":
        permissions(engine, True)
    elif action == "queue":
        permissions(engine, False)
        unhealthy(client, "worker_missing")
        assert client.get("/api/v1/me", headers={"X-Forwarded-Proto": "http"}).status_code == 403
        assert client.get("/api/v1/me", headers={"X-Demo-Persona": "analyst"}).status_code == 401
        assert authenticate(client, engine, "a")["role"] == "analyst"
        payload = {"customer_id": str(DEMO_CUSTOMER_ID), "request": "Check the synthetic pair"}
        case = client.post("/api/v1/cases", json=payload).raise_for_status().json()
        assert client.post(f"/api/v1/cases/{case['id']}/runs", json={}).status_code == 202
        # Accidentally sharing the API login must fail before claiming the
        # queued case or recording progress for the real worker.
        try:
            claim(engine, poll_settings=load_settings())
        except SystemExit as exc:
            assert "Worker database permissions" in str(exc)
        else:
            raise AssertionError("Worker accepted the API login")
        unhealthy(client, "worker_missing")
        assert client.get(f"/api/v1/cases/{case['id']}").json()["latest_run_state"] == "queued"
        assert client.post("/auth/logout").status_code == 204
    elif action == "approve":
        approve(client, engine)
    elif action == "stale":
        unhealthy(client, "worker_stale")
    else:
        raise ValueError("Unknown shared probe")


if __name__ == "__main__":
    if not __debug__ or os.environ.get("OPS_AGENT_ISOLATED_DRILL") != "1":
        raise SystemExit("Use scripts.recovery with isolated containers.")
    assert {p.name for p in Path("/sys/class/net").iterdir()} == {"lo"}
    assert os.environ["APP_ENV"] == "shared" and os.environ["AUTH_MODE"] == "oidc"
    assert os.environ["MODEL_PROVIDER"] == "mock" and os.environ["ALLOW_HOSTED_CALLS"] == "false"
    assert re.fullmatch(r"postgresql://(api|worker)_check:[0-9a-f]{64}@127\.0\.0\.1:5432/ops_agent_test",
                        os.environ["DATABASE_URL"])
    with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False, timeout=10,
                      headers={"Host": "console.example", "X-Forwarded-Proto": "https"}) as http:
        run(sys.argv[1], http, create_database_engine())
