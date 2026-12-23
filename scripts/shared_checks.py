"""Shared-mode release checks on a new networkless database, never a supplied target."""
import json
import secrets
from pathlib import Path

from ops_agent.runtime_access import grants
from scripts.local_checks import container, database_url, docker, postgres

PROBE = Path(__file__).with_name("shared_probe.py")


def shared_drill(image):
    passwords = {role: secrets.token_hex(32) for role in ("ops_agent", "api_check", "worker_check")}
    options = {
        "APP_ENV": "shared", "AUTH_MODE": "oidc", "MODEL_PROVIDER": "mock", "ALLOW_HOSTED_CALLS": "false",
        "OIDC_ISSUER": "https://idp.example", "OIDC_CLIENT_ID": "check", "OIDC_CLIENT_SECRET": secrets.token_hex(32),
        "SESSION_SECRET": secrets.token_hex(32), "OIDC_REDIRECT_URI": "https://console.example/auth/callback",
        "TRUSTED_PROXY_IPS": "127.0.0.1",
    }
    flags = ("--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
             *(item for key in (*options, "DATABASE_URL") for item in ("-e", key)))

    def config(role):
        url = database_url(passwords[role]).replace("ops_agent:", role + ":")
        return dict(options, DATABASE_URL=url)

    def probe(cid, action):
        print(f"Checking shared {action}...", flush=True)
        docker("exec", "-i", "-e", "OPS_AGENT_ISOLATED_DRILL=1", cid, "python", "-", action, data=PROBE.read_bytes())

    with container("--network", "none", *flags, image, env=config("api_check")) as api:
        with postgres(passwords["ops_agent"], share_network=api) as db:
            def sql(statement):
                docker("exec", "-i", db, "psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-U", "postgres",
                       "-d", "ops_agent_test", data=statement.encode())

            def monitor(reason):
                output = docker("exec", api, "python", "-m", "scripts.operations", "--check-worker",
                                expected=1 if reason else 0)
                if json.loads(output) != {"event": "worker_health", "reason": reason,
                                         "result": "alert" if reason else "ok"}:
                    raise SystemExit("Unexpected worker monitor output.")

            for module in ("scripts.migrate", "scripts.seed"):
                docker("exec", "-e", "DATABASE_URL", api, "python", "-m", module, env=config("ops_agent"))
            for role in ("api_check", "worker_check"):
                sql(f"CREATE ROLE {role} LOGIN NOINHERIT PASSWORD '{passwords[role]}';")
            sql("""INSERT INTO memberships(issuer, subject, workspace_id, role) VALUES
                   ('https://idp.example','a','local-demo','analyst'),
                   ('https://idp.example','r','local-demo','reviewer');""")
            sql(grants("api_check", "worker_check"))
            sql("REVOKE UPDATE (lock_guard) ON memberships FROM api_check;")
            probe(api, "missing-grant")
            sql(grants("api_check", "worker_check"))
            sql("GRANT UPDATE (role) ON memberships TO api_check;")
            probe(api, "missing-grant")
            sql("REVOKE UPDATE (role) ON memberships FROM api_check;")
            sql("GRANT CREATE ON SCHEMA public TO api_check;")
            probe(api, "missing-grant")
            sql("REVOKE CREATE ON SCHEMA public FROM api_check;")
            probe(api, "queue")
            monitor("worker_missing")
            print("PASS shared origin, role restrictions, failed readiness and absent-worker alert.", flush=True)
            with container("--network", "container:" + api, *flags, image, "python", "-m", "ops_agent.worker",
                           env=config("worker_check")) as worker:
                probe(worker, "permissions")
                probe(api, "approve")
                monitor(None)
            # Only age a heartbeat after its disposable worker has stopped.
            sql("UPDATE worker_heartbeats SET seen_at=clock_timestamp()-interval '2 minutes';")
            probe(api, "stale")
            monitor("worker_stale")
            print("PASS separate worker, single approval and replay, stalled-worker alert.", flush=True)
