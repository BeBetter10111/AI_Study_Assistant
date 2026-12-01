"""The deterministic orchestrator of the problem-authoring pipeline.

Every conclusion about correctness comes from the SANDBOX:
* the reference solution must run OK on every test, within the time limit;
* the sample output the author worked out by hand must match the reference solution (first cross-check);
* the independent solution (reads only the statement) must match the reference solution on every test (second cross-check) — on a mismatch the Arbiter decides
  on the SHORTEST input that causes the mismatch, then fixes and reruns (at most ``authoring_max_repair_rounds`` rounds).
The final result is checked once more by ``problem_io.materialize`` before being saved as a DRAFT.
"""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from pydantic import ValidationError

from app.config import settings
from app.practice.authoring.agents import (
    ArbiterAgent,
    AuthorAgent,
    IndependentSolverAgent,
    ProblemDraft,
    ReferenceSolverAgent,
    ReviewerAgent,
    StructuredLLM,
    TestDesignerAgent,
)
from app.practice.checker import compare
from app.practice.diagnosis import GENERATOR_WRAPPER
from app.practice.problem_io import Materialized, ProblemSpecError, materialize, slugify

logger = logging.getLogger(__name__)

TARGET_MIN_TESTS, TARGET_MAX_TESTS = 8, 15
DEFAULT_TIME_LIMIT_MS = {"easy": 1000, "medium": 2000, "hard": 3000}


class PipelineError(RuntimeError):
    pass


@dataclass
class PipelineResult:
    spec: Dict
    materialized: Materialized
    review: Dict
    log: List[Dict] = field(default_factory=list)


class _Log:
    def __init__(self) -> None:
        self.entries: List[Dict] = []

    def add(self, agent: str, status: str, note: str = "", started: Optional[float] = None, **extra) -> None:
        entry = {"agent": agent, "status": status, "note": note[:500]}
        if started is not None:
            entry["ms"] = round((time.perf_counter() - started) * 1000)
        entry.update(extra)
        self.entries.append(entry)
        logger.info("authoring %s: %s %s", agent, status, note[:200])


