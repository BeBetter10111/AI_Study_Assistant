"""Checker (answer comparison, verdict) and deterministic error diagnosis, including finding counterexamples via differential testing."""
import pytest

from app.practice.checker import AC, CE, RE, SE, TLE, WA, JudgeCase, compare, grade, mismatch_kind
from app.practice.diagnosis import analyze_code, diagnose, find_counterexample, parse_traceback, size_schedule
from app.practice.judge_client import LocalJudgeClient


def test_compare_modes():
    assert compare("1 2\n3\n", "1   2 3")
    assert not compare("1 2", "1 3")
    assert compare("a\nb\n\n", "a  \nb", "exact")
    assert not compare("a b", "a\nb", "exact")
    assert compare("0.3333333", "0.33333334", "float:1e-6")
    assert not compare("0.33", "0.34", "float:1e-6")


@pytest.mark.parametrize("expected,actual,kind", [
    ("YES", "yes", "case"),
    ("0.5", "0.50", "float_format"),
    ("1 2", "1 2 3", "extra_output"),
    ("1 2 3", "1 2", "missing_output"),
    ("5", "", "empty"),
    ("5", "6", None),
])
def test_mismatch_kind(expected, actual, kind):
    assert mismatch_kind(expected, actual) == kind


TESTS = [
    JudgeCase(1, "1\n", "1\n", True, "sample"),
    JudgeCase(2, "2\n", "2\n", False, "edge"),
    JudgeCase(3, "3\n", "3\n", False, "large"),
]


def _resp(*items):
    return {"compile": {"ok": True}, "results": [
        {"id": str(i + 1), "status": s, "stdout": out, "stderr": err, "time_ms": 5, "memory_kb": 100}
        for i, (s, out, err) in enumerate(items)]}


def test_grade_verdicts():
    assert grade(TESTS, _resp(("OK", "1", ""), ("OK", "2", ""), ("OK", "3", ""))).verdict == AC
    g = grade(TESTS, _resp(("OK", "1", ""), ("OK", "9", ""), ("TLE", "", "")))
    assert (g.verdict, g.passed) == (WA, 1)
    assert grade(TESTS, _resp(("OK", "1", ""), ("SE", "", ""), ("OK", "3", ""))).verdict == SE
    # Results missing for some tests (judge hiccup) are a system error, never a wrong answer.
    assert grade(TESTS, _resp(("OK", "1", ""))).verdict == SE
    ce = grade(TESTS, {"compile": {"ok": False, "message": "SyntaxError", "line": 3}, "results": []})
    assert (ce.verdict, ce.compile_line) == (CE, 3)


def test_parse_traceback():
    stderr = ('Traceback (most recent call last):\n  File "main.py", line 4, in <module>\n'
              '    print(a[5])\nIndexError: list index out of range\n')
    info = parse_traceback(stderr)
    assert (info.type, info.line) == ("IndexError", 4)
    assert parse_traceback("") is None


def test_analyze_code_features():
    code = (
        "import sys\n"
        "def f(n):\n    return 1 if n < 2 else f(n - 1) + f(n - 2)\n"
        "n = int(input())\n"
        "for i in range(n):\n    x = input()\n    for j in range(n):\n        pass\n"
        "q = []\nwhile True:\n    q.pop(0)\n"
    )
    feat = analyze_code(code)
    assert feat["max_loop_depth"] == 2
    assert feat["recursive_functions"] == ["f"]
    assert feat["input_in_loop_line"] == 6
    assert feat["pop_front_in_loop_line"] == 11
    assert feat["while_true_lines"] == [10]
    assert analyze_code("def (")["parsed"] is False


def test_diagnose_edge_case_and_logic_basic():
    g = grade(TESTS, _resp(("OK", "1", ""), ("OK", "0", ""), ("OK", "3", "")))
    d = diagnose(g, "print(input())")
    assert d["category"] == "edge_case"
    assert d["failed_tags"] == {"edge": 1}

    g = grade(TESTS, _resp(("OK", "7", ""), ("OK", "2", ""), ("OK", "3", "")))
    assert diagnose(g, "print(7)")["category"] == "logic_basic"


