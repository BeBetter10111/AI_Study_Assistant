"""Laddered hints: diagnosis (deterministic) -> LLM phrasing -> guard against leaking the solution -> (if needed) template.

Level 1 "Approach"   — kind of problem + concept to review; no line numbers, no concrete input.
Level 2 "Location"      — suspicious code + type of failing test + why.
Level 3 "Counterexample"  — smallest input that breaks the solution (found by comparing with the reference solution) to trace by hand.
Levels 1–2 also cite the learner's uploaded documents when a passage is relevant (``app.practice.materials``, RAG).

The LLM is NOT shown the reference solution (reducing the risk of a leak). The guard still compares the hint with the reference solution in case the LLM writes
the correct solution itself. The number of levels opened is factored into the RL reward when assessing level (``app.practice.level``).
"""
from __future__ import annotations

import io
import json
import logging
import re
import tokenize
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Set, Tuple

from app.practice.materials import citation_block, prompt_block

logger = logging.getLogger(__name__)

MAX_LEVEL = 3
LEVEL_NAMES = {1: "Approach", 2: "Location", 3: "Counterexample"}
MAX_HINT_CHARS = 900
SHINGLE = 6
MAX_LEAKED_SHINGLES = 1


# ------------------------------------------------------------------------------------------------------------
# Deterministic templates (used when the LLM is disabled, fails, or its hint is rejected by the guard)
# ------------------------------------------------------------------------------------------------------------

_L1 = {
    "syntax": "Read the syntax error message carefully: it's usually a missing `:`, an unclosed bracket or uneven indentation.",
    "index_out_of_range": "Re-check the indices when accessing a list/string: valid indices run from 0 to len - 1. "
                          "Are the cases of an empty list or a single element handled?",
    "division_by_zero": "Is there any division or modulo whose denominator could be 0 for some valid input?",
    "recursion_depth": "Your recursion goes too deep. Think about switching to a loop, or reducing the number of call levels.",
    "input_parsing": "Compare each input line in the statement with how you read it: how many numbers are on each line, "
                     "does any line hold several values separated by spaces?",
    "reads_too_much_input": "You are calling input() more times than there are actual lines. Re-count the lines the statement gives.",
    "missing_key": "Before reading dict[key], are you sure the key exists? Think about get() or a default value.",
    "type_or_name": "Check the data types (string or number?) and whether variable/function names are defined before use.",
    "runtime_other": "The program stopped midway because of a runtime error. Try running the sample on your machine to see the error.",
    "complexity": "The idea may be right but the number of operations grows too fast with the input size. "
                  "Estimate the complexity and look for ways to avoid repeated work.",
    "slow_io": "With large input, calling input() line by line in a loop is slow. Look into reading the whole input at once.",
    "infinite_loop": "Is there a loop whose stop condition might never happen? Or are you waiting to read "
                     "more data that doesn't exist?",
    "memory": "You are storing more data than necessary. Could you keep only the part you actually use?",
    "output_flood": "The program prints a huge amount — is there a print inside a loop that never stops?",
    "output_format": "Almost there! Compare how you print with the Output format section: capitalisation, number of digits "
                     "after the decimal point, number of lines printed.",
    "logic_basic": "Try working out the sample's result by hand following exactly the steps of your code — where does it differ from what the problem asks?",
    "edge_case": "Your solution is right for ordinary cases. List the edge cases: smallest value, largest value, "
                 "a single element, equal elements...",
    "large_input_logic": "Your solution fails on large inputs. Is there an assumption that only holds for small numbers (for example using floats, "
                         "a hard limit in the code)?",
    "logic_hidden": "Your solution passes the sample but not every case. Come up with a few more tests different from the sample.",
}

_L2_TAG_TEXT = {
    "edge": "edge test", "min": "smallest-value test", "max": "largest-value test", "large": "large test",
    "single": "single-element test", "empty": "empty test", "zero": "test with zero", "negative": "test with negatives",
    "random": "random test", "basic": "basic test", "sample": "sample case", "special": "special test",
}


def _tags_text(failed_tags: Dict[str, int]) -> str:
    parts = [f"{count} {_L2_TAG_TEXT.get(tag, 'test ' + tag)}" for tag, count in failed_tags.items()]
    return ", ".join(parts) if parts else "some tests"


