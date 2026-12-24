"""Safe development selection for a disposable local PostgreSQL database."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from ops_agent.settings import clear_libpq_environment

TESTS: tuple[str, ...] = (
    "tests/test_health.py", "tests/test_settings.py", "tests/test_agent.py",
    "tests/test_local_model.py", "tests/test_integration.py",
    "tests/test_sft_dataset.py", "tests/test_sft_v11.py", "tests/test_evaluations.py",
    "tests/test_operations.py", "tests/test_live_benchmark.py",
)


class RequiredTests:
    def __init__(self):
        self.skipped = False
        self.deselected = False
        self.collected: set[str] = set()
        self.passed: set[str] = set()

    def pytest_deselected(self, items):
        if items:
            self.deselected = True

    def pytest_collection_finish(self, session):
        self.collected = {item.nodeid for item in session.items}

    def pytest_runtest_logreport(self, report):
        if report.skipped:
            self.skipped = True
        if report.when == "call" and report.passed:
            self.passed.add(report.nodeid)

    def pytest_collectreport(self, report):
        if report.skipped:
            self.skipped = True


def run_required_tests() -> int:
    if os.environ.get("PYTEST_ADDOPTS", "").strip():
        raise SystemExit("Unset PYTEST_ADDOPTS before verification; partial selections are not allowed.")
    required = RequiredTests()
    result = pytest.main(["-q", "-rs", "--tb=short", "-p", "no:cacheprovider", *TESTS], plugins=[required])
    if result:
        return int(result)
    if required.skipped or required.deselected:
        raise SystemExit("Required tests were skipped or deselected.")
    missing = set(TESTS) - {node.split("::", 1)[0] for node in required.passed}
    if missing:
        raise SystemExit("No passing tests in required modules: " + ", ".join(sorted(missing)))
    if required.collected != required.passed:
        raise SystemExit("Not every collected test ran and passed.")
    return 0


def main():
    os.chdir(Path(__file__).resolve().parents[1])
    value = os.environ.get("TEST_DATABASE_URL", "")
    try:
        db = make_url(value)
        safe = (db.get_backend_name() == "postgresql" and db.host == "127.0.0.1"
                and db.database == "ops_agent_test" and not db.query)
    except Exception:
        safe = False
    if not safe or os.environ.get("OPS_AGENT_TEST_USE_DEV_DATABASE") != "1":
        raise SystemExit("Requires explicit opt-in and a disposable loopback ops_agent_test database.")
    clear_libpq_environment(os.environ)
    os.environ.update(DATABASE_URL=value, APP_ENV="test", AUTH_MODE="local_demo",
                      MODEL_PROVIDER="mock", ALLOW_HOSTED_CALLS="false", PYTHON_DOTENV_DISABLED="1")
    lint = subprocess.run([sys.executable, "-m", "ruff", "check", "--no-cache", "--select", "E9,F",
                           "ops_agent", "alembic", "scripts", "tests/conftest.py", *TESTS])
    if lint.returncode:
        return lint.returncode
    result = run_required_tests()
    if result:
        return result
    for options in ([], ["--agent", "mock"]):
        subprocess.run([sys.executable, "scripts/run_scenarios.py", *options], check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
