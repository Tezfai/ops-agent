from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url

from ops_agent.settings import load_settings

CONNECT_TIMEOUT_SECONDS = 5


def create_database_engine(url: str | None = None) -> Engine:
    value = url or load_settings().database_url.reveal()
    if not value:
        raise RuntimeError("DATABASE_URL is not configured.")
    try:
        parsed = make_url(value)
        if parsed.drivername not in ("postgres", "postgresql", "postgresql+psycopg"):
            raise ValueError("Unsupported database driver.")
        engine = create_engine(parsed.set(drivername="postgresql+psycopg"), hide_parameters=True,
                               pool_pre_ping=True, connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS})
    except Exception:
        raise RuntimeError("Invalid database configuration; check DATABASE_URL.") from None

    @event.listens_for(engine, "connect")
    def set_search_path(dbapi_connection, connection_record):
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SET search_path TO public")
        dbapi_connection.commit()

    return engine
