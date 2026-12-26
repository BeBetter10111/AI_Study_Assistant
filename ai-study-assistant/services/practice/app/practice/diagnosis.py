"""DETERMINISTIC error diagnosis (no LLM): read the test results + traceback + AST of the submission to recognise the error pattern.

The output is structured data; the LLM (``app.practice.hints``) only PHRASES it as a hint. This way hints always
stay grounded in real evidence (which test failed, which line errored, which counterexample), and a hint is still available when the LLM cannot run.

Smallest counterexample (``find_counterexample``): if the problem has ``generator_code``, generate many SMALL RANDOM inputs,
run both the submission and the reference solution in the sandbox, and take the shortest input that gives different results. This is how to
"shrink the failing input by comparing against the reference solution" without leaking hidden tests.
"""
from __future__ import annotations

import ast
import hashlib
import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.practice.checker import AC, CE, MLE, OLE, RE, SE, TLE, WA, Grading, compare

logger = logging.getLogger(__name__)

EDGE_TAGS = {"edge", "min", "empty", "single", "boundary", "zero", "negative", "special"}
LARGE_TAGS = {"large", "max", "stress"}

# Friendly headline per category (shown for free, without spending a hint).
HEADLINES = {
    "syntax": "The code can't run because of a syntax error.",
    "index_out_of_range": "The program accesses an index outside the list/string.",
    "division_by_zero": "The program divides by zero in some cases.",
    "recursion_depth": "Recursion is too deep.",
    "input_parsing": "The way the input is read doesn't match the problem's format.",
    "reads_too_much_input": "The program reads more lines than the input actually has.",
    "missing_key": "Accesses a key that doesn't exist in the dict.",
    "type_or_name": "Wrong data type used, or a variable/function name that isn't defined.",
    "runtime_other": "The program hit an error while running.",
    "complexity": "The algorithm is on the right track but too slow for large inputs.",
    "slow_io": "Reading/writing data is slow for large inputs.",
    "infinite_loop": "The program seems to loop forever or wait for input that doesn't exist.",
    "memory": "The program uses too much memory.",
    "output_flood": "The program prints too much data (possibly looping forever).",
    "output_format": "The result is almost right but the printed format doesn't match the requirement.",
    "logic_basic": "The result is wrong even on the sample — re-check the main idea.",
    "edge_case": "Correct for ordinary cases but wrong on edge cases.",
    "large_input_logic": "Wrong when the input values/size are large.",
    "logic_hidden": "Correct on the sample but wrong on some hidden tests.",
    "system": "The judge hit a problem — this submission doesn't count.",
    "accepted": "Correct!",
}

_RUNTIME_MAP = {
    "IndexError": "index_out_of_range",
    "ZeroDivisionError": "division_by_zero",
    "RecursionError": "recursion_depth",
    "EOFError": "reads_too_much_input",
    "KeyError": "missing_key",
    "TypeError": "type_or_name",
    "NameError": "type_or_name",
    "UnboundLocalError": "type_or_name",
    "AttributeError": "type_or_name",
}
_TRACE_LINE = re.compile(r'File "(?:/sandbox/)?main\.py", line (\d+)')
_EXC_LINE = re.compile(r"^(\w+(?:Error|Exception|Exit)?)(?::\s*(.*))?$")


@dataclass
class ErrorInfo:
    type: str
    message: str
    line: Optional[int]


def parse_traceback(stderr: str) -> Optional[ErrorInfo]:
    if not stderr or "Traceback" not in stderr:
        return None
    lines = [line for line in stderr.strip().splitlines() if line.strip()]
    line_numbers = _TRACE_LINE.findall(stderr)
    for raw in reversed(lines):
        match = _EXC_LINE.match(raw.strip())
        if match and not raw.startswith(" "):
            return ErrorInfo(
                type=match.group(1), message=(match.group(2) or "")[:200],
                line=int(line_numbers[-1]) if line_numbers else None,
            )
    return None


def _runtime_category(error: Optional[ErrorInfo], signal_num: Optional[int], features: Dict) -> str:
    if error is None:
        if signal_num == 11 and features.get("recursive_functions"):  # SIGSEGV after raising the recursion limit
            return "recursion_depth"
        return "runtime_other"
    if error.type == "ValueError" and re.search(r"invalid literal|unpack|could not convert", error.message):
        return "input_parsing"
    return _RUNTIME_MAP.get(error.type, "runtime_other")


