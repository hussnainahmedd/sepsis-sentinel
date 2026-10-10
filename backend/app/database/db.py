"""Database plumbing.

Local event mode runs on SQLite so the whole system works on a laptop
with no network. Set DATABASE_URL to a Supabase PostgreSQL connection
string and the same models run there unchanged.
"""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings


def _make_engine():
    url = settings.database_url
    # Supabase (and Heroku-style) URLs arrive as postgresql:// — route them
    # through the psycopg v3 driver explicitly so SQLAlchemy never falls
    # back to a driver that is not installed.
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    elif url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    connect_args = {}
    pool_kwargs = {}
    if url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    elif url.startswith("postgresql"):
        # Supabase's transaction pooler (PgBouncer transaction mode)
        # cannot support psycopg prepared statements: pooled backends
        # get reused across clients and raise DuplicatePreparedStatement
        # ("prepared statement \"_pg3_1\" already exists"), which was
        # killing clinical passes on the hosted deployment. Disable
        # statement preparation and let the pooler own pooling.
        connect_args = {"prepare_threshold": None}
        from sqlalchemy.pool import NullPool

        pool_kwargs = {"poolclass": NullPool}
    eng = create_engine(url, connect_args=connect_args, pool_pre_ping=True,
                        **pool_kwargs)
    # Phase 4 Stage 3A: opt-in perf diagnostics. Handlers check a per-thread
    # flag, so overhead when disabled is a dict lookup per statement.
    from app.services import perf_diagnostics
    perf_diagnostics.register_listeners(eng)
    if url.startswith("sqlite"):
        from sqlalchemy import event

        @event.listens_for(eng, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()
    return eng


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from app.models import tables  # noqa: F401  (registers models)

    Base.metadata.create_all(bind=engine)


def get_session():
    """FastAPI dependency: one session per request."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
