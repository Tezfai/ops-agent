"""Typed application settings.

Values come from the process environment first, then the project's ignored
`.env` file. Nothing is loaded at import time; call `load_settings()`.
Secret values are wrapped so they never appear in repr, logs or errors.
"""

from __future__ import annotations

import ipaddress
import os
import re
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeGuard
from urllib.parse import urlsplit

from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DOTENV = PROJECT_ROOT / ".env"

APP_ENVS = ("local", "test", "shared")
AUTH_MODES = ("local_demo", "oidc")
MODEL_PROVIDERS = ("mock", "local", "openai")
MODEL_ID_MAX_LENGTH = 50
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:[/:][A-Za-z0-9][A-Za-z0-9._-]*)*")
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
MIN_SESSION_SECRET_LENGTH = 32
# Obvious development values that must never protect a shared deployment.
WEAK_SESSION_SECRETS = frozenset({"dev", "development", "secret", "changeme", "change-me", "local", "test"})

# Every setting in the configuration contract, in display order.
SETTING_NAMES = (
    "APP_ENV", "AUTH_MODE", "TRUSTED_PROXY_IPS", "MODEL_PROVIDER", "ALLOW_HOSTED_CALLS",
    "RUN_ACTOR_LIMIT", "RUN_WORKSPACE_LIMIT",
    "HOSTED_DAILY_CALL_LIMIT", "LOCAL_RUN_SECONDS", "HOSTED_RUN_SECONDS",
    "DATABASE_URL", "TEST_DATABASE_URL",
    "OPENAI_API_KEY", "OPENAI_MODEL",
    "SMALL_MODEL_BASE_URL", "SMALL_MODEL", "SMALL_MODEL_REVISION", "SMALL_MODEL_MAX_TOKENS",
    "OIDC_ISSUER", "OIDC_CLIENT_ID", "OIDC_CLIENT_SECRET", "OIDC_REDIRECT_URI", "SESSION_SECRET",
)
SECRET_NAMES = frozenset({"DATABASE_URL", "TEST_DATABASE_URL", "OPENAI_API_KEY", "OIDC_CLIENT_SECRET",
                          "SESSION_SECRET"})
DEFAULTS = {
    "RUN_ACTOR_LIMIT": "4",
    "RUN_WORKSPACE_LIMIT": "16",
    "HOSTED_DAILY_CALL_LIMIT": "10",
    "LOCAL_RUN_SECONDS": "180",
    "HOSTED_RUN_SECONDS": "90",
    "APP_ENV": "local",
    "AUTH_MODE": "local_demo",
    "MODEL_PROVIDER": "mock",
    "ALLOW_HOSTED_CALLS": "false",
    "OPENAI_MODEL": "gpt-4.1-mini",
    "SMALL_MODEL_BASE_URL": "http://127.0.0.1:11434/v1",
    "SMALL_MODEL": "qwen3:4b",
    "SMALL_MODEL_MAX_TOKENS": "1024",
}


class SettingsError(ValueError):
    """Invalid or unusable configuration. Messages name settings, never values."""


def valid_identifier(value: object, limit: int = MODEL_ID_MAX_LENGTH) -> TypeGuard[str]:
    return (isinstance(value, str) and len(value) <= limit and MODEL_ID.fullmatch(value) is not None
            and not value.lower().startswith(("sk-", "hf_", "bearer-")))


class Secret:
    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __bool__(self) -> bool:
        return bool(self._value)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Secret) and other._value == self._value

    def __hash__(self) -> int:
        return hash(self._value)

    def __repr__(self) -> str:
        return "Secret('***')" if self._value else "Secret('')"

    __str__ = __repr__