# ------------------------------------------------------------------------------------------------------------
# Static analysis (ast.parse never executes the code)
# ------------------------------------------------------------------------------------------------------------

class _Visitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.depth = 0
        self.max_depth = 0
        self.deepest_loop_line: Optional[int] = None
        self.functions: Dict[str, ast.AST] = {}
        self.calls_by_function: Dict[str, set] = {}
        self._current_function: List[str] = []
        self.input_in_loop: Optional[int] = None
        self.pop_front_in_loop: Optional[int] = None
        self.sort_in_loop: Optional[int] = None
        self.str_concat_in_loop: Optional[int] = None
        self.uses_sys_stdin = False
        self.has_print = False
        self.memo = False
        self.while_true_lines: List[int] = []

    def _loop(self, node):
        self.depth += 1
        if self.depth > self.max_depth:
            self.max_depth, self.deepest_loop_line = self.depth, node.lineno
        self.generic_visit(node)
        self.depth -= 1

    def visit_For(self, node):
        self._loop(node)

    def visit_While(self, node):
        if isinstance(node.test, ast.Constant) and node.test.value is True:
            self.while_true_lines.append(node.lineno)
        self._loop(node)

    def visit_comprehension(self, node):
        self.generic_visit(node)

    def visit_ListComp(self, node):
        self._loop(node)

    visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_ListComp

    def visit_FunctionDef(self, node):
        self.functions[node.name] = node
        for dec in node.decorator_list:
            name = getattr(dec, "id", None) or getattr(getattr(dec, "func", None), "id", None) \
                or getattr(dec, "attr", None) or getattr(getattr(dec, "func", None), "attr", None)
            if name in ("lru_cache", "cache"):
                self.memo = True
        self._current_function.append(node.name)
        saved_depth, self.depth = self.depth, 0
        self.generic_visit(node)
        self.depth = saved_depth
        self._current_function.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        func = node.func
        name = getattr(func, "id", None)
        attr = getattr(func, "attr", None)
        if self._current_function and name:
            self.calls_by_function.setdefault(self._current_function[-1], set()).add(name)
        if name == "print":
            self.has_print = True
        if self.depth > 0:
            if name == "input" and self.input_in_loop is None:
                self.input_in_loop = node.lineno
            if attr == "pop" and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 0:
                self.pop_front_in_loop = self.pop_front_in_loop or node.lineno
            if attr == "insert" and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 0:
                self.pop_front_in_loop = self.pop_front_in_loop or node.lineno
            if (attr == "sort" or name == "sorted") and self.sort_in_loop is None:
                self.sort_in_loop = node.lineno
        self.generic_visit(node)

    def visit_Attribute(self, node):
        if node.attr in ("stdin", "stdout") and getattr(node.value, "id", None) == "sys":
            self.uses_sys_stdin = True
        self.generic_visit(node)

    def visit_AugAssign(self, node):
        if self.depth > 0 and isinstance(node.op, ast.Add) and isinstance(node.value, (ast.Constant, ast.JoinedStr)):
            if isinstance(getattr(node.value, "value", None), str) or isinstance(node.value, ast.JoinedStr):
                self.str_concat_in_loop = self.str_concat_in_loop or node.lineno
        self.generic_visit(node)


def analyze_code(source: str) -> Dict[str, Any]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return {"parsed": False}
    v = _Visitor()
    v.visit(tree)
    recursive = sorted(name for name, calls in v.calls_by_function.items() if name in calls)
    return {
        "parsed": True,
        "max_loop_depth": v.max_depth,
        "deepest_loop_line": v.deepest_loop_line,
        "recursive_functions": recursive,
        "memoized": v.memo,
        "input_in_loop_line": v.input_in_loop,
        "uses_sys_stdin": v.uses_sys_stdin,
        "pop_front_in_loop_line": v.pop_front_in_loop,
        "sort_in_loop_line": v.sort_in_loop,
        "str_concat_in_loop_line": v.str_concat_in_loop,
        "while_true_lines": v.while_true_lines[:5],
        "has_print": v.has_print,
        "lines": source.count("\n") + 1,
    }


# ------------------------------------------------------------------------------------------------------------
# Classification
# ------------------------------------------------------------------------------------------------------------

