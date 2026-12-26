"""Copy the single database of the old backend into one database per service.

Started by run.sh, inside the study image. The old database is only read. Everything is copied and checked (rows,
checksums, references between services) before anything is committed; --dry-run does all of it and then rolls back.
"""
import argparse
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
from asa_common.index_contracts import Command, LibraryMetadata
from asa_common.schema import migration_statements
from psycopg2 import sql

SERVICES = Path(os.environ.get("SERVICES_DIR", "/services"))
# Parents before children.
TABLES = {
    "identity": ["users", "school_classes", "password_reset_tokens"],
    "study": ["documents", "document_index_outbox", "conversations", "chat_messages", "quiz_attempts", "user_rl_states",
              "exams", "exam_questions", "exam_attempts", "question_bank_items", "exam_papers"],
    "learning": ["kid_activity", "safety_alerts", "skill_attempts", "elo_ratings", "kid_rewards", "flashcards",
                 "drill_runs", "class_exams", "class_exam_attempts", "class_exam_papers", "class_exam_advice"],
    "practice": ["problems", "problem_tests", "submissions", "hint_requests", "user_problem_solves", "user_streaks",
                 "user_practice_levels", "user_badges", "problem_generation_jobs"],
    "index": ["kg_nodes", "kg_edges", "index_jobs"],
}
FOLDER = {"index": "document_index"}
MOVED_COLUMNS = {("users", "kid_stars")}      # -> learning.kid_profiles
# References that were foreign keys, or could be broken before: (service, table, column) -> (service, table)
REFERENCES = {
    ("study", "documents", "owner_id"): ("identity", "users"),
    ("study", "conversations", "owner_id"): ("identity", "users"),
    ("study", "quiz_attempts", "user_id"): ("identity", "users"),
    ("study", "user_rl_states", "user_id"): ("identity", "users"),
    ("study", "exams", "owner_id"): ("identity", "users"),
    ("study", "exam_attempts", "owner_id"): ("identity", "users"),
    ("study", "question_bank_items", "owner_id"): ("identity", "users"),
    ("study", "exam_papers", "owner_id"): ("identity", "users"),
    ("learning", "kid_profiles", "user_id"): ("identity", "users"),
    ("learning", "kid_activity", "user_id"): ("identity", "users"),
    ("learning", "safety_alerts", "child_id"): ("identity", "users"),
    ("learning", "skill_attempts", "user_id"): ("identity", "users"),
    ("learning", "kid_rewards", "user_id"): ("identity", "users"),
    ("learning", "flashcards", "user_id"): ("identity", "users"),
    ("learning", "drill_runs", "user_id"): ("identity", "users"),
    ("learning", "class_exams", "class_id"): ("identity", "school_classes"),
    ("learning", "class_exams", "teacher_id"): ("identity", "users"),
    ("learning", "class_exam_attempts", "student_id"): ("identity", "users"),
    ("learning", "class_exam_papers", "student_id"): ("identity", "users"),
    ("practice", "submissions", "user_id"): ("identity", "users"),
    ("practice", "user_problem_solves", "user_id"): ("identity", "users"),
    ("practice", "user_streaks", "user_id"): ("identity", "users"),
    ("practice", "user_practice_levels", "user_id"): ("identity", "users"),
    ("practice", "user_badges", "user_id"): ("identity", "users"),
    ("index", "kg_nodes", "document_id"): ("study", "documents"),
}


class Problem(SystemExit):
    def __init__(self, message: str):
        super().__init__(f"STOPPED, nothing was changed: {message}")


def connect(dsn: str):
    connection = psycopg2.connect(dsn)
    with connection.cursor() as cur:
        # The same text form of every value on both sides, for COPY and the checksums.
        cur.execute("SET TIME ZONE 'UTC'; SET extra_float_digits = 3; SET DateStyle = 'ISO'")
    connection.commit()
    return connection


def rows(connection, query, args=None):
    with connection.cursor() as cur:
        cur.execute(query, args)
        return cur.fetchall()


def columns(connection, schema, table) -> dict:
    """name -> may be left out"""
    return {name: nullable == "YES" or default is not None for name, nullable, default in rows(
        connection, "SELECT column_name, is_nullable, column_default FROM information_schema.columns "
                    "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position", (schema, table))}


def fingerprint(connection, schema, table, names):
    fields = sql.SQL(", ").join(sql.SQL("{}::text").format(sql.Identifier(n)) for n in names)
    return rows(connection, sql.SQL(
        "SELECT count(*), coalesce(md5(string_agg(h, '' ORDER BY h)), '') FROM (SELECT md5(ROW({})::text) h FROM {}) x"
    ).format(fields, sql.Identifier(schema, table)))[0]


