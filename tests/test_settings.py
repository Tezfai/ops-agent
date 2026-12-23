import sys

import httpx
import pytest

from ops_agent.doctor import DatabaseProbe, build_report
from ops_agent.settings import Secret, SettingsError, database_target, load_settings

CANARY = "canary-SECRET-value-7f3a"
STRONG_SECRET = "s" * 8 + "-0123456789abcdef0123456789abcdef"


def settings(**values):
    return load_settings(environ=values, dotenv_path=None)


def no_database(url):
    pytest.fail("Doctor must not connect to this database by default.")


def report_text(config, **kwargs):
    kwargs.setdefault("database_probe", no_database)
    kwargs.setdefault("http_client", httpx.Client(transport=httpx.MockTransport(
        lambda request: pytest.fail("Unexpected network request."))))
    report = build_report(config, **kwargs)
    return "\n".join(report.lines), report


def test_defaults_need_no_credentials():
    config = settings()
    assert (config.app_env, config.auth_mode, config.model_provider) == ("local", "local_demo", "mock")
    assert config.allow_hosted_calls is False
    assert config.require_selected_provider().available
    assert config.runtime_problems() == []
    assert config.trusted_proxy_ips == ()


@pytest.mark.parametrize("peer", ["*", "0.0.0.0", "::", "10.0.0.0/8", "localhost", "192.0.2.1,",
                                  "fe80::1%eth0", CANARY])
def test_proxy_requires_exact_addresses(peer):
    with pytest.raises(SettingsError, match="TRUSTED_PROXY_IPS") as exc:
        settings(TRUSTED_PROXY_IPS=peer)
    assert CANARY not in str(exc.value)


def test_trusted_peers_are_normalized_and_shared_only():
    config = settings(TRUSTED_PROXY_IPS="192.0.2.8, 2001:db8:0::1")
    assert config.trusted_proxy_ips == ("192.0.2.8", "2001:db8::1")
    with pytest.raises(SettingsError, match="TRUSTED_PROXY_IPS"):
        config.require_runtime_ready()


