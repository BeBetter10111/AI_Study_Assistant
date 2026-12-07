"""Judge runner: classifies real execution results (subprocess) + nsjail when available (set JUDGE_TEST_NSJAIL=/path/to/nsjail)."""
import os
import signal

import pytest

from judge.runner import (
    MLE,
    OK,
    OLE,
    RE,
    TLE,
    Limits,
    NsjailRunner,
    RequestError,
    SubprocessRunner,
    classify,
    execute,
)

LIMITS = dict(time_limit_ms=1000, memory_mb=128, output_limit_kb=64)


def run(source, stdin="", runner=None):
    out = execute(language="python", source=source, tests=[{"id": "1", "input": stdin}],
                  runner=runner or SubprocessRunner(), **LIMITS)
    return out


def status(source, stdin="", runner=None):
    out = run(source, stdin, runner)
    assert out["compile"]["ok"], out
    return out["results"][0]


def test_ok_reads_stdin_and_prints_unicode():
    res = status("a, b = map(int, input().split())\nprint(a + b, 'Xin chào')", "2 3\n")
    assert res["status"] == OK
    assert res["stdout"] == "5 Xin chào\n"


def test_syntax_error_is_reported_without_running():
    out = run("print(")
    assert out["compile"]["ok"] is False
    assert out["compile"]["line"] == 1
    assert out["results"] == []


@pytest.mark.parametrize("source,expected", [
    ("while True:\n    pass", TLE),
    ("import time\ntime.sleep(5)", TLE),
    ("x = [0] * (400 * 1024 * 1024)", MLE),
    ("a = [1]\nprint(a[3])", RE),
    ("import sys\nsys.exit(3)", RE),
    ("while True:\n    print('x' * 1000)", OLE),
])
def test_failure_classification(source, expected):
    assert status(source)["status"] == expected


def test_runtime_error_keeps_traceback_tail():
    res = status("def f(xs):\n    return xs[10]\nf([])")
    assert res["status"] == RE
    assert "IndexError" in res["stderr"]


def test_request_validation():
    with pytest.raises(RequestError):
        execute(language="cobol", source="x", tests=[{"id": "1", "input": ""}], runner=SubprocessRunner(), **LIMITS)
    with pytest.raises(RequestError):
        execute(language="python", source="x" * 70000, tests=[{"id": "1", "input": ""}],
                runner=SubprocessRunner(), **LIMITS)
    with pytest.raises(RequestError):
        execute(language="python", source="pass", tests=[], runner=SubprocessRunner(), **LIMITS)


def test_stop_on_first_failure_skips_remaining_tests():
    out = execute(language="python", source="n = int(input())\nprint(10 // n)",
                  tests=[{"id": "a", "input": "0\n"}, {"id": "b", "input": "2\n"}],
                  runner=SubprocessRunner(), stop_on_first_failure=True, **LIMITS)
    assert [r["status"] for r in out["results"]] == [RE, "SKIPPED"]


def test_classify_priorities():
    limits = Limits(1000, 64, 16)
    base = dict(killed_by_wall=False, sig=None, exit_code=0, cpu_ms=10, memory_kb=1000, stdout_bytes=10,
                stderr_text="", limits=limits)
    assert classify(**base) == OK
    assert classify(**{**base, "sig": signal.SIGXFSZ, "cpu_ms": 5000}) == OLE
    assert classify(**{**base, "cpu_ms": 1001}) == TLE
    assert classify(**{**base, "memory_kb": 65 * 1024}) == MLE
    assert classify(**{**base, "exit_code": 1}) == RE
    assert classify(**{**base, "killed_by_wall": True}) == TLE


NSJAIL = os.getenv("JUDGE_TEST_NSJAIL")


@pytest.mark.skipif(not NSJAIL, reason="set JUDGE_TEST_NSJAIL=/path/to/nsjail to run sandbox isolation tests")
@pytest.mark.parametrize("source,expect_status,forbidden", [
    ("print(open('/etc/passwd').read())", RE, "root:"),
    ("import socket\ns = socket.socket()\ns.settimeout(2)\ns.connect(('1.1.1.1', 80))\nprint('CONNECTED')", RE,
     "CONNECTED"),
    ("open('/sandbox/x', 'w').write('hi')\nprint('WROTE')", RE, "WROTE"),
    # A fork bomb is stopped either by the process limit (RE) or, on a loaded machine, by the CPU limit (TLE).
    ("import os\nfor _ in range(300):\n    os.fork()", (RE, TLE), None),
])
def test_nsjail_blocks_escape_attempts(source, expect_status, forbidden):
    res = status(source, runner=NsjailRunner(nsjail_path=NSJAIL))
    assert res["status"] in (expect_status if isinstance(expect_status, tuple) else (expect_status,))
    if forbidden:
        assert forbidden not in res["stdout"]


@pytest.mark.skipif(not NSJAIL, reason="set JUDGE_TEST_NSJAIL=/path/to/nsjail")
def test_nsjail_ok_and_tle():
    runner = NsjailRunner(nsjail_path=NSJAIL)
    assert status("print(sum(map(int, input().split())))", "4 5\n", runner)["stdout"] == "9\n"
    assert status("while True: pass", runner=runner)["status"] == TLE