def template_hint(diagnosis: Dict, level: int) -> str:
    category = diagnosis.get("category", "logic_hidden")
    if level <= 1:
        return _L1.get(category, _L1["logic_hidden"])
    if level == 2:
        pieces = [f"Your solution fails on {_tags_text(diagnosis.get('failed_tags') or {})}."]
        error = diagnosis.get("error")
        if error and error.get("type"):
            where = f" at line {error['line']}" if error.get("line") else ""
            pieces.append(f"Error `{error['type']}`{where}: {error.get('message') or ''}".rstrip(": "))
        lines = diagnosis.get("suspect_lines") or []
        if lines:
            pieces.append("Take a close look at line(s) " + ", ".join(str(x) for x in lines[:3]) + " in your code.")
        signals = diagnosis.get("signals") or []
        if any(s.startswith("nested_loops") for s in signals):
            pieces.append("Nested loops make the number of operations grow with the square of the input size.")
        if "recursion_without_memo" in signals:
            pieces.append("The recursive function recomputes the same value many times.")
        if "pop_front_in_loop" in signals:
            pieces.append("pop(0)/insert(0, ...) on a list costs O(n) each time.")
        pieces.append("What happens with that code on the type of test above?" if lines else
                      "Create a small input of the test type above and trace your code by hand: is the result correct?")
        return " ".join(pieces)
    ce = diagnosis.get("counterexample")
    if ce:
        return ("Trace your code by hand on the counterexample below and compare step by step with the expected result. "
                "Which step gives a different value?")
    return ("Couldn't automatically find a small counterexample for this problem. Create a small input of the type "
            f"{_tags_text(diagnosis.get('failed_tags') or {})} and try it.")


def counterexample_block(diagnosis: Dict) -> str:
    ce = diagnosis.get("counterexample")
    if not ce:
        return ""
    actual = ce.get("actual") or "(printed nothing)"
    if ce.get("verdict") == "RE" and ce.get("error"):
        actual = f"(error {ce['error'].get('type')}: {ce['error'].get('message', '')})"
    elif ce.get("verdict") not in (None, "WA"):
        actual = f"({ce['verdict']})"
    return (
        "\n\n**Smallest counterexample**\n\nInput:\n```\n" + ce["input"].rstrip() + "\n```\n"
        "Expected output:\n```\n" + ce["expected"].rstrip() + "\n```\n"
        "Your code printed:\n```\n" + actual.rstrip() + "\n```"
    )


# ------------------------------------------------------------------------------------------------------------
# Guard: reject hints that hand out (part of) the solution
# ------------------------------------------------------------------------------------------------------------

_CODE_LINE = re.compile(r"^\s*(def |class |for |while |if |elif |else:|return |import |from \S+ import|print\()")
_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
_FORBIDDEN = re.compile(r"reference solution|full answer|complete code as follows|lời giải mẫu|đáp án đầy đủ|code hoàn chỉnh như sau", re.IGNORECASE)


def _code_tokens(text: str) -> List[str]:
    try:
        return [t.string for t in tokenize.generate_tokens(io.StringIO(text).readline)
                if t.type in (tokenize.NAME, tokenize.OP, tokenize.NUMBER, tokenize.STRING)]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return re.findall(r"\w+|[^\w\s]", text)


def _shingles(tokens: List[str], n: int = SHINGLE) -> Set[Tuple[str, ...]]:
    return {tuple(tokens[i:i + n]) for i in range(max(0, len(tokens) - n + 1))}


@dataclass
class GuardResult:
    ok: bool
    reason: str = ""


def guard_hint(hint: str, reference_solution: str, student_code: str) -> GuardResult:
    if not hint.strip():
        return GuardResult(False, "empty")
    if len(hint) > MAX_HINT_CHARS:
        return GuardResult(False, "too_long")
    if _FORBIDDEN.search(hint):
        return GuardResult(False, "mentions_solution")
    for block in _FENCE.findall(hint):
        if len([line for line in block.splitlines() if line.strip()]) > 2:
            return GuardResult(False, "code_block")
    code_like = [line for line in hint.splitlines() if _CODE_LINE.match(line)]
    if len(code_like) > 2:
        return GuardResult(False, "code_lines")
    leaked = _shingles(_code_tokens(hint)) & _shingles(_code_tokens(reference_solution))
    leaked -= _shingles(_code_tokens(student_code))  # quoting the student's own code is fine
    if len(leaked) > MAX_LEAKED_SHINGLES:
        return GuardResult(False, "overlaps_reference")
    return GuardResult(True)


# ------------------------------------------------------------------------------------------------------------
# LLM phrasing
# ------------------------------------------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "You are a Python programming teaching assistant for a student club. Task: write ONE hint that helps the learner "
    "fix their own solution. Mandatory rules:\n"
    "- Write in English, at most 4 sentences, in a friendly tone.\n"
    "- Do NOT write the solution, do NOT write a function or complete code. If you need to point at the spot, quote at most "
    "one short line of code in backticks.\n"
    "- Rely only on the EVIDENCE provided; do not invent tests or errors.\n"
    "- End with a guiding question so the learner can think it through."
)

