"""Database engine/session management. Run `python -m backend.database` to initialise."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from config.logging_config import get_logger
from config.settings import get_settings

log = get_logger(__name__)


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal = None


def get_engine(url: str | None = None):
    global _engine, _SessionLocal
    if url is not None:  # explicit override (tests) -> fresh engine
        return _build_engine(url)
    if _engine is None:
        _engine = _build_engine(get_settings().database_url)
        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def _build_engine(url: str):
    kwargs = {"future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):  # enforce foreign keys in SQLite
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    return engine


def make_session_factory(url: str):
    return sessionmaker(bind=_build_engine(url), expire_on_commit=False)


def init_db(url: str | None = None) -> None:
    from backend import models  # noqa: F401  (register models)
    engine = get_engine(url)
    Base.metadata.create_all(engine)
    log.info("Database initialised")


@contextmanager
def session_scope(session_factory=None) -> Iterator[Session]:
    """Transactional scope: commit on success, rollback on error."""
    if session_factory is None:
        get_engine()
        session_factory = _SessionLocal
    session: Session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    except BaseException:
        # Control-flow exits (e.g. Streamlit's st.rerun()/st.stop()) are not errors: keep the work already done.
        session.commit()
        raise
    finally:
        session.close()


def check_connection() -> tuple[bool, str]:
    try:
        from sqlalchemy import text
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "Database connection OK"
    except Exception as exc:  # noqa: BLE001
        log.error("DB connection failed: %s", exc)
        return False, "Could not connect to the database. Check DATABASE_URL."


if __name__ == "__main__":
    init_db()
    ok, msg = check_connection()
    print(msg)