def copy(source, target, source_schema, table):
    have, want = columns(source, source_schema, table), columns(target, "public", table)
    if not have:
        print(f"  {table:<26} not in the old database")
        return
    lost = {n for n in have if n not in want and (table, n) not in MOVED_COLUMNS}
    missing = {n for n, optional in want.items() if n not in have and not optional}
    if lost or missing:
        raise Problem(f"{table}: old columns without a place {sorted(lost)}, new columns without a value {sorted(missing)}")
    names = [n for n in have if n in want]
    fields = sql.SQL(", ").join(map(sql.Identifier, names))
    with tempfile.TemporaryFile() as buffer:
        with source.cursor() as cur:
            cur.copy_expert(sql.SQL("COPY {} ({}) TO STDOUT").format(sql.Identifier(source_schema, table), fields), buffer)
        buffer.seek(0)
        with target.cursor() as cur:
            cur.copy_expert(sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier(table), fields), buffer)
    before, after = fingerprint(source, source_schema, table, names), fingerprint(target, "public", table, names)
    if before != after:
        raise Problem(f"{table}: {before[0]} rows / {before[1]} became {after[0]} rows / {after[1]}")
    print(f"  {table:<26} {after[0]:>7} rows, checksum ok")


def prepare(service, target, replace):
    statements = migration_statements(SERVICES / FOLDER.get(service, service) / "migrations")
    with target.cursor() as cur:
        for _, statement in statements:
            cur.execute(statement)
        names = [r[0] for r in rows(target, "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")]
        used = [n for n in names if rows(target, sql.SQL("SELECT EXISTS (SELECT FROM {})").format(sql.Identifier(n)))[0][0]]
        if used and not replace:
            raise Problem(f"asa_{service} already has data ({', '.join(sorted(used))}). --replace deletes it and copies again.")
        cur.execute(sql.SQL("TRUNCATE {} CASCADE").format(sql.SQL(", ").join(map(sql.Identifier, names))))
        if service == "identity":     # users and school_classes refer to each other; the migration adds it back
            cur.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_school_class_id_fkey")


def copy_stars(source, target):
    if "kid_stars" not in columns(source, "public", "users"):
        return
    stars = rows(source, "SELECT id, kid_stars FROM users WHERE kid_stars > 0")
    with target.cursor() as cur:
        for user_id, count in stars:
            cur.execute("INSERT INTO kid_profiles (user_id, stars) VALUES (%s, %s)", (user_id, count))
    if rows(target, "SELECT coalesce(sum(stars), 0)::bigint FROM kid_profiles")[0][0] != sum(n for _, n in stars):
        raise Problem("the stars do not add up")
    print(f"  {'kid_profiles':<26} {len(stars):>7} rows from users.kid_stars")


def check_references(targets, allow):
    broken = []
    ids = {}
    for (service, table, column), owner in REFERENCES.items():
        if owner not in ids:
            ids[owner] = {r[0] for r in rows(targets[owner[0]], sql.SQL("SELECT id::text FROM {}").format(sql.Identifier(owner[1])))}
        used = {r[0] for r in rows(targets[service], sql.SQL("SELECT DISTINCT {0}::text FROM {1} WHERE {0} IS NOT NULL")
                                   .format(sql.Identifier(column), sql.Identifier(table)))}
        if used - ids[owner]:
            broken.append(f"{service}.{table}.{column}: {len(used - ids[owner])} ids are not in {owner[1]}")
    for line in broken:
        print("  broken reference:", line)
    if broken and not allow:
        raise Problem("broken references (above). --allow-broken-references copies them as they are.")
    print(f"  references between services: {len(REFERENCES)} checked, {len(broken)} broken")


