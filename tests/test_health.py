import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from ops_agent.main import app, migration_heads

CANARY = "postgresql://user:canary-password@db.example/ops"


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value


class FakeSession:
    def __init__(self, results, fail=False):
        self.results = list(results)
        self.fail = fail
        self.statements = []

    def __enter__(self):
        if self.fail:
            raise OperationalError("SELECT 1", {}, Exception(CANARY))
        return self

    def __exit__(self, *exc):
        return False

    def begin(self):
        return self

    def execute(self, statement):
        self.statements.append(str(statement))
        return FakeResult(self.results.pop(0))


@pytest.fixture
def client_with(request):
    def make(session):
        app.state.session_factory = lambda: session
        client = TestClient(app)
        request.addfinalizer(lambda: delattr(app.state, "session_factory"))
        return client
    return make


def test_liveness_does_not_touch_database(client_with):
    session = FakeSession([], fail=True)
    response = client_with(session).get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "live"}


def test_readiness_reports_database_unavailable_without_details(client_with):
    response = client_with(FakeSession([], fail=True)).get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "reason": "database_unavailable"}
    assert "canary" not in response.text


@pytest.mark.parametrize("results", [
    [None, False],                # alembic_version table missing (never migrated)
    [None, True, "0000_unknown"],  # revision is not the current head
    [None, True, None],           # table present but empty
])
def test_readiness_requires_schema_at_head(client_with, results):
    response = client_with(FakeSession(results)).get("/health/ready")
    assert response.status_code == 503
    assert response.json()["reason"] == "schema_not_at_head"


def test_readiness_at_head_uses_statement_timeout(client_with):
    head = next(iter(migration_heads()))
    session = FakeSession([None, True, head])
    response = client_with(session).get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "schema_revision": head}
    assert "statement_timeout" in session.statements[0]
