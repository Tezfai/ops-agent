import json
import logging
import os
import uuid
from typing import get_args

import pytest

from ops_agent import telemetry
from ops_agent.gateway import Clarification
from ops_agent.runtime_access import grants
from scripts import local_checks, operations


def test_grants_require_separate_roles_and_never_provision():
    for names in (("same", "same"), ("public", "w"), ("a", "PUBLIC"), ("a;b", "w"), ("a", "a" * 64)):
        with pytest.raises(ValueError):
            grants(*names)
    sql = grants("api_role", "worker_role")
    assert sql.startswith("BEGIN;") and sql.endswith("COMMIT;")
    assert "CREATE" not in sql and "GRANT ALL" not in sql


def test_every_clarification_reason_is_named_in_logs():
    assert set(get_args(Clarification)) <= telemetry._REASONS


def test_worker_alerts_on_changes_and_recovers(monkeypatch, capsys):
    observations = iter(["worker_missing", "worker_missing", None, None, "worker_stale"])
    monkeypatch.setattr(operations, "worker_status", lambda *_: next(observations))
    monkeypatch.setattr(operations.time, "sleep", lambda _: None)
    with pytest.raises(StopIteration):
        operations.monitor(None, None, True)
    assert [(event["result"], event["reason"]) for event in
            map(json.loads, capsys.readouterr().out.splitlines())] == [
        ("alert", "worker_missing"), ("ok", None), ("alert", "worker_stale")]


def test_worker_check_fails_closed_on_database_error(capsys):
    class Offline:
        def begin(self):
            raise RuntimeError("private-canary")

    assert operations.monitor(Offline(), None, False) == 1
    report = json.loads(capsys.readouterr().out)
    assert report == {"event": "worker_health", "result": "alert", "reason": "database_unavailable"}


def test_provider_events_are_bounded_and_first_call_is_separate(caplog, monkeypatch):
    monkeypatch.setattr(telemetry, "_seen", set())
    caplog.set_level(logging.INFO, logger=telemetry.logger.name)
    run_id = uuid.uuid4()
    telemetry.model_finished(run_id, "mock", 1, 180, None)
    telemetry.model_finished(run_id, "mock", 2, 10, "private-canary")
    telemetry.model_finished(run_id, "local", 1, 55, "provider_timeout")
    telemetry.emit("run", run_id="private-canary", provider="private-canary", result="failed")
    first, second, third, unknown = map(json.loads, caplog.messages)
    assert first["run_id"] == str(run_id) and first["cold"] and first["result"] == "returned"
    assert not second["cold"] and second["reason"] == "other"
    assert third["cold"] and third["reason"] == "provider_timeout"
    assert "provider" not in unknown and "run_id" not in unknown
    assert "private-canary" not in caplog.text


def test_event_summary_separates_categories_cold_starts_and_invalid_input():
    events = [
        {"event": "http", "operation": "approve_proposal", "status": 409},
        {"event": "http", "operation": "reject_proposal", "status": 409},
        {"event": "http", "operation": "approve_proposal", "status": 200},
        {"event": "worker", "result": "retry"},
        {"event": "worker", "result": "abandoned"},
        *[{"event": "model", "provider": "mock", "duration_ms": ms, "cold": cold}
          for ms, cold in [(30, False), (10, False), (0.123, True), (-5, True), (True, False), (2, "no")]],
        {"event": "model", "provider": "private-canary", "duration_ms": 10, "cold": True},
    ]
    data = operations.summarize(["unstructured", "[]", *map(json.dumps, events)])
    assert data["approval_conflicts"] == data["worker_retries"] == 1
    assert data["ignored_lines"] == 6
    assert data["model_latency_ms"]["mock"] == {
        "cold": {"samples": 1, "p50": 0.123, "p95": 0.123},
        "warm": {"samples": 2, "p50": 20, "p95": 29},
    }
    assert data["model_latency_ms"]["local"]["cold"] == {"samples": 0, "p50": None, "p95": None}
    assert "private-canary" not in json.dumps(data)


