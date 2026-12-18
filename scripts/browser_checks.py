"""Run Playwright against a temporary loopback server and disposable test schemas."""
import os
import socket
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from ops_agent.database import create_database_engine
from ops_agent.main import app
from ops_agent.models import Invoice, Payment
from ops_agent.worker import ScriptedModel, work_once
from scripts.run_scenarios import isolated_database, seed_scenario

WEB = Path(__file__).resolve().parents[1] / "web"


class SlowMock(ScriptedModel):
    def next_turn(self, history):
        if len(history) == 1:
            time.sleep(2)  # give the browser time to reload during inference
        return super().next_turn(history)


def correct_evidence(db, scenario, payment_ids):
    with Session(db) as session, session.begin():
        original, target = (session.get_one(Payment, pid) for pid in payment_ids)
        if scenario == "stale":
            original.captured_at -= timedelta(hours=1)
        elif scenario == "replacement":
            invoice = session.get_one(Invoice, target.invoice_id)
            original.amount_cents = target.amount_cents = invoice.amount_cents = 4900
        elif scenario == "duplicate":
            target.amount_cents, target.currency = 4900, "USD"
        else:
            raise ValueError("No correction for this scenario")


def check(engine, scenario):
    with isolated_database(engine) as db, socket.socket() as sock, TemporaryDirectory() as tmp:
        payment_ids = seed_scenario(db, scenario != "separate")
        # Only the harness edits seeded evidence. Playwright signals when the dialog is open.
        correction = Path(tmp) / "correct"
        app.state.session_factory = sessionmaker(db, expire_on_commit=False)
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.05)
            else:
                raise RuntimeError("Local test server failed to start")
            env = {k: v for k, v in os.environ.items() if k.upper() in {
                "PATH", "HOME", "USERPROFILE", "LOCALAPPDATA", "SYSTEMROOT", "TEMP", "TMP",
                "PROGRAMFILES", "PROGRAMFILES(X86)", "SYSTEMDRIVE", "APPDATA", "COMSPEC", "PATHEXT", "CI", "PLAYWRIGHT_BROWSERS_PATH"}}
            env.update(CONSOLE_URL=url, SCENARIO=scenario, CORRECTION_SIGNAL=str(correction))
            if sys.platform == "win32":
                env["EDGE_CHANNEL"] = "msedge"
            with subprocess.Popen(["node", "node_modules/@playwright/test/cli.js", "test", "--workers=1"],
                                  cwd=WEB, env=env) as tests:
                try:
                    ends = time.monotonic() + 100
                    while tests.poll() is None:
                        if time.monotonic() > ends:
                            raise RuntimeError("Browser check timed out")
                        if correction.exists():
                            correct_evidence(db, scenario, payment_ids)
                            correction.unlink()
                        if not work_once(db, app.state.settings, SlowMock()):
                            time.sleep(.1)
                    if tests.returncode:
                        raise SystemExit(tests.returncode)
                finally:
                    if tests.poll() is None:
                        tests.terminate()
        finally:
            server.should_exit = True
            thread.join()
            del app.state.session_factory


def main():
    value = os.environ.get("TEST_DATABASE_URL", "")
    try:
        db = make_url(value)
    except Exception:
        raise SystemExit("Missing disposable test database") from None
    if (db.host != "127.0.0.1" or db.database != "ops_agent_test" or db.query
            or os.getenv("OPS_AGENT_TEST_USE_DEV_DATABASE") != "1"):
        raise SystemExit("Only the disposable loopback test database is allowed")
    os.environ.update(DATABASE_URL=value, APP_ENV="test", AUTH_MODE="local_demo", MODEL_PROVIDER="mock",
                      ALLOW_HOSTED_CALLS="false")
    engine = create_database_engine(value)
    try:
        for scenario in ("duplicate", "separate", "reject", "replacement", "stale"):
            check(engine, scenario)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
