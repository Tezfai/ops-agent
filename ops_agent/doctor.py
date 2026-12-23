"""Local configuration doctor.

Reports which settings are present, which mode is selected and what to do
next, without printing secret values or connection URLs. By default it only
contacts loopback services and never runs model inference.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

import httpx

from ops_agent.settings import (
    MODEL_PROVIDERS,
    PROJECT_ROOT,
    SECRET_NAMES,
    SETTING_NAMES,
    Settings,
    SettingsError,
    database_target,
    is_loopback_http_url,
    load_settings,
)

SHOWN_VALUES = frozenset({"APP_ENV", "AUTH_MODE", "MODEL_PROVIDER", "ALLOW_HOSTED_CALLS", "OPENAI_MODEL",
                          "HOSTED_DAILY_CALL_LIMIT", "LOCAL_RUN_SECONDS", "HOSTED_RUN_SECONDS",
                          "SMALL_MODEL", "SMALL_MODEL_REVISION", "SMALL_MODEL_MAX_TOKENS"})
NETWORK_TIMEOUT_SECONDS = 3.0


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    unverified: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)

    def add(self, line: str = "") -> None:
        self.lines.append(line)


@dataclass(frozen=True)
class DatabaseProbe:
    connected: bool
    revision: str | None = None
    error: str | None = None


def setting_line(settings: Settings, name: str) -> str:
    value = getattr(settings, name.lower())
    source = "set" if name in settings.explicitly_set else "default"
    if name in SECRET_NAMES:
        return f"  {name:<24} {'set (hidden)' if value else 'not set'}"
    if name == "SMALL_MODEL_BASE_URL":
        shown = "loopback HTTP" if is_loopback_http_url(value) else "invalid loopback HTTP URL"
        return f"  {name:<24} {shown} [{source}]"
    if name in SHOWN_VALUES:
        if value in ("", None):
            return f"  {name:<24} not set"
        if name in ("OPENAI_MODEL", "SMALL_MODEL", "SMALL_MODEL_REVISION") and not settings.safe_identifier(value, 128):
            return f"  {name:<24} invalid identifier (hidden)"
        if isinstance(value, bool):
            value = "true" if value else "false"
        return f"  {name:<24} {value} [{source}]"
    return f"  {name:<24} {'set' if value else 'not set'}"


def probe_database(url: str) -> DatabaseProbe:
    import psycopg

    conninfo = url.replace("postgresql+psycopg://", "postgresql://", 1)
    try:
        with psycopg.connect(conninfo, connect_timeout=int(NETWORK_TIMEOUT_SECONDS), autocommit=True) as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT to_regclass('public.alembic_version') IS NOT NULL")
                row = cursor.fetchone()
                if not row or not row[0]:
                    return DatabaseProbe(True, None)
                cursor.execute("SELECT version_num FROM public.alembic_version")
                row = cursor.fetchone()
                return DatabaseProbe(True, row[0] if row else None)
    except Exception as exc:
        return DatabaseProbe(False, error=type(exc).__name__)


def migration_heads() -> tuple[str, ...]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    return tuple(ScriptDirectory.from_config(config).get_heads())


def probe_local_model(settings: Settings, client: httpx.Client) -> tuple[str, str | None]:
    """Return (connection summary, short digest when the server is Ollama)."""
    base = settings.small_model_base_url.rstrip("/")
    try:
        response = client.get(f"{base}/models")
    except httpx.HTTPError as exc:
        return f"not reachable ({type(exc).__name__})", None
    if response.is_redirect:
        return "refused: server attempted a redirect", None
    if not response.is_success:
        return f"reachable but /models returned HTTP {response.status_code}", None
    try:
        models = response.json().get("data")
        if not isinstance(models, list) or any(
            not isinstance(item, dict) or not isinstance(item.get("id"), str) for item in models
        ):
            raise ValueError
        ids = {item["id"] for item in models}
    except (ValueError, AttributeError, RecursionError):
        return "reachable but /models returned an unexpected body", None
    listed = settings.small_model in ids
    summary = "connected; model listed" if listed else "connected; configured SMALL_MODEL is not listed"
    digest = None
    if listed:
        parsed = urlsplit(base)
        try:
            tags = client.get(urlunsplit((parsed.scheme, parsed.netloc, "/api/tags", "", "")))
            models = tags.json().get("models") if tags.is_success else []
            if not isinstance(models, list):
                raise ValueError
            for model in models:
                if isinstance(model, dict) and model.get("name") == settings.small_model:
                    value = str(model.get("digest", "")).removeprefix("sha256:")
                    if re.fullmatch(r"[0-9a-fA-F]{64}", value):
                        digest = value.lower()
        except (httpx.HTTPError, ValueError, AttributeError, RecursionError):
            digest = None
    return summary, digest


def build_report(settings: Settings, *, check_network: bool = True, connect_remote: bool = False,
                 database_probe: Callable[[str], DatabaseProbe] = probe_database,
                 http_client: httpx.Client | None = None) -> Report:
    report = Report()
    report.add("ops-agent doctor - synthetic data, simulated refunds only")
    report.add()
    report.add("Configuration (values of secrets and URLs are never shown):")
    for name in SETTING_NAMES:
        report.add(setting_line(settings, name))

    report.add()
    report.add("Mode:")
    auth_note = "local demo personas (not authentication)" if settings.auth_mode == "local_demo" else "OIDC"
    report.add(f"  APP_ENV={settings.app_env}, AUTH_MODE={settings.auth_mode}: {auth_note}")
    for problem in settings.runtime_problems():
        report.add(f"  BLOCKER: {problem}")
        report.blockers.append(problem)

    report.add()
    report.add("Database:")
    target = database_target(settings.database_url)
    if target == "unset":
        report.add("  DATABASE_URL: not set")
        report.blockers.append("DATABASE_URL is not set.")
        report.next_steps.append("Set DATABASE_URL in .env to a local PostgreSQL database.")
    elif target == "invalid":
        report.add("  DATABASE_URL: invalid (expected a postgresql:// URL)")
        report.blockers.append("DATABASE_URL is invalid.")
    else:
        report.add(f"  DATABASE_URL target: {target}")
        if not check_network:
            report.add("  connected: not checked (--no-network)")
            report.unverified.append("database connection")
        elif target == "loopback" or connect_remote:
            probe = database_probe(settings.database_url.reveal())
            if not probe.connected:
                report.add(f"  connected: no ({probe.error})")
                report.blockers.append("Database is not reachable.")
                report.next_steps.append("Start local PostgreSQL and check DATABASE_URL credentials.")
            else:
                heads = migration_heads()
                at_head = probe.revision in heads
                report.add("  connected: yes (read-only checks)")
                report.add(f"  schema revision: {probe.revision or 'none'}; head: {', '.join(heads)}"
                           f"{'' if at_head else ' (NOT AT HEAD)'}")
                if not at_head:
                    report.blockers.append("Database schema is not at the migration head.")
                    report.next_steps.append("Run: .\\.venv\\Scripts\\python.exe scripts\\migrate.py")
        else:
            report.add("  connected: not checked (remote; doctor checks loopback only by default)")
            report.unverified.append("database connection")
            report.next_steps.append("Prefer a local PostgreSQL DATABASE_URL; use --connect-remote for a "
                                     "read-only check of a remote database.")
    test_target = database_target(settings.test_database_url)
    report.add(f"  TEST_DATABASE_URL target: {test_target}")
    if test_target == "remote":
        report.add("  WARNING: unattended tests only use a loopback test database.")
    if settings.test_database_url and settings.test_database_url == settings.database_url:
        report.add("  BLOCKER: TEST_DATABASE_URL must differ from DATABASE_URL.")
        report.blockers.append("TEST_DATABASE_URL must differ from DATABASE_URL.")

    report.add()
    report.add("Model providers (doctor never runs inference):")
    owned_client = http_client is None
    client = http_client or httpx.Client(timeout=NETWORK_TIMEOUT_SECONDS, trust_env=False, follow_redirects=False)
    try:
        for name in MODEL_PROVIDERS:
            status = settings.provider_status(name)
            selected = " (selected)" if name == settings.model_provider else ""
            state = "configured" if status.available else "disabled"
            report.add(f"  {name}{selected}: {state}. {status.reason}")
            if name == "local" and status.available and check_network:
                summary, digest = probe_local_model(settings, client)
                report.add(f"    connection: {summary}")
                if digest:
                    report.add(f"    ollama digest prefix: {digest[:12]}")
                    expected = settings.small_model_revision.lower().removeprefix("sha256:")
                    if re.fullmatch(r"[0-9a-f]{12,64}", expected) and not digest.startswith(expected):
                        mismatch = "Ollama digest differs from SMALL_MODEL_REVISION. Check the installed model."
                        report.add("    " + mismatch)
                        if selected:
                            report.blockers.append(mismatch)
                elif selected:
                    report.unverified.append("local model revision")
                report.add("    inference verified: no")
            if name == "openai":
                report.add("    connection: not checked (hosted; scripts\\check_model.py makes one billable request)")
    finally:
        if owned_client:
            client.close()
    try:
        settings.require_selected_provider()
    except SettingsError as exc:
        report.blockers.append(str(exc))

    report.add()
    if report.blockers:
        report.add("Result: NOT READY")
        for blocker in report.blockers:
            report.add(f"  - {blocker}")
    elif report.unverified:
        report.add("Result: configuration valid; not verified: " + ", ".join(report.unverified))
    else:
        report.add("Result: ready for local use with the selected provider")
    if report.next_steps:
        report.add("Next steps:")
        for step in dict.fromkeys(report.next_steps):
            report.add(f"  - {step}")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--connect-remote", action="store_true",
                        help="also run a read-only connection check against a non-loopback DATABASE_URL")
    parser.add_argument("--no-network", action="store_true", help="skip all connection checks")
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
    except SettingsError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    report = build_report(settings, check_network=not args.no_network, connect_remote=args.connect_remote)
    print("\n".join(report.lines))
    return 1 if report.blockers else 0


if __name__ == "__main__":
    raise SystemExit(main())
