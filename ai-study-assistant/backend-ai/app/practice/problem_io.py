"""Import problems into the problem bank: validate the format, generate answers BY RUNNING THE REFERENCE SOLUTION in the sandbox, save to the DB.

Shared by handwritten problems (``scripts/seed_problems.py``, JSON files in ``problems/``) and problems produced by the
multi-agent pipeline (``app.practice.authoring``). The expected answer always comes from running the reference solution, so the statement and
the tests never drift apart; if the file already has ``expected`` it is used to CHECK the reference solution.

JSON file format (see ``problems/README.md``)::

    {"slug", "title", "difficulty": "easy|medium|hard", "topics": [...], "time_limit_ms", "memory_mb",
     "checker": "tokens", "statement_md", "input_format", "output_format", "constraints_md",
     "reference_solution": "...", "generator": "def generate(rng, size): ... (optional)",
     "tests": [{"input": "...", "tag": "sample|basic|edge|min|max|large|random", "is_sample": bool,
                "expected": "(optional)"}],
     "random_tests": [{"size": 1000, "count": 2, "tag": "large"}]   (optional, needs a generator)}
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.models import Problem, ProblemTest
from app.practice.checker import compare
from app.practice.diagnosis import GENERATOR_WRAPPER

DIFFICULTIES = ("easy", "medium", "hard")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MIN_TESTS, MAX_TESTS = 5, 30
MAX_TEST_INPUT_CHARS = 2 * 1024 * 1024


class ProblemSpecError(ValueError):
    """Invalid problem (missing field, broken reference solution, duplicate tests...)."""


@dataclass
class MaterializedTest:
    idx: int
    input: str
    expected: str
    is_sample: bool
    tag: str


@dataclass
class Materialized:
    tests: List[MaterializedTest]
    reference_max_ms: int
    warnings: List[str] = field(default_factory=list)


def slugify(text: str) -> str:
    table = str.maketrans("àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ",
                          "aaaaaaaaaaaaaaaaaeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyyd")
    text = text.lower().translate(table)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:80] or "bai"


def validate_spec(spec: Dict) -> None:
    required = ("slug", "title", "difficulty", "statement_md", "reference_solution", "tests")
    missing = [k for k in required if not spec.get(k)]
    if missing:
        raise ProblemSpecError(f"Missing fields: {', '.join(missing)}")
    if not SLUG_RE.match(spec["slug"]) or len(spec["slug"]) > 80:
        raise ProblemSpecError("slug must be lowercase-kebab-case (a-z, 0-9, '-')")
    if spec["difficulty"] not in DIFFICULTIES:
        raise ProblemSpecError(f"difficulty must be one of {DIFFICULTIES}")
    if not 100 <= int(spec.get("time_limit_ms", 1000)) <= 10000:
        raise ProblemSpecError("time_limit_ms must be in [100, 10000]")
    if not 32 <= int(spec.get("memory_mb", 256)) <= 1024:
        raise ProblemSpecError("memory_mb must be in [32, 1024]")
    tests = spec["tests"]
    if not isinstance(tests, list) or not tests:
        raise ProblemSpecError("tests must be a non-empty list")
    if not any(t.get("is_sample") for t in tests):
        raise ProblemSpecError("at least one test must be a sample (is_sample: true)")
    if spec.get("random_tests") and not spec.get("generator"):
        raise ProblemSpecError("random_tests requires a generator")


def _generated_inputs(judge, spec: Dict, memory_mb: int) -> List[Dict]:
    requests = spec.get("random_tests") or []
    if not requests:
        return []
    jobs = []
    for r_i, req in enumerate(requests):
        for c in range(int(req.get("count", 1))):
            jobs.append({"id": f"{r_i}-{c}", "input": f"{1000 + 97 * len(jobs)} {int(req['size'])}\n",
                         "tag": req.get("tag", "random")})
    response = judge.execute(source=GENERATOR_WRAPPER.format(generator=spec["generator"]),
                             tests=[{"id": j["id"], "input": j["input"]} for j in jobs],
                             time_limit_ms=5000, memory_mb=memory_mb, output_limit_kb=MAX_TEST_INPUT_CHARS // 1024)
    if not response.get("compile", {}).get("ok"):
        raise ProblemSpecError(f"generator does not compile: {response['compile'].get('message')}")
    out = []
    by_id = {r["id"]: r for r in response["results"]}
    for job in jobs:
        res = by_id[job["id"]]
        if res["status"] != "OK" or not res["stdout"].strip():
            raise ProblemSpecError(f"generator failed for {job['id']}: {res['status']} {res.get('stderr', '')[-300:]}")
        out.append({"input": res["stdout"], "tag": job["tag"], "is_sample": False})
    return out


def materialize(judge, spec: Dict, *, min_tests: int = MIN_TESTS, max_tests: int = MAX_TESTS) -> Materialized:
    """Run the reference solution on every input => answers. Raises ``ProblemSpecError`` if anything is wrong."""
    validate_spec(spec)
    time_limit_ms = int(spec.get("time_limit_ms", 1000))
    memory_mb = int(spec.get("memory_mb", 256))
    checker = spec.get("checker", "tokens")

    raw_tests = [dict(t) for t in spec["tests"]] + _generated_inputs(judge, spec, memory_mb)
    seen = set()
    tests = []
    for t in raw_tests:
        text = t.get("input", "")
        if not text.endswith("\n"):
            text += "\n"
        if len(text) > MAX_TEST_INPUT_CHARS:
            raise ProblemSpecError("a test input is larger than 2 MB")
        if text in seen:
            continue  # duplicates add nothing
        seen.add(text)
        tests.append({**t, "input": text})
    if not min_tests <= len(tests) <= max_tests:
        raise ProblemSpecError(f"a problem needs {min_tests}-{max_tests} distinct tests (got {len(tests)})")

    response = judge.execute(
        source=spec["reference_solution"],
        tests=[{"id": str(i), "input": t["input"]} for i, t in enumerate(tests)],
        time_limit_ms=min(15000, time_limit_ms * 3), memory_mb=memory_mb,
        output_limit_kb=4096,
    )
    if not response.get("compile", {}).get("ok"):
        raise ProblemSpecError(f"reference solution does not compile: {response['compile'].get('message')}")
    results = {r["id"]: r for r in response["results"]}
    out: List[MaterializedTest] = []
    warnings: List[str] = []
    max_ms = 0
    for i, t in enumerate(tests):
        res = results[str(i)]
        if res["status"] != "OK":
            raise ProblemSpecError(f"reference solution {res['status']} on test {i + 1} ({t.get('tag')}): "
                                   f"{res.get('stderr', '')[-300:]}")
        max_ms = max(max_ms, int(res.get("time_ms") or 0))
        if t.get("expected") is not None and not compare(t["expected"], res["stdout"], checker):
            raise ProblemSpecError(f"reference output differs from the given expected output on test {i + 1}")
        out.append(MaterializedTest(idx=i + 1, input=t["input"], expected=res["stdout"],
                                    is_sample=bool(t.get("is_sample")), tag=str(t.get("tag") or "basic")[:32]))
    if max_ms > time_limit_ms:
        raise ProblemSpecError(f"reference solution needs {max_ms} ms > time limit {time_limit_ms} ms")
    if max_ms > time_limit_ms // 2:
        warnings.append(f"reference uses {max_ms} ms (> 50% of the time limit) — limit may be too tight")
    return Materialized(tests=out, reference_max_ms=max_ms, warnings=warnings)


def save_problem(session: Session, spec: Dict, materialized: Materialized, *, status: str, source: str,
                 created_by=None, review: Optional[Dict] = None) -> Problem:
    """Create or update (by slug) a problem + all its tests. The caller commits."""
    problem = session.execute(select(Problem).where(Problem.slug == spec["slug"])).scalar_one_or_none()
    if problem is None:
        problem = Problem(slug=spec["slug"], created_by=created_by)
        session.add(problem)
    problem.title = spec["title"][:200]
    problem.statement_md = spec["statement_md"]
    problem.input_format = spec.get("input_format", "")
    problem.output_format = spec.get("output_format", "")
    problem.constraints_md = spec.get("constraints_md", "")
    problem.difficulty = spec["difficulty"]
    topics = spec.get("topics") or []
    problem.topics = ",".join(topics)[:255] if isinstance(topics, list) else str(topics)[:255]
    problem.time_limit_ms = int(spec.get("time_limit_ms", 1000))
    problem.memory_mb = int(spec.get("memory_mb", 256))
    problem.checker = spec.get("checker", "tokens")
    problem.reference_solution = spec["reference_solution"]
    problem.generator_code = spec.get("generator") or None
    problem.status = status
    problem.source = source
    if review is not None:
        problem.review_json = json.dumps(review, ensure_ascii=False)
    if status == "published" and problem.published_at is None:
        problem.published_at = datetime.now(timezone.utc)
    session.flush()

    for old in list(problem.tests):
        session.delete(old)
    session.flush()
    for t in materialized.tests:
        session.add(ProblemTest(problem_id=problem.id, idx=t.idx, input=t.input, expected_output=t.expected,
                                is_sample=t.is_sample, tag=t.tag))
    session.flush()
    return problem
