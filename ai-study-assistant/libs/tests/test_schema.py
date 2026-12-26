"""Migration files are the single source of DDL (asa_common/schema.py): they must split cleanly and be re-runnable."""
import re
from pathlib import Path

import pytest

from asa_common import schema

SERVICES = Path(__file__).resolve().parents[2] / "services"
MIGRATIONS = sorted(SERVICES.glob("*/migrations"))


def test_split_sql_handles_comments_strings_and_dollar_quotes():
    sql = """
    -- a comment; with a semicolon
    CREATE TABLE t (a TEXT DEFAULT 'x;y', b TEXT DEFAULT 'it''s');  /* block; comment */
    DO $$ BEGIN IF true THEN RAISE NOTICE 'a;b'; END IF; END $$;
    DO $body$ BEGIN PERFORM 1; END $body$;
    SELECT "weird;name" FROM t
    """
    stmts = schema.split_sql(sql)
    assert len(stmts) == 4
    assert stmts[0].startswith("CREATE TABLE t") and "'x;y'" in stmts[0] and "'it''s'" in stmts[0]
    assert stmts[1].startswith("DO $$") and stmts[1].endswith("END $$")
    assert stmts[2].startswith("DO $body$") and stmts[2].endswith("END $body$")
    assert stmts[3] == 'SELECT "weird;name" FROM t'
    assert not any("comment" in s for s in stmts)


def test_split_sql_ignores_trailing_comment_and_blank_input():
    assert schema.split_sql("") == []
    assert schema.split_sql("-- only a comment\n") == []
    assert schema.split_sql("SELECT 1; -- done") == ["SELECT 1"]


def test_every_service_with_a_database_is_covered():
    assert {p.parent.name for p in MIGRATIONS} == {"document_index", "identity", "learning", "practice", "study"}


@pytest.mark.parametrize("folder", MIGRATIONS, ids=lambda p: p.parent.name)
def test_migrations_can_run_at_every_start(folder):
    """A service applies its files at each start: nothing may fail or wipe data the second time."""
    names = [p.name for p in schema.migration_files(folder)]
    assert names[0] == "001_init.sql" and all(re.match(r"^\d{3}_[a-z0-9_]+\.sql$", n) for n in names)
    dropped = ""
    for _, stmt in schema.migration_statements(folder):
        head = " ".join(stmt.split()).upper()
        assert head.startswith(("CREATE TABLE", "CREATE INDEX", "CREATE UNIQUE INDEX", "ALTER TABLE")), stmt[:80]
        again = dropped and head.startswith(f"ALTER TABLE USERS ADD CONSTRAINT {dropped} ")    # just dropped: re-added
        assert "IF NOT EXISTS" in head or "IF EXISTS" in head or again, stmt
        dropped = head.partition("DROP CONSTRAINT IF EXISTS ")[2]
        # Statements go through sqlalchemy.text(): a ':name' would be taken as a bind parameter.
        assert not re.search(r"(?<!:):[A-Za-z_]", stmt), stmt