def test_process_environment_overrides_dotenv(tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("OPENAI_MODEL=from-file\nSMALL_MODEL=file-model\n", encoding="utf-8")
    config = load_settings(environ={"OPENAI_MODEL": "from-process"}, dotenv_path=dotenv)
    assert config.openai_model == "from-process"
    assert config.small_model == "file-model"


def test_verification_does_not_read_project_dotenv(tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text("OPENAI_MODEL=from-file\n", encoding="utf-8")
    monkeypatch.setattr("ops_agent.settings.dotenv_values", lambda path: pytest.fail("read dotenv"))
    assert load_settings(environ={"PYTHON_DOTENV_DISABLED": "1"}, dotenv_path=dotenv).openai_model != "from-file"


def test_secrets_are_hidden_in_repr_and_errors():
    config = settings(OPENAI_API_KEY=CANARY, DATABASE_URL=f"postgresql://u:{CANARY}@127.0.0.1/db",
                      SESSION_SECRET=CANARY)
    assert CANARY not in repr(config)
    assert config.openai_api_key.reveal() == CANARY
    with pytest.raises(SettingsError) as error:
        settings(MODEL_PROVIDER=CANARY)
    assert CANARY not in str(error.value)
    assert "MODEL_PROVIDER" in str(error.value)


@pytest.mark.parametrize("values,missing", [
    ({"MODEL_PROVIDER": "openai"}, {"ALLOW_HOSTED_CALLS", "OPENAI_API_KEY"}),
    ({"MODEL_PROVIDER": "openai", "OPENAI_API_KEY": CANARY}, {"ALLOW_HOSTED_CALLS"}),
    ({"MODEL_PROVIDER": "openai", "ALLOW_HOSTED_CALLS": "true"}, {"OPENAI_API_KEY"}),
    ({"MODEL_PROVIDER": "local"}, {"SMALL_MODEL_REVISION"}),
    ({"MODEL_PROVIDER": "local", "SMALL_MODEL_REVISION": "r1", "SMALL_MODEL_BASE_URL": "http://10.0.0.5:11434/v1"},
     {"SMALL_MODEL_BASE_URL"}),
])
def test_unavailable_selected_provider_fails_without_fallback(values, missing):
    config = settings(**values)
    status = config.provider_status()
    assert not status.available
    assert set(status.missing) == missing
    with pytest.raises(SettingsError) as error:
        config.require_selected_provider()
    assert all(name in str(error.value) for name in missing)
    assert CANARY not in str(error.value)


def test_hosted_provider_requires_explicit_enablement_and_key():
    config = settings(MODEL_PROVIDER="openai", ALLOW_HOSTED_CALLS="true", OPENAI_API_KEY=CANARY)
    assert config.require_selected_provider().available


@pytest.mark.parametrize("endpoint", [
    "http://@localhost/v1", "http://localhost:0/v1", "http://localhost/v1/../api",
    "http://127.0.0.1/v1?key=secret", "http://localhost/v1#x", "http://localhost\\@example.invalid/v1",
    "http://localhost:8080/\nheader", "http://[::1]example.invalid/v1", "http://127.0.0.1/%2F%2Fevil",
])
def test_inference_endpoints_fail_closed(endpoint):
    config = settings(MODEL_PROVIDER="local", SMALL_MODEL_REVISION="test", SMALL_MODEL_BASE_URL=endpoint)
    with pytest.raises(SettingsError, match="SMALL_MODEL_BASE_URL"):
        config.require_selected_provider()


def test_provider_limits_identifiers_and_doctor_redaction():
    config = settings(MODEL_PROVIDER="local", SMALL_MODEL_REVISION="v1", SMALL_MODEL_BASE_URL="http://[::1]:8080/v1")
    assert config.require_selected_provider().available
    assert (config.hosted_daily_call_limit, config.local_run_seconds, config.hosted_run_seconds) == (10, 180, 90)
    for key, bad in (("HOSTED_DAILY_CALL_LIMIT", "1001"), ("LOCAL_RUN_SECONDS", "601"),
                     ("HOSTED_RUN_SECONDS", "0"), ("SMALL_MODEL_MAX_TOKENS", "9" * 5000)):
        with pytest.raises(SettingsError, match=key):
            settings(**{key: bad})
    for key, value in (("SMALL_MODEL", "x" * 51), ("SMALL_MODEL_REVISION", "v" * 129),
                       ("SMALL_MODEL_MAX_TOKENS", "4097")):
        config = settings(MODEL_PROVIDER="local", **{"SMALL_MODEL_REVISION": "v1", key: value})
        assert not config.provider_status().available
    config = settings(MODEL_PROVIDER="openai", ALLOW_HOSTED_CALLS="true", OPENAI_API_KEY=CANARY,
                      OPENAI_MODEL=CANARY, SMALL_MODEL_BASE_URL="http://localhost:8000/" + CANARY)
    assert not config.provider_status().available
    assert CANARY not in report_text(config)[0]


@pytest.mark.parametrize("values,expected", [
    ({}, "AUTH_MODE=oidc"),
    ({"AUTH_MODE": "oidc"}, "OIDC_ISSUER"),
    ({"AUTH_MODE": "oidc", "OIDC_ISSUER": "http://idp.example", "OIDC_CLIENT_ID": "c",
      "OIDC_CLIENT_SECRET": "x", "OIDC_REDIRECT_URI": "https://app.example/cb", "SESSION_SECRET": STRONG_SECRET},
     "https OIDC_ISSUER"),
    ({"AUTH_MODE": "oidc", "OIDC_ISSUER": "https://idp.example", "OIDC_CLIENT_ID": "c",
      "OIDC_CLIENT_SECRET": "x", "OIDC_REDIRECT_URI": "https://app.example/cb", "SESSION_SECRET": "changeme"},
     "SESSION_SECRET"),
])
def test_shared_mode_fails_closed(values, expected):
    config = settings(APP_ENV="shared", **values)
    with pytest.raises(SettingsError) as error:
        config.require_runtime_ready()
    assert expected in str(error.value)


def test_shared_mode_with_complete_identity_settings_is_accepted():
    config = settings(APP_ENV="shared", AUTH_MODE="oidc", OIDC_ISSUER="https://idp.example", OIDC_CLIENT_ID="c",
                      OIDC_CLIENT_SECRET="x", OIDC_REDIRECT_URI="https://app.example/auth/callback",
                      SESSION_SECRET=STRONG_SECRET)
    assert config.runtime_problems() == []


def test_oidc_outside_shared_mode_is_rejected():
    assert settings(AUTH_MODE="oidc").runtime_problems()


@pytest.mark.parametrize("url,target", [
    ("", "unset"),
    ("postgresql+psycopg://u:p@127.0.0.1:5432/db", "loopback"),
    ("postgresql://u:p@localhost/db", "loopback"),
    ("postgresql://u:p@[::1]/db", "loopback"),
    ("postgresql://127.0.0.1/db?sslmode=prefer", "loopback"),
    ("postgresql://127.0.0.1:5432,other.invalid/db", "remote"),
    ("postgresql://u:p@ep-example.neon.tech/db?sslmode=require", "remote"),
    ("mysql://u:p@127.0.0.1/db", "invalid"),
])
def test_database_target_classification(url, target):
    assert database_target(Secret(url)) == target


@pytest.mark.parametrize("query", [
    "host=other.invalid", "hostaddr=192.0.2.1", "service=fixture", "h%6Fst=other.invalid",
])
def test_doctor_skips_alternate_database_targets_by_default(query):
    for base in ("postgresql:///db", "postgresql+psycopg://127.0.0.1/db"):
        config = settings(DATABASE_URL=base + "?" + query)
        output, report = report_text(config)
        assert "DATABASE_URL target: remote" in output and "database connection" in report.unverified
        assert "other.invalid" not in output and "192.0.2.1" not in output


@pytest.mark.parametrize(("name", "value", "url"), [
    ("PGHOSTADDR", "192.0.2.1", "postgresql://127.0.0.1/db"),
    ("PGSERVICE", "fixture", "postgresql://127.0.0.1/db"),
    ("PGHOST", "other.invalid", "postgresql:///db"),
])
def test_doctor_requires_opt_in_for_inherited_database_routes(monkeypatch, name, value, url):
    monkeypatch.setenv(name, value)
    config = settings(DATABASE_URL=url)
    output, _ = report_text(config)
    assert "DATABASE_URL target: remote" in output and "not checked (remote" in output
    output, _ = report_text(config, connect_remote=True, database_probe=lambda _: DatabaseProbe(False, error="Fixture"))
    assert "connected: no (Fixture)" in output


def test_doctor_reports_presence_without_secrets_or_remote_connection():
    config = settings(DATABASE_URL=f"postgresql://u:{CANARY}@ep-example.neon.tech/db",
                      OPENAI_API_KEY=CANARY, SESSION_SECRET=CANARY)
    text, report = report_text(config)
    assert CANARY not in text
    assert "neon.tech" not in text
    assert "OPENAI_API_KEY           set (hidden)" in text
    assert "DATABASE_URL target: remote" in text
    assert "not checked (remote" in text
    assert "mock (selected): configured" in text
    assert "inference verified: yes" not in text
    assert report.blockers == []


def test_doctor_names_missing_settings_for_selected_provider():
    text, report = report_text(settings(MODEL_PROVIDER="openai", DATABASE_URL="postgresql://u:p@ep.example/db"))
    assert "Result: NOT READY" in text
    assert any("ALLOW_HOSTED_CALLS" in blocker and "OPENAI_API_KEY" in blocker for blocker in report.blockers)


def test_doctor_checks_loopback_database_schema_head():
    config = settings(DATABASE_URL="postgresql://u:p@127.0.0.1:5432/db")
    text, report = report_text(config, database_probe=lambda url: DatabaseProbe(True, None))
    assert "NOT AT HEAD" in text
    assert "Database schema is not at the migration head." in report.blockers
    text, report = report_text(config, database_probe=lambda url: DatabaseProbe(False, error="OperationalError"))
    assert "connected: no (OperationalError)" in text
    assert "u:p@" not in text


def test_doctor_local_model_is_connected_but_not_inference_verified():
    def handler(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen3:4b"}]})
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": "qwen3:4b", "digest": "359d7dd4bcda" + "0" * 52}]})

    config = settings(MODEL_PROVIDER="local", SMALL_MODEL_REVISION="359d7dd4bcda",
                      DATABASE_URL="postgresql://u:p@ep.example/db")
    text, report = report_text(config, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert "connection: connected; model listed" in text
    assert "ollama digest prefix: 359d7dd4bcda" in text
    assert "inference verified: no" in text
    assert report.blockers == []
    wrong = settings(MODEL_PROVIDER="local", SMALL_MODEL_REVISION="sha256:359d7dd4bcda" + "1" * 52,
                     DATABASE_URL="postgresql://u:p@ep.example/db")
    _, report = report_text(wrong, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert any("digest differs" in reason for reason in report.blockers)


def test_doctor_local_model_rejects_redirects():
    config = settings(MODEL_PROVIDER="local", SMALL_MODEL_REVISION="r", DATABASE_URL="postgresql://u:p@ep.example/db")
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(302, headers={"location": "http://203.0.113.9/v1/models"})))
    text, _ = report_text(config, http_client=client)
    assert "refused: server attempted a redirect" in text


@pytest.mark.parametrize("body", [{"data": None}, {"data": [{"id": [CANARY]}]}, {"data": {}}])
def test_doctor_rejects_malformed_model_list_without_printing_it(body):
    config = settings(MODEL_PROVIDER="local", SMALL_MODEL_REVISION="v1")
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))) as client:
        output, report = report_text(config, http_client=client)
    assert "unexpected body" in output and CANARY not in output
    assert "local model revision" in report.unverified