def test_operator_database_errors_never_print_connection_details(monkeypatch):
    monkeypatch.setattr("sys.argv", ["operations"])

    def unavailable():
        raise ValueError("private-canary")

    monkeypatch.setattr(operations, "create_database_engine", unavailable)
    with pytest.raises(SystemExit, match="^Metrics unavailable. Check database readiness and access.$"):
        operations.main()


def test_local_gate_discards_inherited_settings_and_rejects_unsafe_bindings(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "192.0.2.8")
    for name in ("OPENAI_API_KEY", "OIDC_CLIENT_SECRET", "DATABASE_URL", "TEST_DATABASE_URL", "SMALL_MODEL"):
        monkeypatch.setenv(name, "private-canary")
    monkeypatch.setenv("MODEL_PROVIDER", "openai")
    monkeypatch.setenv("ALLOW_HOSTED_CALLS", "true")
    monkeypatch.setenv("PGHOSTADDR", "192.0.2.1")
    monkeypatch.setenv("PGSERVICE", "fixture")
    monkeypatch.setenv("PGOPTIONS", "private-canary")
    env = local_checks.gate_environment("127.0.0.1:12345", "a" * 64)
    assert env["DATABASE_URL"] == env["TEST_DATABASE_URL"] == local_checks.database_url("a" * 64, 12345)
    assert env["MODEL_PROVIDER"] == "mock" and env["ALLOW_HOSTED_CALLS"] == "false"
    assert not {"OPENAI_API_KEY", "OIDC_CLIENT_SECRET", "SMALL_MODEL"} & env.keys()
    assert not {"PGHOSTADDR", "PGSERVICE", "PGOPTIONS"} & env.keys()
    assert "TRUSTED_PROXY_IPS" not in env
    assert os.environ["PGSERVICE"] == "fixture"
    assert env["PYTHON_DOTENV_DISABLED"] == "1"
    for invalid in ("0.0.0.0:1234", "127.0.0.1:0", "127.0.0.1:65536", "127.0.0.1:1234\n[::]:1234"):
        with pytest.raises(SystemExit, match="loopback"):
            local_checks.gate_environment(invalid, "a" * 64)


def test_demo_isolates_both_cli_and_worker_environments(monkeypatch):
    from scripts import demo

    env = dict(PGHOSTADDR="192.0.2.1", PGSERVICE="fixture", PGOPTIONS="private-canary",
               DATABASE_URL="private-canary", TEST_DATABASE_URL="private-canary", OPENAI_API_KEY="private-canary",
               APP_ENV="shared", MODEL_PROVIDER="openai", ALLOW_HOSTED_CALLS="true")
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(demo, "docker", lambda *args: b"127.0.0.1:12345")
    demo.configure("db", "a" * 64)
    assert env == dict(DATABASE_URL=local_checks.database_url("a" * 64, 12345), PYTHON_DOTENV_DISABLED="1",
                       APP_ENV="local", AUTH_MODE="local_demo", MODEL_PROVIDER="mock", ALLOW_HOSTED_CALLS="false")


def test_local_checks_refuse_remote_docker(monkeypatch):
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.delenv("BUILDX_BUILDER", raising=False)
    replies = iter((b"remote", b"ssh://private-canary"))
    monkeypatch.setattr(local_checks, "docker", lambda *args: next(replies))
    with pytest.raises(SystemExit, match="local Docker socket"):
        local_checks.local_context()
    monkeypatch.setenv("DOCKER_HOST", "tcp://private-canary")
    with pytest.raises(SystemExit, match="Unset DOCKER_HOST"):
        local_checks.local_context()


def test_disposable_container_cleanup_on_failure_targets_only_created_id(monkeypatch):
    calls = []

    def fake(*args, **kwargs):
        calls.append(args)
        return b"b" * 64

    monkeypatch.setattr(local_checks, "docker", fake)
    with pytest.raises(RuntimeError):
        with local_checks.container("--network", "none", "test-image"):
            raise RuntimeError("failure in drill")
    assert calls == [("run", "--rm", "-d", "--network", "none", "test-image"), ("stop", "--time", "5", "b" * 64)]
