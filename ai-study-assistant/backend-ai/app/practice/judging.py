"""The flow for judging a submission (runs in the Celery ``practice`` worker, synchronous session).

queued -> running -> judge (sandbox) -> compare answers -> diagnose (+ counterexample) -> reward if AC -> done
Every state transition is published through Redis so the browser updates immediately.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.models.models import Problem, Submission
from app.practice import gamification
from app.practice import level as practice_level
from app.practice.checker import AC, RE, SE, VERDICT_LABELS, WA, Grading, JudgeCase, grade
from app.practice.diagnosis import diagnose, find_counterexample
from app.practice.judge_client import JudgeClient, JudgeUnavailable

logger = logging.getLogger(__name__)

Publisher = Callable[[object, Dict], None]
STDERR_PREVIEW = 1500
OUTPUT_PREVIEW = 2000


def visible_results(grading: Grading, tests: List[JudgeCase]) -> List[Dict]:
    """Per-test results for the learner: sample tests show the full input/answer/output; hidden tests show only the status + test type."""
    by_idx = {t.idx: t for t in tests}
    rows = []
    for outcome in grading.tests:
        row = {"idx": outcome.idx, "verdict": outcome.verdict, "time_ms": outcome.time_ms,
               "memory_kb": outcome.memory_kb, "tag": outcome.tag, "is_sample": outcome.is_sample}
        if outcome.is_sample:
            case = by_idx[outcome.idx]
            row.update(input=case.input[:OUTPUT_PREVIEW], expected=case.expected[:OUTPUT_PREVIEW],
                       output=outcome.stdout[:OUTPUT_PREVIEW], stderr=outcome.stderr[-STDERR_PREVIEW:])
        rows.append(row)
    return rows


def summary_event(sub: Submission) -> Dict:
    return {
        "type": "submission", "submission_id": str(sub.id), "problem_id": str(sub.problem_id),
        "status": sub.status, "verdict": sub.verdict, "verdict_label": VERDICT_LABELS.get(sub.verdict or "", ""),
        "passed": sub.passed, "total": sub.total,
        "reward": json.loads(sub.reward_json) if sub.reward_json else None,
    }


def _sample_counterexample(grading: Grading, tests: List[JudgeCase]) -> Optional[Dict]:
    """If it already fails on a sample test, that sample test is the counterexample (the learner has already seen it)."""
    by_idx = {t.idx: t for t in tests}
    for outcome in grading.tests:
        if outcome.is_sample and outcome.verdict in (WA, RE):
            case = by_idx[outcome.idx]
            return {"input": case.input, "expected": case.expected, "actual": outcome.stdout,
                    "verdict": outcome.verdict, "error": None, "from_sample": True}
    return None


def judge_submission(session: Session, submission_id, judge: JudgeClient, publish: Publisher,
                     final_attempt: bool = True) -> Optional[Dict]:
    sub = session.get(Submission, submission_id)
    if sub is None:
        logger.warning("Submission %s not found", submission_id)
        return None
    if sub.status == "done":
        return summary_event(sub)  # idempotent: a retried task does not judge twice
    problem = session.get(Problem, sub.problem_id)
    tests = [JudgeCase(idx=t.idx, input=t.input, expected=t.expected_output, is_sample=t.is_sample, tag=t.tag)
             for t in problem.tests]

    sub.status = "running"
    session.commit()
    publish(sub.user_id, summary_event(sub))

    try:
        response = judge.execute(
            source=sub.code, language=sub.language,
            tests=[{"id": str(t.idx), "input": t.input} for t in tests],
            time_limit_ms=problem.time_limit_ms, memory_mb=problem.memory_mb,
        )
    except (JudgeUnavailable, ValueError) as exc:
        logger.error("Judging %s failed: %s", sub.id, exc)
        if not final_attempt and isinstance(exc, JudgeUnavailable):
            sub.status = "queued"
            session.commit()
            raise
        sub.status, sub.verdict, sub.total = "error", SE, len(tests)
        sub.diagnosis_json = json.dumps({"category": "system", "headline": "The judging system is having a problem. "
                                         "This submission doesn't count; please try again later."}, ensure_ascii=False)
        sub.finished_at = datetime.now(timezone.utc)
        session.commit()
        publish(sub.user_id, summary_event(sub))
        return summary_event(sub)

    grading = grade(tests, response, problem.checker)
    diagnosis = diagnose(grading, sub.code)
    if grading.verdict in (WA, RE):
        diagnosis["counterexample"] = _sample_counterexample(grading, tests) or find_counterexample(
            judge, source=sub.code, reference=problem.reference_solution, generator_code=problem.generator_code or "",
            checker=problem.checker, time_limit_ms=problem.time_limit_ms, memory_mb=problem.memory_mb,
            runs=settings.practice_counterexample_runs, seed_text=str(sub.id),
        )

    sub.verdict = grading.verdict
    sub.passed, sub.total = grading.passed, grading.total
    sub.time_ms, sub.memory_kb = grading.time_ms, grading.memory_kb
    sub.results_json = json.dumps({
        "tests": visible_results(grading, tests),
        "compile_message": grading.compile_message, "compile_line": grading.compile_line,
    }, ensure_ascii=False)
    sub.diagnosis_json = json.dumps(diagnosis, ensure_ascii=False)
    sub.status = "done"
    sub.finished_at = datetime.now(timezone.utc)

    reward = gamification.award_for_accepted(session, sub, problem) if grading.verdict == AC else None
    # RL: a first solve or being stuck on a problem adjusts the learner's practice level (app.practice.level).
    level_change = practice_level.update_after_verdict(
        session, sub, problem, first_solve=bool(reward and reward.get("first_solve")))
    if reward is not None or level_change is not None:
        sub.reward_json = json.dumps({**(reward or {}), "level": level_change}, ensure_ascii=False)
    session.commit()
    event = summary_event(sub)
    publish(sub.user_id, event)
    return event