def diagnose(grading: Grading, source: str) -> Dict[str, Any]:
    features = analyze_code(source)
    base: Dict[str, Any] = {
        "category": "accepted", "signals": [], "failed_tags": {}, "first_failure": None,
        "error": None, "suspect_lines": [], "ast": features, "counterexample": None,
    }
    if grading.verdict == AC:
        base["headline"] = HEADLINES["accepted"]
        return base
    if grading.verdict == SE:
        base.update(category="system", headline=HEADLINES["system"])
        return base
    if grading.verdict == CE:
        base.update(category="syntax", headline=HEADLINES["syntax"],
                    error={"type": "SyntaxError", "message": grading.compile_message, "line": grading.compile_line},
                    suspect_lines=[grading.compile_line] if grading.compile_line else [])
        return base

    failures = [t for t in grading.tests if t.verdict != AC]
    first = failures[0]
    failed_tags: Dict[str, int] = {}
    for t in failures:
        failed_tags[t.tag] = failed_tags.get(t.tag, 0) + 1
    passed_tags = {t.tag for t in grading.tests if t.verdict == AC}
    sample_failed = any(t.is_sample for t in failures)
    only_edge = all(t.tag in EDGE_TAGS for t in failures)
    only_large = all(t.tag in LARGE_TAGS for t in failures)

    signals: List[str] = []
    suspect: List[int] = []
    error_info: Optional[ErrorInfo] = None
    category = "logic_hidden"

    if first.verdict == RE:
        error_info = parse_traceback(first.stderr)
        category = _runtime_category(error_info, None, features)
        if error_info and error_info.line:
            suspect.append(error_info.line)
    elif first.verdict == TLE:
        small_tle = any(t.verdict == TLE and t.tag not in LARGE_TAGS for t in failures)
        if small_tle and features.get("while_true_lines"):
            category = "infinite_loop"
            suspect += features["while_true_lines"][:2]
        elif small_tle and not only_large:
            category = "infinite_loop" if sample_failed else "complexity"
        elif features.get("input_in_loop_line") and not features.get("uses_sys_stdin"):
            category = "slow_io"
            suspect.append(features["input_in_loop_line"])
        else:
            category = "complexity"
        if features.get("max_loop_depth", 0) >= 2:
            signals.append(f"nested_loops:{features['max_loop_depth']}")
            if features.get("deepest_loop_line"):
                suspect.append(features["deepest_loop_line"])
        if features.get("recursive_functions") and not features.get("memoized"):
            signals.append("recursion_without_memo")
        for key, code in (("pop_front_in_loop_line", "pop_front_in_loop"), ("sort_in_loop_line", "sort_in_loop"),
                          ("str_concat_in_loop_line", "str_concat_in_loop")):
            if features.get(key):
                signals.append(code)
                suspect.append(features[key])
    elif first.verdict == MLE:
        category = "memory"
    elif first.verdict == OLE:
        category = "output_flood"
        suspect += features.get("while_true_lines", [])[:2]
    elif first.verdict == WA:
        format_notes = {t.note for t in failures if t.note}
        if format_notes and all(t.note for t in failures):
            category = "output_format"
            signals += sorted(f"format:{n}" for n in format_notes)
        elif sample_failed:
            category = "logic_basic"
        elif only_edge:
            category = "edge_case"
        elif only_large and passed_tags:
            category = "large_input_logic"
        else:
            category = "logic_hidden"

    if not features.get("has_print", True) and features.get("parsed"):
        signals.append("no_print")

    base.update(
        category=category,
        headline=HEADLINES.get(category, HEADLINES["runtime_other"]),
        signals=signals,
        failed_tags=failed_tags,
        first_failure={"idx": first.idx, "verdict": first.verdict, "tag": first.tag, "is_sample": first.is_sample},
        error=error_info.__dict__ if error_info else None,
        suspect_lines=sorted({line for line in suspect if line}),
    )
    return base


# ------------------------------------------------------------------------------------------------------------
# Differential testing: smallest input on which the submission disagrees with the reference solution
# ------------------------------------------------------------------------------------------------------------

GENERATOR_WRAPPER = """
{generator}

import random as _random, sys as _sys
_seed, _size = map(int, _sys.stdin.read().split())
_data = str(generate(_random.Random(_seed), _size))
_sys.stdout.write(_data if _data.endswith("\\n") else _data + "\\n")
"""


