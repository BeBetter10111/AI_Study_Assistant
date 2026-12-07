"""Bring the Postgres schema up to date at backend start-up by applying ``scripts/migrations/*.sql``.

Single source of DDL: the migration files. The same files, in file-name order, also initialise an empty Postgres
volume (docker-compose mounts the directory into ``/docker-entrypoint-initdb.d``) and can be run by hand when
``AUTO_MIGRATE_SCHEMA=false``. This module holds no table definitions of its own.

Why it runs at every start: an existing database does not get new columns/tables by itself; without them EVERY
``users`` query fails with ``UndefinedColumnError`` -> HTTP 500 on sign-up and login. Every statement in the
migration files is idempotent (``IF NOT EXISTS`` / ``IF EXISTS``) and never deletes user data, so running them
repeatedly is safe. Each statement runs on its own: one failing statement is logged and does not block the rest.
"""
import logging
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)

_LOCK_KEY = 727_274_001  # Advisory lock: prevent multiple backend instances from running this concurrently at startup.

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "scripts" / "migrations"


def split_sql(sql: str) -> list[str]:
    """Split a SQL script into statements on top-level ``;``, dropping comments.

    Understands single-quoted strings (``''`` escape), double-quoted identifiers, ``--`` and ``/* */`` comments and
    dollar-quoted bodies (``$$ ... $$`` / ``$tag$ ... $tag$``, used by ``DO`` blocks), so a ``;`` inside any of
    them does not end the statement.
    """
    statements: list[str] = []
    buf: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "-" and sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end == -1 else end  # keep the newline as whitespace
            continue
        if ch == "/" and sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            i = n if end == -1 else end + 2
            buf.append(" ")
            continue
        if ch in ("'", '"'):
            j = i + 1
            while j < n:
                if sql[j] == ch:
                    if j + 1 < n and sql[j + 1] == ch:  # doubled quote = escaped quote
                        j += 2
                        continue
                    break
                j += 1
            buf.append(sql[i:j + 1])
            i = j + 1
            continue
        if ch == "$":
            j = i + 1
            while j < n and (sql[j].isalnum() or sql[j] == "_"):
                j += 1
            if j < n and sql[j] == "$" and not sql[i + 1:j][:1].isdigit():
                tag = sql[i:j + 1]
                end = sql.find(tag, j + 1)
                end = n if end == -1 else end + len(tag)
                buf.append(sql[i:end])
                i = end
                continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    stmt = "".join(buf).strip()
    if stmt:
        statements.append(stmt)
    return statements


def migration_files(directory: Path = MIGRATIONS_DIR) -> list[Path]:
    """All migration files, in the order they must run (file name)."""
    return sorted(directory.glob("*.sql"), key=lambda p: p.name)


def migration_statements(directory: Path = MIGRATIONS_DIR) -> list[tuple[str, str]]:
    """``(file name, statement)`` for every statement of every migration file, in order."""
    files = migration_files(directory)
    if not files:
        logger.error("No migration files found in %s — the schema cannot be upgraded.", directory)
    out: list[tuple[str, str]] = []
    for path in files:
        out += [(path.name, stmt) for stmt in split_sql(path.read_text(encoding="utf-8"))]
    return out


async def _snapshot(conn) -> dict[str, set[str]]:
    def read(sync_conn):
        insp = inspect(sync_conn)
        return {t: {c["name"] for c in insp.get_columns(t)} for t in insp.get_table_names()}

    return await conn.run_sync(read)


async def _run(conn, sql: str, what: str) -> bool:
    """Each statement runs independently: a failing one only logs a warning and does not block the rest."""
    try:
        await conn.execute(text(sql))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Schema upgrade: %s failed: %s", what, str(exc).splitlines()[0])
        return False


async def ensure_schema(engine: AsyncEngine) -> list[str]:
    """Bring the database to the schema the code expects. Returns the list of changes that were applied."""
    if engine.dialect.name != "postgresql":
        return []

    statements = migration_statements()
    async with engine.connect() as raw:
        conn = await raw.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _LOCK_KEY})
        try:
            before = await _snapshot(conn)
            failed = 0
            for name, stmt in statements:
                ok = await _run(conn, stmt, f"{name}: {' '.join(stmt.split())[:80]}")
                failed += not ok
            after = await _snapshot(conn)
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK_KEY})

    if failed:
        logger.warning("Schema upgrade: %d of %d statement(s) failed (see warnings above).", failed, len(statements))
    changes = [f"created table {t}" for t in sorted(after.keys() - before.keys())]
    changes += [
        f"added column {t}.{c}"
        for t in sorted(after)
        if t in before
        for c in sorted(after[t] - before[t])
    ]
    if changes:
        logger.warning("Database schema was out of date and has been upgraded: %s", "; ".join(changes))
    return changes
