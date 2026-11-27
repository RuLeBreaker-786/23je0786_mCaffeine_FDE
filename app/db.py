"""Database engine, sessions and schema setup."""
import logging
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

log = logging.getLogger("app.db")


class Base(DeclarativeBase):
    pass


def _make_engine(url: str):
    if url.startswith("sqlite"):
        from pathlib import Path

        path = url.split("sqlite:///", 1)[-1]
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        eng = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(eng, "connect")
        def _fk_on(dbapi_conn, _):  # SQLite ignores foreign keys unless asked
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

        return eng
    # pool_pre_ping: survive Neon/Supabase dropping idle connections.
    # prepare_threshold=None: safe behind PgBouncer-style poolers (Supabase pooler).
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        pool_recycle=300,
        connect_args={"prepare_threshold": None, "connect_timeout": 10},
    )


engine = _make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Postgres only: make the action history append-only in the database itself,
# so even a bug in the API (or someone with a SQL console using the app role)
# cannot rewrite who approved what.
_PG_APPEND_ONLY = """
CREATE OR REPLACE FUNCTION po_actions_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'po_actions is append-only';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS po_actions_no_update ON po_actions;
CREATE TRIGGER po_actions_no_update BEFORE UPDATE OR DELETE ON po_actions
  FOR EACH ROW EXECUTE FUNCTION po_actions_append_only();
"""


def init_db() -> None:
    from app import models  # noqa: F401  (registers tables)

    Base.metadata.create_all(engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text(_PG_APPEND_ONLY))
    log.info("database schema ready (%s)", engine.dialect.name)
