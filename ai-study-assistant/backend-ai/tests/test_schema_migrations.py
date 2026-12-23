"""Migration files are the single source of DDL (app/core/schema.py): they must split cleanly and stay re-runnable."""
import re

import pytest

from app.core import schema
from app.models.models import Base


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


def test_migration_files_are_ordered_and_start_with_base():
    names = [p.name for p in schema.migration_files()]
    assert names == sorted(names)
    assert names[0] == "000_base.sql"
    assert "007_family.sql" in names
    assert all(re.match(r"^\d{3}_[a-z0-9_]+\.sql$", n) for n in names), names


@pytest.fixture(scope="module")
def statements():
    return [stmt for _, stmt in schema.migration_statements()]


def test_every_statement_is_rerunnable(statements):
    """The backend re-applies every file at each start: nothing may fail or wipe data the second time."""
    for stmt in statements:
        head = " ".join(stmt.split()).upper()
        if head.startswith("DO "):
            continue  # guarded procedural block (checked separately below)
        if head.startswith("CREATE TABLE") or head.startswith(("CREATE INDEX", "CREATE UNIQUE INDEX")):
            assert "IF NOT EXISTS" in head, stmt
        elif head.startswith("ALTER TABLE"):
            assert "IF NOT EXISTS" in head or "IF EXISTS" in head, stmt
        elif head.startswith("DROP"):
            pytest.fail(f"Unconditional DROP would run at every start-up: {stmt}")
        else:
            pytest.fail(f"Unexpected statement kind in a migration: {stmt[:80]}")


def test_only_guarded_drop_is_the_legacy_password_reset_table(statements):
    do_blocks = [s for s in statements if s.upper().startswith("DO ")]
    assert len(do_blocks) == 1
    assert "password_reset_tokens" in do_blocks[0] and "< 8" in do_blocks[0]


def test_no_bind_parameter_lookalikes(statements):
    """Statements go through sqlalchemy.text(): a ':name' would be taken as a bind parameter."""
    for stmt in statements:
        assert not re.search(r"(?<!:):[A-Za-z_]", stmt), stmt


def test_migrations_create_every_model_table_and_column(statements):
    """Every table/column the SQLAlchemy models use is created or added by some migration."""
    ddl = "\n".join(statements).lower()
    for table in Base.metadata.sorted_tables:
        assert re.search(rf"create table if not exists {table.name}\b", ddl), f"no migration creates {table.name}"
        for column in table.columns:
            assert re.search(rf"\b{column.name}\b", ddl), f"no migration defines {table.name}.{column.name}"


def test_phone_is_not_unique_anywhere(statements):
    ddl = " ".join(" ".join(statements).split()).lower()
    assert "phone varchar(30) unique" not in ddl
    assert "drop constraint if exists users_phone_key" in ddl
