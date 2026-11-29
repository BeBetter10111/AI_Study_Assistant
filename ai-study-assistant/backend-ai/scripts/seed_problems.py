"""Nhập các đề viết tay (file JSON) vào ngân hàng bài.

Đáp án của mọi test được sinh bằng cách CHẠY LỜI GIẢI MẪU trong judge, nên cần judge đang chạy (JUDGE_MODE=http,
mặc định trong docker compose) — hoặc JUDGE_MODE=local khi thử trên máy dev.

    docker compose exec practice-worker python -m scripts.seed_problems problems/ --publish
    docker compose exec practice-worker python -m scripts.seed_problems problems/tong-hai-so.json

Chạy lại an toàn: đề trùng slug được cập nhật (test được sinh lại).
"""
import argparse
import json
import sys
from pathlib import Path

from sqlalchemy.orm import Session

from app.practice.judge_client import get_judge_client
from app.practice.problem_io import ProblemSpecError, materialize, save_problem
from app.worker.tasks import _get_sync_engine


def _files(paths):
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            yield from sorted(path.glob("*.json"))
        else:
            yield path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="+", help="JSON files or directories")
    parser.add_argument("--publish", action="store_true", help="publish immediately (default: draft)")
    args = parser.parse_args(argv)

    judge = get_judge_client()
    failures = 0
    with Session(_get_sync_engine()) as session:
        for path in _files(args.paths):
            try:
                spec = json.loads(path.read_text(encoding="utf-8"))
                materialized = materialize(judge, spec)
                save_problem(session, spec, materialized, status="published" if args.publish else "draft",
                             source="manual", review={"warnings": materialized.warnings, "imported": True})
                session.commit()
                note = f" (warning: {'; '.join(materialized.warnings)})" if materialized.warnings else ""
                print(f"OK   {spec['slug']}: {len(materialized.tests)} tests, "
                      f"reference {materialized.reference_max_ms} ms{note}")
            except (ProblemSpecError, ValueError, KeyError) as exc:
                session.rollback()
                failures += 1
                print(f"FAIL {path.name}: {exc}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