def requeue_documents(study):
    """Documents the old worker never finished have no job the new one knows: give each a new one."""
    waiting = rows(study, """
        SELECT id, owner_id, storage_path, mime_type, index_revision, is_library, grade_level, subject, textbook_series
        FROM documents d WHERE status IN ('pending', 'chunking') AND NOT EXISTS (
            SELECT FROM document_index_outbox o
            WHERE o.document_id = d.id AND o.state IN ('uploading', 'ready'))""")
    queued = 0
    with study.cursor() as cur:
        for doc_id, owner, key, media_type, revision, is_library, grade, subject, series in waiting:
            if not (key and owner and media_type):
                cur.execute("UPDATE documents SET status = 'failed', error_message = %s WHERE id = %s",
                            ("Processing was interrupted. Please upload the file again.", doc_id))
                continue
            command = Command(
                job_id=uuid.uuid4(), document_id=doc_id, revision=revision + 1, kind="index", owner_id=owner,
                object_key=key, media_type=media_type,
                library=LibraryMetadata(grade=grade, subject=subject, series=series) if is_library and grade and subject else None)
            cur.execute("UPDATE documents SET status = 'pending', index_revision = %s WHERE id = %s", (revision + 1, doc_id))
            cur.execute("INSERT INTO document_index_outbox (job_id, document_id, command, state, position, due_at, remove_original) "
                        "VALUES (%s, %s, %s, 'ready', 0, %s, false)",
                        (str(command.job_id), doc_id, json.dumps(command.model_dump(mode="json")), datetime.now(timezone.utc)))
            queued += 1
    print(f"  unfinished documents: {queued} will be indexed again, {len(waiting) - queued} marked as failed")


def storage():
    from minio import Minio
    return Minio(os.environ.get("MINIO_ENDPOINT", "minio:9000"), os.environ["MINIO_ADMIN_USER"],
                 os.environ["MINIO_ADMIN_PASSWORD"], secure=False)


def check_files(study):
    """Only a warning: such files were out of reach of the old backend too."""
    bucket = os.environ["STUDY_BUCKET"]
    stored = {o.object_name for o in storage().list_objects(bucket, recursive=True)}
    paths = [r[0] for r in rows(study, "SELECT storage_path FROM documents WHERE storage_path <> ''")]
    lost = [p for p in paths if p not in stored]
    print(f"  original files: {len(paths) - len(lost)} of {len(paths)} are in the bucket {bucket}")
    if lost:
        print(f"  WARNING: {len(lost)} documents have no file there (for example {lost[0]}). Was MINIO_BUCKET renamed?")


def copy_photos(dry_run):
    from minio.commonconfig import CopySource

    client = storage()
    old, new = os.environ["STUDY_BUCKET"], os.environ["LEARNING_BUCKET"]
    listed = {o.object_name: o.size for o in client.list_objects(old, prefix="exam-papers/", recursive=True)}
    if not dry_run:
        for name in listed:
            client.copy_object(new, name, CopySource(old, name))
        copied = {o.object_name: o.size for o in client.list_objects(new, prefix="exam-papers/", recursive=True)}
        if any(copied.get(name) != size for name, size in listed.items()):
            raise Problem("photos of paper tests are missing in the new bucket")
    print(f"photos of paper tests: {len(listed)} {'to copy' if dry_run else 'copied'} to {new}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="copy and check everything, then roll back")
    parser.add_argument("--replace", action="store_true", help="delete what the new databases hold and copy again")
    parser.add_argument("--allow-broken-references", action="store_true")
    args = parser.parse_args()

    source = connect(os.environ["SOURCE_DSN"])
    source.set_session(isolation_level="REPEATABLE READ", readonly=True)
    if not columns(source, "public", "users"):
        raise Problem("the old database has no users table. Is SOURCE_DB right?")
    if columns(source, "public", "submissions"):
        judging = rows(source, "SELECT count(*) FROM submissions WHERE status IN ('queued', 'running', 'judging')")[0][0]
        if judging:
            raise Problem(f"{judging} submissions are still being judged. Let the old practice-worker finish first.")

    targets = {s: connect(re.sub(r"\+\w+", "", os.environ[f"{s.upper()}_DSN"], count=1)) for s in TABLES}
    try:
        for service, tables in TABLES.items():
            print(f"asa_{service}")
            prepare(service, targets[service], args.replace)
            for table in tables:
                copy(source, targets[service], "document_index" if table == "index_jobs" else "public", table)
            if service == "learning":
                copy_stars(source, targets[service])
            if service == "identity":
                with targets[service].cursor() as cur:
                    for _, statement in migration_statements(SERVICES / service / "migrations"):
                        cur.execute(statement)
        print("checks")
        check_references(targets, args.allow_broken_references)
        requeue_documents(targets["study"])
        check_files(targets["study"])
        copy_photos(args.dry_run)
        if args.dry_run:
            print("DRY RUN: everything fits; rolled back.")
            return
        for target in targets.values():
            target.commit()
        print("DONE. The old database was not changed.")
    finally:
        for connection in (source, *targets.values()):
            connection.rollback()
            connection.close()


if __name__ == "__main__":
    sys.exit(main())