def test_diagnose_complexity_with_nested_loops():
    g = grade(TESTS, _resp(("OK", "1", ""), ("OK", "2", ""), ("TLE", "", "")))
    code = "n = int(input())\nfor i in range(n):\n    for j in range(n):\n        pass\nprint(n)"
    d = diagnose(g, code)
    assert d["category"] == "complexity"
    assert "nested_loops:2" in d["signals"]
    assert 3 in d["suspect_lines"]


def test_diagnose_runtime_error_category_and_line():
    tb = 'Traceback (most recent call last):\n  File "main.py", line 2, in <module>\nZeroDivisionError: division by zero'
    g = grade(TESTS, _resp(("OK", "1", ""), ("RE", "", tb), ("OK", "3", "")))
    d = diagnose(g, "n = int(input())\nprint(10 // (n - 2))")
    assert d["category"] == "division_by_zero"
    assert d["suspect_lines"] == [2]
    assert g.verdict == RE


def test_diagnose_output_format():
    tests = [JudgeCase(1, "x\n", "YES\n", True, "sample")]
    g = grade(tests, _resp(("OK", "yes", "")))
    assert diagnose(g, "print('yes')")["category"] == "output_format"


def test_diagnose_slow_io_and_tle_verdict():
    g = grade(TESTS, _resp(("OK", "1", ""), ("OK", "2", ""), ("TLE", "", "")))
    d = diagnose(g, "n = int(input())\nfor _ in range(n):\n    input()\nprint(n)")
    assert d["category"] == "slow_io" and g.verdict == TLE


def test_size_schedule_prefers_small_inputs():
    sizes = size_schedule(12)
    assert len(sizes) == 12 and sizes == sorted(sizes)
    assert sum(1 for s in sizes if s <= 6) == 8 and sizes[0] == 1 and sizes.count(1) >= 2


def test_find_counterexample_returns_smallest_failing_input():
    reference = "import sys\nd = sys.stdin.read().split()\nprint(max(int(x) for x in d[1:]))\n"
    buggy = "import sys\nd = sys.stdin.read().split()\nprint(max([0] + [int(x) for x in d[1:]]))\n"  # all-negative bug
    generator = ("def generate(rng, size):\n    n = size\n"
                 "    return f\"{n}\\n{' '.join(str(rng.randint(-5, 1)) for _ in range(n))}\\n\"\n")
    ce = find_counterexample(LocalJudgeClient(), source=buggy, reference=reference, generator_code=generator,
                             checker="tokens", time_limit_ms=1000, memory_mb=128, runs=16, seed_text="t")
    assert ce is not None
    assert ce["verdict"] == WA
    assert ce["input"].split()[0] == "1"  # the smallest size that fails is a single element
    assert int(ce["expected"]) < 0 and ce["actual"].strip() == "0"


def test_find_counterexample_none_when_correct_or_no_generator():
    ref = "print(sum(map(int, input().split())))"
    gen = "def generate(rng, size):\n    return f'{rng.randint(1, 9)} {rng.randint(1, 9)}'\n"
    assert find_counterexample(LocalJudgeClient(), source=ref, reference=ref, generator_code=gen, checker="tokens",
                               time_limit_ms=1000, memory_mb=128, runs=6, seed_text="x") is None
    assert find_counterexample(LocalJudgeClient(), source=ref, reference=ref, generator_code="", checker="tokens",
                               time_limit_ms=1000, memory_mb=128, runs=6, seed_text="x") is None


def test_counterexample_search_handles_more_runs_than_one_judge_request():
    """The judge accepts at most 60 tests per request: larger budgets must be split, not silently fail."""
    reference = "import sys\nd = sys.stdin.read().split()\nprint(max(int(x) for x in d[1:]))\n"
    buggy = "import sys\nd = sys.stdin.read().split()\nprint(max([0] + [int(x) for x in d[1:]]))\n"
    generator = ("def generate(rng, size):\n    return f\"{size}\\n{' '.join(str(rng.randint(-5, 1)) "
                 "for _ in range(size))}\\n\"\n")
    ce = find_counterexample(LocalJudgeClient(), source=buggy, reference=reference, generator_code=generator,
                             checker="tokens", time_limit_ms=1000, memory_mb=128, runs=75, seed_text="big")
    assert ce is not None and ce["input"].split()[0] == "1"
