"""Multi-agent authoring pipeline with FAKE agents (fixed script) and a REAL sandbox (LocalJudgeClient).

Checks the orchestrator: a wrong reference solution is caught by the sandbox/cross-check, the Arbiter fixes it, and the final problem is always verified.
"""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.models import Base, Problem, ProblemGenerationJob
from app.practice.authoring import jobs
from app.practice.authoring.agents import (
    ArbiterDecision,
    CasePlan,
    Review,
    SolutionDraft,
)
from app.practice.authoring.pipeline import PipelineError, ProblemPipeline
from app.practice.judge_client import LocalJudgeClient
from tests.practice_fixtures import _sqlite_savepoint_fix

DRAFT = {
    "title": "Số lớn nhất", "statement_md": "Cho n số nguyên, in số lớn nhất.",
    "input_format": "Dòng 1: n. Dòng 2: n số.", "output_format": "Một số nguyên.",
    "constraints_md": "1 ≤ n ≤ 1000; -10^9 ≤ ai ≤ 10^9", "topics": ["mang"],
    "samples": [{"input": "3\n1 5 2\n", "output": "5\n"}],
}
GOOD = "import sys\nd = sys.stdin.read().split()\nn = int(d[0])\nprint(max(map(int, d[1:n + 1])))\n"
BUGGY = "import sys\nd = sys.stdin.read().split()\nn = int(d[0])\nprint(max([0] + list(map(int, d[1:n + 1]))))\n"
CRASHES = "print(undefined_name)\n"
PLAN = {
    "edge_cases": [
        {"input": "1\n7\n", "tag": "single", "why": "one element"},
        {"input": "3\n-4 -2 -9\n", "tag": "negative", "why": "all negative"},
        {"input": "2\n1000000000 -1000000000\n", "tag": "max", "why": "extremes"},
        {"input": "4\n3 3 3 3\n", "tag": "edge", "why": "all equal"},
    ],
    "generator_code": "def generate(rng, size):\n    n = max(1, min(size, 1000))\n"
                      "    return f\"{n}\\n{' '.join(str(rng.randint(-50, 50)) for _ in range(n))}\\n\"\n",
    "large_size": 1000,
}
REVIEW = {"clarity": 4, "difficulty_ok": True, "suggested_difficulty": "easy", "issues": [], "approve": True}


class ScriptedLLM:
    """Answer according to the schema asked; ``script[schema_name]`` is the list of answers, in order."""

    def __init__(self, **script):
        self.script = {k: list(v) for k, v in script.items()}
        self.calls = []

    def __call__(self, prompt, schema, temperature):
        self.calls.append(schema.__name__)
        queue = self.script[schema.__name__]
        return queue.pop(0) if len(queue) > 1 else queue[0]


def _llm(reference=(GOOD,), solver=(GOOD,), arbiter=None):
    return ScriptedLLM(
        ProblemDraft=[DRAFT],
        SolutionDraft=[{"approach": "max", "complexity": "O(n)", "code": c} for c in reference]
        + [{"approach": "max", "complexity": "O(n)", "code": c} for c in solver],
        CasePlan=[PLAN],
        ArbiterDecision=arbiter or [{"verdict": "reference_correct", "explanation": "-", "fixed_code": ""}],
        Review=[REVIEW],
    )


def test_happy_path_builds_verified_problem():
    llm = _llm()
    result = ProblemPipeline(llm, LocalJudgeClient()).run("mảng", "easy")
    assert 8 <= len(result.materialized.tests) <= 15
    assert result.materialized.tests[0].is_sample and result.materialized.tests[0].expected.strip() == "5"
    assert result.review["agreement"]["agree"] == result.review["agreement"]["total"]
    assert result.spec["slug"].startswith("so-lon-nhat-")
    tags = {t.tag for t in result.materialized.tests}
    assert {"sample", "negative", "large"} <= tags
    assert llm.calls.count("ArbiterDecision") == 0


