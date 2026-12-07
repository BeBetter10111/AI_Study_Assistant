"""Compare output with the expected answer and aggregate the verdict — pure Python, no I/O, easy to test.

Checker:
* ``tokens`` (default): compare token by token, ignoring whitespace / newline differences.
* ``exact``: compare line by line (ignoring trailing whitespace and trailing blank lines).
* ``float:<eps>``: like tokens but floats are compared with absolute/relative tolerance ``eps``.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

AC, WA, TLE, MLE, RE, OLE, CE, SE = "AC", "WA", "TLE", "MLE", "RE", "OLE", "CE", "SE"
VERDICT_LABELS = {
    AC: "Correct", WA: "Wrong answer", TLE: "Time limit exceeded", MLE: "Memory limit exceeded", RE: "Runtime error",
    OLE: "Output limit exceeded", CE: "Syntax error", SE: "Judge system error",
}
_RAW_TO_VERDICT = {"TLE": TLE, "MLE": MLE, "RE": RE, "OLE": OLE, "SE": SE}


@dataclass(frozen=True)
class JudgeCase:
    idx: int
    input: str
    expected: str
    is_sample: bool = False
    tag: str = "basic"


@dataclass
class TestOutcome:
    idx: int
    verdict: str
    time_ms: int
    memory_kb: int
    tag: str
    is_sample: bool
    stdout: str = ""
    stderr: str = ""
    note: Optional[str] = None


@dataclass
class Grading:
    verdict: str
    passed: int
    total: int
    time_ms: int
    memory_kb: int
    tests: List[TestOutcome] = field(default_factory=list)
    compile_message: str = ""
    compile_line: Optional[int] = None

    def to_dict(self) -> Dict:
        return asdict(self)


def _tokens(text: str) -> List[str]:
    return text.split()


def _lines(text: str) -> List[str]:
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    return lines


def _float_equal(a: str, b: str, eps: float) -> bool:
    if a == b:
        return True
    try:
        x, y = float(a), float(b)
    except ValueError:
        return False
    if math.isnan(x) or math.isnan(y):
        return False
    return abs(x - y) <= eps or abs(x - y) <= eps * max(abs(x), abs(y))


def compare(expected: str, actual: str, checker: str = "tokens") -> bool:
    checker = (checker or "tokens").strip().lower()
    if checker == "exact":
        return _lines(expected) == _lines(actual)
    if checker.startswith("float"):
        _, _, raw_eps = checker.partition(":")
        eps = float(raw_eps) if raw_eps else 1e-6
        exp, act = _tokens(expected), _tokens(actual)
        return len(exp) == len(act) and all(_float_equal(a, b, eps) for a, b in zip(exp, act))
    return _tokens(expected) == _tokens(actual)


def mismatch_kind(expected: str, actual: str) -> Optional[str]:
    """Classify "nearly correct" differences — a signal for diagnosing formatting errors.

    ``case`` (different capitalisation) · ``float_format`` (same numeric value, printed differently) · ``extra_output`` /
    ``missing_output`` (correct start but extra/missing output) · ``empty`` (printed nothing) · None (truly wrong).
    """
    exp, act = _tokens(expected), _tokens(actual)
    if not act and exp:
        return "empty"
    if [t.lower() for t in exp] == [t.lower() for t in act]:
        return "case"
    if len(exp) == len(act) and all(_float_equal(a, b, 1e-6) for a, b in zip(exp, act)):
        return "float_format"
    if len(act) > len(exp) and act[: len(exp)] == exp:
        return "extra_output"
    if len(act) < len(exp) and exp[: len(act)] == act:
        return "missing_output"
    return None


def first_difference(expected: str, actual: str) -> Tuple[int, Optional[str], Optional[str]]:
    """(position of the first differing token, expected token, received token) — for a compact display to the learner."""
    exp, act = _tokens(expected), _tokens(actual)
    for i, (a, b) in enumerate(zip(exp, act)):
        if a != b:
            return i, a, b
    n = min(len(exp), len(act))
    return n, (exp[n] if n < len(exp) else None), (act[n] if n < len(act) else None)


def grade(tests: List[JudgeCase], judge_response: Dict, checker: str = "tokens") -> Grading:
    compile_info = judge_response.get("compile") or {}
    if not compile_info.get("ok", True):
        return Grading(verdict=CE, passed=0, total=len(tests), time_ms=0, memory_kb=0,
                       compile_message=compile_info.get("message", ""), compile_line=compile_info.get("line"))

    by_id = {str(r.get("id")): r for r in judge_response.get("results", [])}
    outcomes: List[TestOutcome] = []
    for test in tests:
        raw = by_id.get(str(test.idx))
        if raw is None or raw.get("status") == "SKIPPED":
            continue
        status = raw.get("status")
        if status == "OK":
            verdict = AC if compare(test.expected, raw.get("stdout", ""), checker) else WA
        else:
            verdict = _RAW_TO_VERDICT.get(status, SE)
        note = mismatch_kind(test.expected, raw.get("stdout", "")) if verdict == WA else None
        outcomes.append(TestOutcome(
            idx=test.idx, verdict=verdict, time_ms=int(raw.get("time_ms") or 0),
            memory_kb=int(raw.get("memory_kb") or 0), tag=test.tag, is_sample=test.is_sample,
            stdout=raw.get("stdout", ""), stderr=raw.get("stderr", ""), note=note,
        ))

    passed = sum(1 for o in outcomes if o.verdict == AC)
    skipped = any((by_id.get(str(t.idx)) or {}).get("status") == "SKIPPED" for t in tests)
    missing = len(outcomes) < len(tests) and not skipped
    if missing or any(o.verdict == SE for o in outcomes):
        verdict = SE  # never blame the student for an infrastructure failure
    else:
        failing = next((o for o in outcomes if o.verdict != AC), None)
        verdict = failing.verdict if failing else (AC if outcomes and len(outcomes) == len(tests) else WA)
    return Grading(
        verdict=verdict, passed=passed, total=len(tests),
        time_ms=max((o.time_ms for o in outcomes), default=0),
        memory_kb=max((o.memory_kb for o in outcomes), default=0),
        tests=outcomes,
    )
