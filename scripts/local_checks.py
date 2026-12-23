"""Run the existing CI gates on disposable PostgreSQL, independent of the demo volume."""
import argparse
import os
import re
import secrets
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POSTGRES = "postgres:17.12-alpine3.25@sha256:af0fdbc877fc571fd90e131fc083cd84b6ab35e2123a34192592c016cffb8428"


def docker(*args, data=None, env=None, expected=0, timeout=90):
    """Keep CLI output (which can include configuration or binary data) private."""
    try:
        result = subprocess.run(["docker", *args], cwd=ROOT, env={**os.environ, **(env or {})},
                                input=data, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        raise SystemExit(f"Docker {args[0]} unavailable or timed out. Check the local engine.") from None
    if result.returncode != expected:
        if args[0] == "stop" and b"No such container" in result.stderr:
            return b""  # A failed --rm container has already exited.
        locations = re.findall(rb'File "<stdin>", line (\d+)', result.stderr)
        hint = f" Probe line {int(locations[-1])}." if locations else ""
        raise SystemExit(f"Docker {args[0]} returned {result.returncode}, expected {expected}.{hint}")
    return result.stdout


def local_context():
    if os.environ.get("DOCKER_HOST") or os.environ.get("BUILDX_BUILDER"):
        raise SystemExit("Unset DOCKER_HOST and BUILDX_BUILDER and select a local Docker context.")
    context = docker("context", "show").decode().strip()
    endpoint = docker("context", "inspect", context, "--format", "{{.Endpoints.docker.Host}}").strip()
    if not endpoint.startswith((b"unix:///", b"npipe:////./pipe/")):
        raise SystemExit("Select a local Docker socket or named pipe.")
    # Keep subsequent run/stop calls on this context even if the CLI default changes.
    os.environ["DOCKER_CONTEXT"] = context
    return context


@contextmanager
def container(*args, env=None):
    identifier = docker("run", "--rm", "-d", *args, env=env, timeout=180).decode().strip()
    if not re.fullmatch("[0-9a-f]{64}", identifier):
        raise SystemExit("Docker did not return a container ID.")
    try:
        yield identifier
    finally:
        docker("stop", "--time", "5", identifier)


def database_url(password, port=5432):
    return f"postgresql://ops_agent:{password}@127.0.0.1:{port}/ops_agent_test"


@contextmanager
def postgres(password, *, share_network=None):
    network = ("--network", "container:" + share_network) if share_network else ("-p", "127.0.0.1::5432")
    with container(*network, "--tmpfs", "/var/lib/postgresql/data", "-e", "POSTGRES_PASSWORD", POSTGRES,
                   env={"POSTGRES_PASSWORD": secrets.token_hex(32)}) as db:
        # The entrypoint's temporary init server has only a Unix socket. Wait for TCP.
        docker("exec", db, "sh", "-ec",
               'until pg_isready -q -h 127.0.0.1 -U postgres -d postgres; do sleep 1; done', timeout=60)
        if not re.fullmatch("[0-9a-f]{64}", password):
            raise SystemExit("Expected a disposable generated password.")
        sql = (f"CREATE ROLE ops_agent LOGIN PASSWORD '{password}' NOSUPERUSER NOCREATEDB NOCREATEROLE;\n"
               "CREATE DATABASE ops_agent_test OWNER ops_agent;\n")
        docker("exec", "-i", db, "psql", "-X", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "postgres",
               data=sql.encode())
        yield db


def gate_environment(binding, password):
    from ops_agent.settings import SETTING_NAMES, clear_libpq_environment

    match = re.fullmatch(r"127\.0\.0\.1:(\d{1,5})", binding)
    if not match or not 1 <= int(match[1]) <= 65535:
        raise SystemExit("Expected one loopback database port.")
    url = database_url(password, int(match[1]))
    env = {key: value for key, value in os.environ.items() if key.upper() not in SETTING_NAMES}
    clear_libpq_environment(env)
    env.update(DATABASE_URL=url, TEST_DATABASE_URL=url, OPS_AGENT_TEST_USE_DEV_DATABASE="1",
               APP_ENV="test", AUTH_MODE="local_demo", MODEL_PROVIDER="mock", ALLOW_HOSTED_CALLS="false",
               PYTHON_DOTENV_DISABLED="1")
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gate", choices=("verify", "browser"))
    args = parser.parse_args()
    local_context()
    password = secrets.token_hex(32)
    print("Starting disposable loopback PostgreSQL for " + args.gate, flush=True)
    with postgres(password) as db:
        binding = docker("port", db, "5432/tcp").decode().strip()
        env = gate_environment(binding, password)
        module = "scripts.verify_backend" if args.gate == "verify" else "scripts.browser_checks"
        return subprocess.run([sys.executable, "-B", "-m", module], cwd=ROOT, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