def test_crashing_reference_is_repaired():
    llm = _llm(reference=(CRASHES, GOOD, GOOD))  # reference, repair, independent solver
    result = ProblemPipeline(llm, LocalJudgeClient()).run("mảng", "easy")
    assert result.spec["reference_solution"] == GOOD
    assert any(e["agent"] == "sandbox" and e["status"] == "failed" for e in result.log)


def test_wrong_reference_caught_by_independent_solver_and_arbiter():
    # BUGGY passes the author's sample (max is 5) but is wrong when every number is negative.
    llm = ScriptedLLM(
        ProblemDraft=[DRAFT],
        SolutionDraft=[{"approach": "max", "complexity": "O(n)", "code": BUGGY},
                       {"approach": "max", "complexity": "O(n)", "code": GOOD}],
        CasePlan=[PLAN],
        ArbiterDecision=[{"verdict": "solver_correct", "explanation": "max of negatives is negative",
                          "fixed_code": ""}],
        Review=[REVIEW],
    )
    result = ProblemPipeline(llm, LocalJudgeClient()).run("mảng", "easy")
    assert result.spec["reference_solution"] == GOOD
    negative = next(t for t in result.materialized.tests if t.input == "3\n-4 -2 -9\n")
    assert negative.expected.strip() == "-2"
    assert "ArbiterDecision" in llm.calls


def test_unfixable_reference_fails_with_log():
    llm = _llm(reference=(CRASHES,), solver=(CRASHES,))
    pipeline = ProblemPipeline(llm, LocalJudgeClient(), max_repair_rounds=1)
    with pytest.raises(PipelineError):
        pipeline.run("mảng", "easy")
    assert any(e["agent"] == "sandbox" for e in pipeline.last_log)


def test_invalid_agent_output_is_retried_then_fails():
    llm = ScriptedLLM(ProblemDraft=[{"title": "x"}])
    with pytest.raises(PipelineError, match="author"):
        ProblemPipeline(llm, LocalJudgeClient()).run("mảng", "easy")
    assert llm.calls == ["ProblemDraft", "ProblemDraft"]


def test_schemas_are_strict():
    with pytest.raises(Exception):
        CasePlan.model_validate({**PLAN, "edge_cases": PLAN["edge_cases"][:1]})
    with pytest.raises(Exception):
        Review.model_validate({**REVIEW, "clarity": 9})
    assert ArbiterDecision.model_validate({"verdict": "statement_ambiguous", "explanation": "x"}).fixed_code == ""
    assert SolutionDraft.model_validate({"approach": "a", "complexity": "c", "code": "x"}).code == "x"


def test_run_job_saves_ai_draft(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'jobs.db'}")
    _sqlite_savepoint_fix(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        job = ProblemGenerationJob(topic="mảng", difficulty="easy")
        session.add(job)
        session.commit()
        job_id = job.id

    status = jobs.run_job(job_id, llm=_llm(), judge=LocalJudgeClient(), engine_factory=lambda: engine)
    assert status == "succeeded"
    with Session(engine) as session:
        job = session.get(ProblemGenerationJob, job_id)
        problem = session.get(Problem, job.problem_id)
        assert (problem.status, problem.source) == ("draft", "ai")
        assert len(problem.tests) >= 8
        assert json.loads(problem.review_json)["reviewer"]["approve"] is True
        assert json.loads(job.log_json)

    with Session(engine) as session:
        failing = ProblemGenerationJob(topic="mảng", difficulty="easy")
        session.add(failing)
        session.commit()
        failing_id = failing.id
    status = jobs.run_job(failing_id, llm=_llm(reference=(CRASHES,), solver=(CRASHES,)), judge=LocalJudgeClient(),
                          engine_factory=lambda: engine)
    assert status == "failed"
    with Session(engine) as session:
        failed = session.get(ProblemGenerationJob, failing_id)
        assert failed.error and json.loads(failed.log_json)