@dataclass(frozen=True)
class ProviderStatus:
    name: str
    available: bool
    missing: tuple[str, ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class Settings:
    app_env: str
    auth_mode: str
    model_provider: str
    allow_hosted_calls: bool
    database_url: Secret
    test_database_url: Secret
    openai_api_key: Secret
    openai_model: str
    small_model_base_url: str
    small_model: str
    small_model_revision: str
    small_model_max_tokens: int
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret: Secret
    oidc_redirect_uri: str
    session_secret: Secret
    trusted_proxy_ips: tuple[str, ...] = ()
    run_actor_limit: int = 4
    run_workspace_limit: int = 16
    hosted_daily_call_limit: int = 10
    local_run_seconds: int = 180
    hosted_run_seconds: int = 90
    # Names whose value came from the environment or .env rather than a default.
    explicitly_set: frozenset[str] = field(default_factory=frozenset)

    def safe_identifier(self, value: object, limit: int = MODEL_ID_MAX_LENGTH) -> bool:
        return valid_identifier(value, limit) and not any(
            secret and secret.reveal() in value for secret in
            (self.openai_api_key, self.oidc_client_secret, self.session_secret)
        )

    def provider_status(self, name: str | None = None) -> ProviderStatus:
        name = name or self.model_provider
        if name == "mock":
            return ProviderStatus("mock", True, reason="Built-in scripted model; no credentials needed.")
        if name == "local":
            missing = tuple(key for key, value in (
                ("SMALL_MODEL_BASE_URL", self.small_model_base_url),
                ("SMALL_MODEL", self.small_model),
                ("SMALL_MODEL_REVISION", self.small_model_revision),
            ) if not value)
            if missing:
                return ProviderStatus("local", False, missing,
                                      "Set " + ", ".join(missing) + " for the local model server.")
            if not is_loopback_http_url(self.small_model_base_url):
                return ProviderStatus("local", False, ("SMALL_MODEL_BASE_URL",),
                                      "SMALL_MODEL_BASE_URL must be an HTTP loopback URL without credentials.")
            if not self.safe_identifier(self.small_model) or not self.safe_identifier(self.small_model_revision, 128):
                return ProviderStatus("local", False, reason="Check SMALL_MODEL and SMALL_MODEL_REVISION identifiers.")
            if not 1 <= self.small_model_max_tokens <= 4096:
                return ProviderStatus("local", False, reason="SMALL_MODEL_MAX_TOKENS must be between 1 and 4096.")
            return ProviderStatus("local", True, reason="Settings present; connection and inference not verified.")
        if name == "openai":
            missing = []
            if not self.allow_hosted_calls:
                missing.append("ALLOW_HOSTED_CALLS")
            if not self.openai_api_key:
                missing.append("OPENAI_API_KEY")
            if not self.openai_model:
                missing.append("OPENAI_MODEL")
            if missing:
                reason = "Hosted calls are disabled." if "ALLOW_HOSTED_CALLS" in missing else "Hosted model not configured."
                return ProviderStatus("openai", False, tuple(missing),
                                      f"{reason} Required: " + ", ".join(missing) + ". Hosted calls are billable.")
            if not self.safe_identifier(self.openai_model):
                return ProviderStatus("openai", False, reason="Check the OPENAI_MODEL identifier.")
            return ProviderStatus("openai", True, reason="Configured and explicitly enabled; calls are billable.")
        raise SettingsError(f"Unknown model provider; MODEL_PROVIDER must be one of {', '.join(MODEL_PROVIDERS)}.")

    def require_selected_provider(self) -> ProviderStatus:
        """Fail with an actionable error instead of silently using another provider."""
        status = self.provider_status()
        if not status.available:
            raise SettingsError(f"MODEL_PROVIDER={self.model_provider} is unavailable. {status.reason}")
        return status

    def runtime_problems(self) -> list[str]:
        """Problems that must stop the API or worker from starting in this mode."""
        problems: list[str] = []
        if self.app_env == "shared":
            if self.auth_mode != "oidc":
                problems.append("Shared mode requires AUTH_MODE=oidc; local_demo is not authentication.")
            for key, value in (("OIDC_ISSUER", self.oidc_issuer), ("OIDC_CLIENT_ID", self.oidc_client_id),
                               ("OIDC_CLIENT_SECRET", self.oidc_client_secret.reveal()),
                               ("OIDC_REDIRECT_URI", self.oidc_redirect_uri)):
                if not value:
                    problems.append(f"Shared mode requires {key}.")
            for key, value in (("OIDC_ISSUER", self.oidc_issuer), ("OIDC_REDIRECT_URI", self.oidc_redirect_uri)):
                if value and not is_https_endpoint(value):
                    problems.append(f"Shared mode requires an https {key} without credentials, query or fragment.")
            if len(self.oidc_issuer) > 512:
                problems.append("OIDC_ISSUER exceeds 512 characters.")
            if (is_https_endpoint(self.oidc_redirect_uri)
                    and urlsplit(self.oidc_redirect_uri).path != "/auth/callback"):
                problems.append("OIDC_REDIRECT_URI must use the /auth/callback path.")
            secret = self.session_secret.reveal()
            if not secret:
                problems.append("Shared mode requires SESSION_SECRET.")
            elif (len(secret) < MIN_SESSION_SECRET_LENGTH or len(set(secret)) < 8
                  or secret.lower() in WEAK_SESSION_SECRETS):
                problems.append(f"SESSION_SECRET must be a random value of at least "
                                f"{MIN_SESSION_SECRET_LENGTH} characters in shared mode.")
        elif self.auth_mode == "oidc":
            problems.append("AUTH_MODE=oidc is only supported with APP_ENV=shared.")
        if self.trusted_proxy_ips and self.app_env != "shared":
            problems.append("TRUSTED_PROXY_IPS is only supported with APP_ENV=shared.")
        return problems

    def require_runtime_ready(self) -> None:
        problems = self.runtime_problems()
        if problems:
            raise SettingsError(" ".join(problems))


def is_https_endpoint(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        return False
    return bool(parsed.scheme == "https" and parsed.hostname and parsed.username is None
                and not parsed.query and not parsed.fragment and "\\" not in value
                and not any(char.isspace() for char in value))


def is_loopback_http_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    return (parsed.scheme == "http" and parsed.hostname in LOOPBACK_HOSTS
            and parsed.username is None and parsed.password is None and port != 0
            and re.fullmatch(r"http://(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?(?:/[\w.-]+)*/?",
                             value, re.ASCII | re.IGNORECASE) is not None
            and not {".", ".."}.intersection(parsed.path.split("/")))


def clear_libpq_environment(env: MutableMapping[str, str]) -> None:
    """Isolate disposable CLI runs from libpq routing and connection defaults."""
    for name in list(env):
        if name.upper().startswith("PG"):
            del env[name]


def database_target(url: Secret) -> str:
    """Classify a database URL without revealing it: unset, loopback, remote or invalid."""
    from psycopg import ProgrammingError
    from psycopg.conninfo import conninfo_to_dict

    value = url.reveal()
    if not value:
        return "unset"
    if not value.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        return "invalid"
    try:
        # Use the probe driver's parser. URL authority alone misses query hosts
        # and alternate targets in multi-host connection strings.
        options = conninfo_to_dict(value.replace("postgresql+psycopg://", "postgresql://", 1))
    except (ValueError, ProgrammingError):
        return "invalid"
    if (options.get("service") or options.get("hostaddr")
            or os.environ.get("PGSERVICE") or os.environ.get("PGHOSTADDR")):
        # These can redirect even an explicit loopback host. Require opt-in.
        return "remote"
    host = str(options.get("host") or os.environ.get("PGHOST") or "")
    if not host or host.lower() in LOOPBACK_HOSTS:
        return "loopback"
    if "," in host:
        return "remote"
    try:
        return "loopback" if ipaddress.ip_address(host).is_loopback else "remote"
    except ValueError:
        return "remote"


def _parse_bool(name: str, value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in ("1", "true", "yes", "on"):
        return True
    if lowered in ("0", "false", "no", "off", ""):
        return False
    raise SettingsError(f"{name} must be true or false.")


def _choice(name: str, value: str, choices: tuple[str, ...]) -> str:
    if value not in choices:
        raise SettingsError(f"{name} must be one of: {', '.join(choices)}.")
    return value


def read_raw(environ: Mapping[str, str] | None = None, dotenv_path: Path | None = DEFAULT_DOTENV,
             ) -> tuple[dict[str, str], frozenset[str]]:
    """Merge .env and process values for known settings; the process environment wins."""
    environ = os.environ if environ is None else environ
    file_values: dict[str, str | None] = {}
    # dotenv_values does not itself honor the offline test runner's load_dotenv switch.
    if environ.get("PYTHON_DOTENV_DISABLED") != "1" and dotenv_path is not None and dotenv_path.is_file():
        file_values = dotenv_values(dotenv_path)
    raw: dict[str, str] = {}
    explicit: set[str] = set()
    for name in SETTING_NAMES:
        if name in environ:
            value = environ[name]
        elif file_values.get(name) is not None:
            value = file_values[name] or ""
        else:
            raw[name] = DEFAULTS.get(name, "")
            continue
        value = value.strip()
        if value:
            explicit.add(name)
            raw[name] = value
        else:
            raw[name] = DEFAULTS.get(name, "")
    return raw, frozenset(explicit)


def _trusted_proxy_ips(value: str) -> tuple[str, ...]:
    if not value:
        return ()
    try:
        addresses = [ipaddress.ip_address(part.strip()) for part in value.split(",")]
        if "%" in value or any(ip.is_unspecified or ip.is_multicast for ip in addresses):
            raise ValueError
    except ValueError:
        raise SettingsError("TRUSTED_PROXY_IPS requires comma-separated individual proxy IP addresses.") from None
    return tuple(str(ip) for ip in addresses)


def load_settings(environ: Mapping[str, str] | None = None,
                  dotenv_path: Path | None = DEFAULT_DOTENV) -> Settings:
    raw, explicit = read_raw(environ, dotenv_path)
    max_tokens = raw["SMALL_MODEL_MAX_TOKENS"]
    if not (max_tokens.isascii() and max_tokens.isdecimal()) or len(max_tokens) > 6 or int(max_tokens) < 1:
        raise SettingsError("SMALL_MODEL_MAX_TOKENS must be a positive integer.")

    def limit(name: str, maximum: int = 999999) -> int:
        value = raw[name]
        if not (value.isascii() and value.isdecimal() and len(value) <= 6 and 0 < int(value) <= maximum):
            raise SettingsError(f"{name} must be an integer between 1 and {maximum}.")
        return int(value)

    return Settings(
        run_actor_limit=limit("RUN_ACTOR_LIMIT"),
        run_workspace_limit=limit("RUN_WORKSPACE_LIMIT"),
        hosted_daily_call_limit=limit("HOSTED_DAILY_CALL_LIMIT", 1000),
        local_run_seconds=limit("LOCAL_RUN_SECONDS", 600),
        hosted_run_seconds=limit("HOSTED_RUN_SECONDS", 600),
        app_env=_choice("APP_ENV", raw["APP_ENV"], APP_ENVS),
        auth_mode=_choice("AUTH_MODE", raw["AUTH_MODE"], AUTH_MODES),
        trusted_proxy_ips=_trusted_proxy_ips(raw["TRUSTED_PROXY_IPS"]),
        model_provider=_choice("MODEL_PROVIDER", raw["MODEL_PROVIDER"], MODEL_PROVIDERS),
        allow_hosted_calls=_parse_bool("ALLOW_HOSTED_CALLS", raw["ALLOW_HOSTED_CALLS"]),
        database_url=Secret(raw["DATABASE_URL"]),
        test_database_url=Secret(raw["TEST_DATABASE_URL"]),
        openai_api_key=Secret(raw["OPENAI_API_KEY"]),
        openai_model=raw["OPENAI_MODEL"],
        small_model_base_url=raw["SMALL_MODEL_BASE_URL"],
        small_model=raw["SMALL_MODEL"],
        small_model_revision=raw["SMALL_MODEL_REVISION"],
        small_model_max_tokens=int(max_tokens),
        oidc_issuer=raw["OIDC_ISSUER"],
        oidc_client_id=raw["OIDC_CLIENT_ID"],
        oidc_client_secret=Secret(raw["OIDC_CLIENT_SECRET"]),
        oidc_redirect_uri=raw["OIDC_REDIRECT_URI"],
        session_secret=Secret(raw["SESSION_SECRET"]),
        explicitly_set=explicit,
    )