def size_schedule(runs: int) -> List[int]:
    """Input sizes for differential testing, increasing.

    Two thirds of the budget go to VERY small inputs (1..6) repeated with different seeds: edge-case bugs usually show up with only a few
    elements, and a small counterexample is easy to trace by hand. The rest grows quickly to catch bugs that only appear at larger sizes.
    (Simulated with the "maximum subarray sum" problem + the bug of forgetting the all-negative case: the old schedule 1,1,2,2,... missed 11%
    with 24 runs; this schedule misses ~0.5% with 40 runs.)
    """
    tiny = max(1, (runs * 2) // 3)
    sizes = [1 + (i % 6) for i in range(tiny)]
    size = 7
    while len(sizes) < runs:
        sizes.append(size)
        size = int(size * 1.5) + 1
    return sorted(sizes[:runs])


JUDGE_BATCH = 50  # the judge accepts at most 60 tests per request


def execute_batched(judge, *, source: str, tests: List[Dict[str, str]], **kwargs) -> Dict:
    """``judge.execute`` for any number of tests: split into batches and merge the results (stop at the first batch on a compile error)."""
    merged: Dict = {"compile": {"ok": True, "message": "", "line": None}, "results": []}
    for start in range(0, len(tests), JUDGE_BATCH):
        part = judge.execute(source=source, tests=tests[start:start + JUDGE_BATCH], **kwargs)
        if not part.get("compile", {}).get("ok", False):
            return part
        merged["results"] += part.get("results", [])
    return merged


def generate_inputs(judge, generator_code: str, runs: int, seed_text: str, memory_mb: int = 256) -> List[str]:
    base = int(hashlib.sha256(seed_text.encode()).hexdigest()[:8], 16)
    tests = [{"id": str(i), "input": f"{base + i} {size}\n"} for i, size in enumerate(size_schedule(runs))]
    response = execute_batched(judge, source=GENERATOR_WRAPPER.format(generator=generator_code), tests=tests,
                             time_limit_ms=2000, memory_mb=memory_mb, output_limit_kb=256)
    if not response.get("compile", {}).get("ok", False):
        return []
    inputs = []
    seen = set()
    for res in response.get("results", []):
        if res.get("status") == "OK" and res.get("stdout", "").strip() and res["stdout"] not in seen:
            seen.add(res["stdout"])
            inputs.append(res["stdout"])
    return inputs


def find_counterexample(judge, *, source: str, reference: str, generator_code: str, checker: str,
                        time_limit_ms: int, memory_mb: int, runs: int, seed_text: str) -> Optional[Dict[str, str]]:
    """Return ``{"input", "expected", "actual", "verdict"}`` for the SHORTEST input on which the two programs differ."""
    if not generator_code or runs <= 0:
        return None
    try:
        inputs = generate_inputs(judge, generator_code, runs, seed_text, memory_mb)
        if not inputs:
            return None
        tests = [{"id": str(i), "input": text} for i, text in enumerate(inputs)]
        ref = execute_batched(judge, source=reference, tests=tests, time_limit_ms=time_limit_ms * 2,
                              memory_mb=memory_mb)
        mine = execute_batched(judge, source=source, tests=tests, time_limit_ms=time_limit_ms, memory_mb=memory_mb)
    except Exception:  # noqa: BLE001 - a hint helper must never fail the verdict
        logger.warning("Counterexample search failed", exc_info=True)
        return None
    if not mine.get("compile", {}).get("ok", False):
        return None
    ref_by_id = {r["id"]: r for r in ref.get("results", [])}
    candidates = []
    for res in mine.get("results", []):
        expected = ref_by_id.get(res["id"])
        if not expected or expected.get("status") != "OK":
            continue  # the generator produced something the reference cannot handle: ignore it
        if res.get("status") == "OK" and compare(expected["stdout"], res.get("stdout", ""), checker):
            continue
        verdict = WA if res.get("status") == "OK" else {"TLE": TLE, "MLE": MLE, "RE": RE, "OLE": OLE}.get(
            res.get("status"), SE)
        if verdict == SE:
            continue
        text = inputs[int(res["id"])]
        error = parse_traceback(res.get("stderr", "")) if verdict == RE else None
        candidates.append((len(text), text, expected["stdout"], res.get("stdout", ""), verdict, error))
    if not candidates:
        return None
    _, text, expected_out, actual_out, verdict, error = min(candidates, key=lambda c: c[0])
    return {
        "input": text[:2000],
        "expected": expected_out[:2000],
        "actual": actual_out[:2000],
        "verdict": verdict,
        "error": error.__dict__ if error else None,
    }