class ProblemPipeline:
    def __init__(self, llm: StructuredLLM, judge, max_repair_rounds: Optional[int] = None):
        self.judge = judge
        self.author = AuthorAgent(llm)
        self.reference = ReferenceSolverAgent(llm)
        self.tester = TestDesignerAgent(llm)
        self.solver = IndependentSolverAgent(llm)
        self.arbiter = ArbiterAgent(llm)
        self.reviewer = ReviewerAgent(llm)
        self.max_repair_rounds = settings.authoring_max_repair_rounds if max_repair_rounds is None \
            else max_repair_rounds
        self.last_log: List[Dict] = []

    # -- helpers ------------------------------------------------------------------------------------------------
    def _call(self, log: _Log, agent: str, fn, *args, retries: int = 1):
        last_error = None
        for attempt in range(retries + 1):
            started = time.perf_counter()
            try:
                result = fn(*args)
                log.add(agent, "ok", started=started)
                return result
            except (ValidationError, ValueError, RuntimeError) as exc:
                last_error = exc
                log.add(agent, "retry" if attempt < retries else "failed", str(exc), started=started)
        raise PipelineError(f"{agent} failed: {last_error}")

    def _run(self, code: str, inputs: List[str], time_limit_ms: int) -> Dict:
        response = self.judge.execute(source=code, tests=[{"id": str(i), "input": t} for i, t in enumerate(inputs)],
                                      time_limit_ms=time_limit_ms, memory_mb=256)
        if not response.get("compile", {}).get("ok"):
            return {"compile_error": response.get("compile", {}).get("message", ""), "results": {}}
        return {"compile_error": None, "results": {int(r["id"]): r for r in response["results"]}}

    def _generate(self, generator: str, sizes: List[int]) -> List[str]:
        tests = [{"id": str(i), "input": f"{4242 + i * 7919} {size}\n"} for i, size in enumerate(sizes)]
        response = self.judge.execute(source=GENERATOR_WRAPPER.format(generator=generator), tests=tests,
                                      time_limit_ms=5000, memory_mb=256, output_limit_kb=2048)
        if not response.get("compile", {}).get("ok"):
            return []
        return [r["stdout"] for r in response["results"] if r["status"] == "OK" and r["stdout"].strip()]

    # -- main ---------------------------------------------------------------------------------------------------
    def run(self, topic: str, difficulty: str, avoid_titles: Optional[List[str]] = None) -> PipelineResult:
        log = _Log()
        self.last_log = log.entries  # kept on failure too, so the job can show what happened
        time_limit_ms = DEFAULT_TIME_LIMIT_MS.get(difficulty, 1000)

        draft: ProblemDraft = self._call(log, "author", self.author.run, topic, difficulty, avoid_titles or [])
        solution = self._call(log, "reference", self.reference.run, draft)
        reference_code, approach = solution.code, f"{solution.approach} ({solution.complexity})"
        plan = self._call(log, "test_designer", self.tester.run, draft)

        # ---- assemble inputs: samples, hand-made edge cases, generated random + large ----
        inputs: List[Dict] = [{"input": s.input, "tag": "sample", "is_sample": True, "claimed": s.output}
                              for s in draft.samples]
        inputs += [{"input": e.input, "tag": e.tag, "is_sample": False} for e in plan.edge_cases]
        generated = self._generate(plan.generator_code, [5, 8, 12, 20, 40, plan.large_size, plan.large_size])
        if not generated:
            log.add("sandbox", "warning", "generator produced no valid input; using hand-made tests only")
        for i, text in enumerate(generated):
            inputs.append({"input": text, "tag": "large" if i >= len(generated) - 2 else "random", "is_sample": False})
        seen, unique = set(), []
        for item in inputs:
            text = item["input"] if item["input"].endswith("\n") else item["input"] + "\n"
            if text.strip() and text not in seen:
                seen.add(text)
                unique.append({**item, "input": text})
        tests = unique[:TARGET_MAX_TESTS]
        if len(tests) < TARGET_MIN_TESTS:
            raise PipelineError(f"only {len(tests)} distinct tests could be built (need {TARGET_MIN_TESTS})")
        texts = [t["input"] for t in tests]

        # ---- reference must run cleanly (repair loop) ----
        for round_no in range(self.max_repair_rounds + 1):
            ref_run = self._run(reference_code, texts, time_limit_ms)
            problem = ref_run["compile_error"]
            failing_input = ""
            if problem is None:
                bad = next(((i, r) for i, r in sorted(ref_run["results"].items()) if r["status"] != "OK"), None)
                if bad:
                    failing_input, problem = texts[bad[0]], f"{bad[1]['status']}: {bad[1].get('stderr', '')[-800:]}"
                else:
                    mismatch = next((t for i, t in enumerate(tests) if t.get("claimed") is not None
                                     and not compare(t["claimed"], ref_run["results"][i]["stdout"])), None)
                    if mismatch:
                        out = ref_run["results"][tests.index(mismatch)]["stdout"]
                        failing_input = mismatch["input"]
                        problem = (f"Sample output mismatch: the author computed {mismatch['claimed']!r} "
                                   f"but the program printed {out!r}.")
            if problem is None:
                log.add("sandbox", "ok", f"reference passes {len(texts)} tests")
                break
            log.add("sandbox", "failed", problem, round=round_no)
            if round_no == self.max_repair_rounds:
                raise PipelineError(f"reference solution still failing: {problem[:300]}")
            solution = self._call(log, "reference", self.reference.repair, draft, reference_code, failing_input,
                                  problem)
            reference_code = solution.code

        # ---- independent solver cross-check (arbiter on disagreement) ----
        agreement = {"agree": 0, "total": len(texts), "rounds": 0, "ambiguous": False}
        solver_code = self._call(log, "independent_solver", self.solver.run, draft).code
        for round_no in range(self.max_repair_rounds + 1):
            ref_out = self._run(reference_code, texts, time_limit_ms)["results"]
            solver_run = self._run(solver_code, texts, time_limit_ms * 2)
            disagreements = []
            for i, text in enumerate(texts):
                mine = solver_run["results"].get(i)
                if mine and mine["status"] == "OK" and compare(ref_out[i]["stdout"], mine["stdout"]):
                    continue
                disagreements.append((len(text), i, mine))
            agreement.update(agree=len(texts) - len(disagreements), rounds=round_no)
            if not disagreements:
                log.add("cross_check", "ok", f"independent solution agrees on all {len(texts)} tests")
                break
            _, idx, mine = min(disagreements, key=lambda d: d[0])
            solver_output = (mine or {}).get("stdout", "") if mine and mine["status"] == "OK" else \
                f"({(mine or {}).get('status', solver_run['compile_error'] or 'no result')})"
            log.add("cross_check", "disagree", f"{len(disagreements)} test(s) differ; smallest input #{idx + 1}")
            if round_no == self.max_repair_rounds:
                agreement["ambiguous"] = True
                break
            decision = self._call(log, "arbiter", self.arbiter.run, draft, reference_code, solver_code, texts[idx],
                                  ref_out[idx]["stdout"], solver_output)
            log.entries[-1]["decision"] = decision.verdict
            if decision.verdict == "reference_correct":
                solver_code = decision.fixed_code or self._call(log, "independent_solver", self.solver.run, draft).code
            elif decision.verdict == "solver_correct":
                reference_code = decision.fixed_code or solver_code
            else:
                agreement["ambiguous"] = True
                log.add("arbiter", "warning", f"statement ambiguous: {decision.explanation}")
                break

        tag_counts: Dict[str, int] = {}
        for t in tests:
            tag_counts[t["tag"]] = tag_counts.get(t["tag"], 0) + 1
        review = self._call(log, "reviewer", self.reviewer.run, draft, difficulty, approach,
                            {"tests": len(tests), "tags": tag_counts, "agreement": agreement})

        spec = {
            "slug": f"{slugify(draft.title)[:70]}-{uuid.uuid4().hex[:4]}",
            "title": draft.title,
            "difficulty": difficulty,
            "topics": [t.strip().lower()[:30] for t in draft.topics if t.strip()][:5] or [topic[:30]],
            "time_limit_ms": time_limit_ms,
            "memory_mb": 256,
            "checker": "tokens",
            "statement_md": draft.statement_md,
            "input_format": draft.input_format,
            "output_format": draft.output_format,
            "constraints_md": draft.constraints_md,
            "reference_solution": reference_code,
            "generator": plan.generator_code if generated else None,
            "tests": [{"input": t["input"], "tag": t["tag"], "is_sample": t["is_sample"]} for t in tests],
        }
        try:
            materialized = materialize(self.judge, spec, min_tests=TARGET_MIN_TESTS, max_tests=TARGET_MAX_TESTS)
        except ProblemSpecError as exc:
            log.add("validator", "failed", str(exc))
            raise PipelineError(f"final validation failed: {exc}") from exc
        log.add("validator", "ok", "; ".join(materialized.warnings) or "all checks passed")

        review_doc = {
            "reviewer": review.model_dump(),
            "approach": approach,
            "agreement": agreement,
            "test_tags": tag_counts,
            "warnings": materialized.warnings,
            "pipeline": log.entries,
        }
        return PipelineResult(spec=spec, materialized=materialized, review=review_doc, log=log.entries)
