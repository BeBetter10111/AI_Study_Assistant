"""Pure logic of app/rag/eval_scheduler.py — no ragas/LLM needed."""
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.rag import eval_scheduler as sched

TZ = timezone(timedelta(hours=7))


def test_next_run_later_today():
    now = datetime(2026, 1, 1, 1, 30, tzinfo=TZ)
    assert sched.next_run(now, 2, 24) == datetime(2026, 1, 1, 2, 0, tzinfo=TZ)


def test_next_run_tomorrow_when_hour_passed_or_now():
    assert sched.next_run(datetime(2026, 1, 1, 3, 0, tzinfo=TZ), 2, 24) == datetime(2026, 1, 2, 2, 0, tzinfo=TZ)
    assert sched.next_run(datetime(2026, 1, 1, 2, 0, tzinfo=TZ), 2, 24) == datetime(2026, 1, 2, 2, 0, tzinfo=TZ)


def test_next_run_interval_mode():
    now = datetime(2026, 1, 1, 10, 0, tzinfo=TZ)
    assert sched.next_run(now, -1, 6) == now + timedelta(hours=6)


def test_build_jobs_skips_missing_and_empty(tmp_path, monkeypatch):
    (tmp_path / "eval").mkdir()
    (tmp_path / "eval" / "rag.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(settings, "ragas_eval_set", "eval/rag.jsonl")
    monkeypatch.setattr(settings, "ragas_eval_args", "--limit 5")
    monkeypatch.setattr(settings, "ragas_kids_eval_set", "eval/missing.jsonl")
    jobs = sched.build_jobs(tmp_path)
    assert len(jobs) == 1
    assert jobs[0][2:4] == ["app.rag.evaluation", "eval/rag.jsonl"]
    assert jobs[0][-2:] == ["--limit", "5"]

    monkeypatch.setattr(settings, "ragas_eval_set", "")
    assert sched.build_jobs(tmp_path) == []
