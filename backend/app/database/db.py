"""Database plumbing.

Local event mode runs on SQLite so the whole system works on a laptop
with no network. Set DATABASE_URL to a Supabase PostgreSQL connection
string and the same models run there unchanged.
"""
from __future__ import annotations

import re

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings

# PostgreSQL schema isolation (DB_SCHEMA, e.g. "staging").
#
# Two mechanisms, deliberately redundant, both pointed at the same
# schema:
#   1. SQLAlchemy schema_translate_map {None: schema} — rewrites
#      every ORM/Core table reference AND create_all DDL, so all
#      ORM reads/writes and table creation land in the schema.
#      Foreign keys ("patients.id", unqualified) resolve inside it.
#   2. SET search_path on every new PostgreSQL connection — the
#      raw-SQL fast paths in services/snapshots.py use unqualified
#      table names inside text() (translation does not rewrite
#      text()), and resolve through the session search_path.
# The schema name is interpolated into two statements, so it is
# validated against a strict identifier pattern first — anything
# else fails engine creation loudly. A schema that cannot be
# created/verified fails init_db loudly. There is NO silent
# fallback to "public": isolation either holds or the process
# refuses to start.
_SCHEMA_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def _validate_schema(name: str | None) -> str | None:
    if name is None:
        return None
    if not _SCHEMA_RE.match(name):
        raise ValueError(
            f"DB_SCHEMA {name!r} is not a safe PostgreSQL "
            "identifier (lowercase letters, digits, underscores; "
            "must start with a letter or underscore; max 63 chars)."
        )
    return name


def effective_schema() -> str | None:
    """The validated configured schema, or None (default public)."""
    return _validate_schema(settings.db_schema)


def schema_translate_map() -> dict | None:
    schema = effective_schema()
    return {None: schema} if schema else None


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
    exec_options = {}
    schema = effective_schema()
    if url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
        if schema:
            import logging
            logging.getLogger("sepsis.db").warning(
                "DB_SCHEMA=%s is set but ignored for SQLite "
                "(PostgreSQL schema isolation only).", schema)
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
        if schema:
            exec_options = {
                "execution_options": {
                    "schema_translate_map": {None: schema}}}
    eng = create_engine(url, connect_args=connect_args, pool_pre_ping=True,
                        **pool_kwargs, **exec_options)
    if schema and url.startswith("postgresql"):
        # Raw-SQL paths resolve unqualified table names through the
        # session search_path. NullPool means every checkout is a
        # fresh DBAPI connection, so this fires per connection. The
        # path names ONLY the isolated schema: a reference to a
        # table outside it errors loudly instead of silently
        # reading or writing "public".
        @event.listens_for(eng, "connect")
        def _pg_search_path(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute(f'SET search_path TO "{schema}"')
            cur.close()
    # Phase 4 Stage 3A: opt-in perf diagnostics. Handlers check a per-thread
    # flag, so overhead when disabled is a dict lookup per statement.
    from app.services import perf_diagnostics
    perf_diagnostics.register_listeners(eng)
    if url.startswith("sqlite"):
        # NOTE: `event` comes from the module-level import. A local
        # `from sqlalchemy import event` here would make `event` a
        # function-local name for ALL of _make_engine (Python scoping
        # is static), and the PostgreSQL search_path listener above —
        # which runs before this block — would crash with
        # UnboundLocalError. That bug shipped in 19370ae3 and broke
        # the first DB_SCHEMA deployment; regression-tested in
        # tests/test_db_schema.py.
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

    schema = effective_schema()
    if schema and engine.dialect.name == "postgresql":
        # Create the isolated schema if absent (the connecting role
        # owns the database, so no separate grant is needed), let
        # create_all build the tables INSIDE it (translate map),
        # then verify they are really there. Any failure raises —
        # the process must never start against "public" believing
        # it is isolated.
        with engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        Base.metadata.create_all(bind=engine)
        expected = set(Base.metadata.tables)
        with engine.connect() as conn:
            present = set(conn.execute(text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = :s"), {"s": schema}).scalars())
        missing = expected - present
        if missing:
            raise RuntimeError(
                f"DB_SCHEMA={schema}: tables missing after "
                f"create_all: {sorted(missing)}. Refusing to start "
                "— schema isolation could not be verified.")
        return
    Base.metadata.create_all(bind=engine)


def get_session():
    """FastAPI dependency: one session per request."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