LEVEL_INSTRUCTIONS = {
    1: "Level 1 - Approach: state the kind of problem and the concept to review. Do NOT give line numbers, do NOT give a concrete input.",
    2: "Level 2 - Location: point to the suspicious line/section of code and the kind of test that fails, and explain why that part may be wrong.",
    3: "Level 3 - Counterexample: guide the learner to trace their own code by hand on the given counterexample to see where it goes wrong. "
       "No need to copy the counterexample (the system shows it below).",
}


def evidence_for_level(diagnosis: Dict, level: int) -> Dict:
    evidence = {
        "loai_van_de": diagnosis.get("category"),
        "tom_tat": diagnosis.get("headline"),
        "tin_hieu": diagnosis.get("signals"),
        "so_test_sai_theo_loai": diagnosis.get("failed_tags"),
    }
    if level >= 2:
        evidence["loi_khi_chay"] = diagnosis.get("error")
        evidence["dong_dang_nghi"] = diagnosis.get("suspect_lines")
        evidence["test_sai_dau_tien"] = diagnosis.get("first_failure")
    if level >= 3 and diagnosis.get("counterexample"):
        ce = diagnosis["counterexample"]
        evidence["phan_vi_du"] = {"dau_vao": ce["input"][:400], "ket_qua_dung": ce["expected"][:200],
                                  "code_in_ra": (ce.get("actual") or "")[:200], "verdict": ce.get("verdict")}
    return evidence


def numbered(code: str, max_lines: int = 120) -> str:
    lines = code.splitlines()[:max_lines]
    return "\n".join(f"{i + 1:>3}| {line}" for i, line in enumerate(lines))


def build_prompt(problem_title: str, statement: str, code: str, diagnosis: Dict, level: int,
                 previous_hints: List[str], material: str = "") -> str:
    previous = "\n".join(f"- {h[:300]}" for h in previous_hints) or "(none yet)"
    material_part = (
        "THE LEARNER'S OWN STUDY MATERIAL (use only if truly relevant; when you do, suggest they re-read passage [number] "
        f"accordingly, do NOT copy it verbatim):\n{material}\n\n" if material else ""
    )
    return (
        f"{LEVEL_INSTRUCTIONS[level]}\n\n"
        f"PROBLEM: {problem_title}\n{statement[:1500]}\n\n"
        f"LEARNER'S CODE (with line numbers):\n{numbered(code)}\n\n"
        f"EVIDENCE FROM THE JUDGE:\n{json.dumps(evidence_for_level(diagnosis, level), ensure_ascii=False)}\n\n"
        f"{material_part}"
        f"HINTS ALREADY GIVEN (do not repeat them):\n{previous}\n\n"
        "Write the hint:"
    )


LLMCall = Callable[[str, str], str]  # (prompt, system_prompt) -> text


@dataclass
class HintResult:
    content: str
    source: str           # "llm" | "template"
    guard_reason: str = ""


def produce_hint(
    *,
    problem_title: str,
    statement: str,
    reference_solution: str,
    code: str,
    diagnosis: Dict,
    level: int,
    previous_hints: List[str],
    llm: Optional[LLMCall],
    materials: Optional[List[Dict]] = None,
) -> HintResult:
    """LLM writes -> guard; if rejected, retry ONCE with the reason, then fall back to the template.

    ``materials``: passages from the learner's own documents (filtered for relevance) — put in the prompt and cited at the end.
    """
    level = max(1, min(MAX_LEVEL, level))
    materials = materials if level <= 2 else []
    tail = counterexample_block(diagnosis) if level == 3 else citation_block(materials or [])
    reason = ""
    if llm is not None:
        prompt = build_prompt(problem_title, statement, code, diagnosis, level, previous_hints,
                              prompt_block(materials) if materials else "")
        for attempt in range(2):
            try:
                text = (llm(prompt, SYSTEM_PROMPT) or "").strip()
            except Exception as exc:  # noqa: BLE001 - fall back to the template
                logger.warning("Hint LLM failed: %s", exc)
                reason = "llm_error"
                break
            verdict = guard_hint(text, reference_solution, code)
            if verdict.ok:
                return HintResult(text + tail, "llm")
            reason = verdict.reason
            logger.info("Hint rejected by guard (%s), attempt %d", reason, attempt + 1)
            prompt += (f"\n\nThe previous hint was rejected because: {reason}. Rewrite it SHORTER, with absolutely no code, "
                       "and without revealing how to solve it.")
    return HintResult(template_hint(diagnosis, level) + tail, "template", reason)
