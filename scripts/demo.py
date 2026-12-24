"""Launch a fresh local walkthrough or rehearse it in an isolated browser."""
import argparse
import os
import secrets
import socket
import subprocess
import sys
import threading
import time

import httpx
import uvicorn

from ops_agent.settings import SETTING_NAMES, clear_libpq_environment, load_settings
from scripts.local_checks import ROOT, docker, gate_environment, local_context, postgres


def configure(db, password):
    """Configure this CLI process and its children exclusively for the new database."""
    binding = docker("port", db, "5432/tcp").decode().strip()
    settings = gate_environment(binding, password)
    clear_libpq_environment(os.environ)
    for key in (*SETTING_NAMES, "OPS_AGENT_TEST_USE_DEV_DATABASE"):
        os.environ.pop(key, None)
    os.environ.update(DATABASE_URL=settings["DATABASE_URL"], PYTHON_DOTENV_DISABLED="1",
                      APP_ENV="local", AUTH_MODE="local_demo", MODEL_PROVIDER="mock", ALLOW_HOSTED_CALLS="false")


def provider_environment(provider, *, model=None, max_tokens=None, max_calls=10):
    """Take only the selected provider's settings from the owner's configuration."""
    owner = load_settings()
    chosen = {"MODEL_PROVIDER": provider, "ALLOW_HOSTED_CALLS": "false"}
    if provider == "openai":
        if not owner.openai_api_key:
            raise SystemExit("Set OPENAI_API_KEY in the ignored .env first.")
        chosen.update(ALLOW_HOSTED_CALLS="true", OPENAI_API_KEY=owner.openai_api_key.reveal(),
                      OPENAI_MODEL=model or owner.openai_model, HOSTED_DAILY_CALL_LIMIT=str(max_calls))
    elif provider == "local":
        try:
            with httpx.Client(base_url="http://127.0.0.1:11434", trust_env=False, timeout=10) as client:
                models = client.get("/api/tags").raise_for_status().json()["models"]
        except httpx.HTTPError:
            raise SystemExit("Start the local Ollama server on port 11434 first.") from None
        name = model or owner.small_model
        digest = next((m["digest"] for m in models if m["name"] == name), None)
        if digest is None:
            raise SystemExit("That model is not installed in the local Ollama server.")
        chosen.update(SMALL_MODEL=name, SMALL_MODEL_REVISION=digest,
                      SMALL_MODEL_BASE_URL="http://127.0.0.1:11434/v1",
                      SMALL_MODEL_MAX_TOKENS=str(max_tokens or owner.small_model_max_tokens))
    return chosen


def run_browser(url, rehearsal_id, capture):
    # The browser gets neither the database credential nor application configuration.
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH", "HOME", "USERPROFILE", "LOCALAPPDATA", "SYSTEMROOT", "TEMP", "TMP", "PROGRAMFILES",
        "PROGRAMFILES(X86)", "SYSTEMDRIVE", "APPDATA", "COMSPEC", "PATHEXT", "CI", "PLAYWRIGHT_BROWSERS_PATH"}}
    env["OPS_WALKTHROUGH_URL"] = url
    env["OPS_REHEARSAL_ID"] = rehearsal_id
    if capture:
        env["OPS_WALKTHROUGH_CAPTURE"] = "1"
    result = subprocess.run(["node", "demo-check.mjs"], cwd=ROOT / "web", env=env, timeout=120)
    if result.returncode:
        raise SystemExit("Demo rehearsal failed.")


def serve(sock, args):
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    # The modifying browser test must recognize this exact disposable server.
    rehearsal_id = secrets.token_hex(16)
    headers = [("X-Ops-Rehearsal", rehearsal_id)] if args.check else []
    server = uvicorn.Server(uvicorn.Config("ops_agent.main:app", proxy_headers=False, access_log=False,
                                          headers=headers, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    with subprocess.Popen([sys.executable, "-B", "-m", "ops_agent.worker"], cwd=ROOT) as worker:
        try:
            thread.start()
            deadline = time.monotonic() + 20
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(.05)
            if not server.started or worker.poll() is not None:
                raise SystemExit("Local demo failed to start.")
            if args.check:
                run_browser(url, rehearsal_id, args.capture)
                if worker.poll() is not None:
                    raise SystemExit("Worker stopped during rehearsal.")
                return
            print(f"Temporary demo ready at {url}/console/  |  Ctrl+C discards this session.", flush=True)
            while thread.is_alive() and worker.poll() is None:
                thread.join(.5)
            raise SystemExit("A demo process stopped. Restart to get a fresh session.")
        finally:
            server.should_exit = True
            if worker.poll() is None:
                worker.terminate()
            thread.join(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000, help="Local port for a manual walkthrough")
    parser.add_argument("--check", action="store_true", help="Run the Playwright walkthrough on a fresh port and exit")
    parser.add_argument("--capture", action="store_true", help="Save rehearsal screenshots under web/preview")
    parser.add_argument("--provider", choices=("mock", "local", "openai"), default="mock",
                        help="Real inference is opt-in. The scripted model stays the default.")
    parser.add_argument("--allow-billable", action="store_true", help="Required for the openai provider")
    args = parser.parse_args()
    if args.check and args.provider != "mock":
        parser.error("The rehearsal always uses the scripted model")
    if args.provider == "openai" and not args.allow_billable:
        parser.error("OpenAI calls are billable. Add --allow-billable to authorize them.")
    if args.capture and not args.check:
        parser.error("--capture requires --check")
    if not 1 <= args.port <= 65535:
        parser.error("--port must be in the range 1 to 65535")
    if not (ROOT / "web/dist/index.html").is_file():
        raise SystemExit("Build the console first with npm --prefix web run build.")
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", 0 if args.check else args.port))
        except OSError:
            raise SystemExit("Demo port unavailable. Use --port with an available loopback port.") from None
        local_context()
        password = secrets.token_hex(32)
        # Read before configure() isolates this process from project settings.
        chosen = {} if args.provider == "mock" else provider_environment(args.provider)
        print("Preparing disposable PostgreSQL and synthetic payments...", flush=True)
        with postgres(password) as db:
            configure(db, password)
            for module in ("scripts.migrate", "scripts.seed"):
                if subprocess.run([sys.executable, "-B", "-m", module], cwd=ROOT).returncode:
                    raise SystemExit("Demo database preparation failed.")
            # Migration and seeding above never receive provider settings.
            os.environ.update(chosen)
            serve(sock, args)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Stopped the temporary demo.")
    except (OSError, subprocess.TimeoutExpired):
        raise SystemExit("Check local Docker, the browser installation and project dependencies.") from None