def test_doctor_treats_malformed_optional_tags_as_unverified():
    def handler(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen3:4b"}]})
        return httpx.Response(200, json={"models": None})

    config = settings(MODEL_PROVIDER="local", SMALL_MODEL_REVISION="v1")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        output, report = report_text(config, http_client=client)
    assert "model listed" in output and "ollama digest prefix" not in output
    assert "local model revision" in report.unverified


def test_reserved_benchmark_imports_are_blocked():
    blockers = [finder for finder in sys.meta_path if type(finder).__name__ == "ReservedImportBlocker"]
    assert blockers, "tests/conftest.py must install the reserved-import blocker"
    with pytest.raises(ImportError, match="reserved"):
        blockers[0].find_spec("benchmarks.any_module", None)
    with pytest.raises(ImportError, match="reserved"):
        blockers[0].find_spec("benchmarks", None)
    assert blockers[0].find_spec("benchmarks_unrelated", None) is None
    assert not any(name == "benchmarks" or name.startswith("benchmarks.") for name in sys.modules)


@pytest.mark.parametrize("mode", [
    "complete", "inherited", "deselected", "missing", "empty", "collection_skip", "runtime_skip",
])
def test_backend_verification_requires_complete_suite(tmp_path, monkeypatch, mode):
    from scripts import verify_backend

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    first_file, second_file = f"test_first_{mode}.py", f"test_second_{mode}.py"
    monkeypatch.setattr(verify_backend, "TESTS", (first_file, second_file))
    (tmp_path / first_file).write_text("def test_first(): pass\n")
    if mode == "missing":
        assert verify_backend.run_required_tests() == pytest.ExitCode.USAGE_ERROR
        return
    second = "def test_second(): pass\n"
    if mode == "inherited":
        monkeypatch.setenv("PYTEST_ADDOPTS", "-k first")
    elif mode == "deselected":
        (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = -k 'not excluded'\n")
        second += "def test_excluded(): pass\n"
    elif mode == "empty":
        second = ""
    elif mode == "collection_skip":
        second = "import pytest\npytest.skip('collection', allow_module_level=True)\n"
    elif mode == "runtime_skip":
        second += "import pytest\ndef test_skipped(): pytest.skip('runtime')\n"
    (tmp_path / second_file).write_text(second)
    if mode == "complete":
        assert verify_backend.run_required_tests() == 0
    else:
        with pytest.raises(SystemExit, match="PYTEST_ADDOPTS|skipped or deselected|No passing tests"):
            verify_backend.run_required_tests()


def test_run_limits_require_positive_integers():
    assert settings().run_actor_limit == 4 and settings().run_workspace_limit == 16
    assert settings(RUN_ACTOR_LIMIT="2").run_actor_limit == 2
    for key in ("RUN_ACTOR_LIMIT", "RUN_WORKSPACE_LIMIT"):
        for invalid in ("0", "-1", "1.5", CANARY, "9999999"):
            with pytest.raises(SettingsError, match=key) as exc:
                settings(**{key: invalid})
            assert CANARY not in str(exc.value)
