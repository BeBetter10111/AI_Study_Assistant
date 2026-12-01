"""The LLM agents of the problem-authoring pipeline. Each agent = a role + prompt + output schema (structured JSON).

``StructuredLLM`` is injected (default ``llm_engine.generate_structured_output``) so tests can swap in a fake agent.
"""
from __future__ import annotations

import json
from typing import Callable, Dict, List, Literal, Type

from pydantic import BaseModel, Field

StructuredLLM = Callable[[str, Type[BaseModel], float], Dict]


# ------------------------------------------------------------------------------------------------------------
# Output schemas
# ------------------------------------------------------------------------------------------------------------

class SampleIO(BaseModel):
    input: str
    output: str


class ProblemDraft(BaseModel):
    title: str = Field(max_length=120)
    statement_md: str
    input_format: str
    output_format: str
    constraints_md: str
    topics: List[str] = Field(default_factory=list, max_length=5)
    samples: List[SampleIO] = Field(min_length=1, max_length=3)


class SolutionDraft(BaseModel):
    approach: str
    complexity: str
    code: str


class EdgeCase(BaseModel):
    input: str
    tag: Literal["edge", "min", "max", "single", "zero", "negative", "special"]
    why: str


class CasePlan(BaseModel):
    edge_cases: List[EdgeCase] = Field(min_length=3, max_length=10)
    generator_code: str
    large_size: int = Field(ge=10, le=200000)


class ArbiterDecision(BaseModel):
    verdict: Literal["reference_correct", "solver_correct", "statement_ambiguous"]
    explanation: str
    fixed_code: str = ""


class Review(BaseModel):
    clarity: int = Field(ge=1, le=5)
    difficulty_ok: bool
    suggested_difficulty: Literal["easy", "medium", "hard"]
    issues: List[str] = Field(default_factory=list)
    approve: bool


# ------------------------------------------------------------------------------------------------------------
# Prompts
# ------------------------------------------------------------------------------------------------------------

DIFFICULTY_GUIDE = {
    "easy": "basic I/O, conditionals, loops, simple lists/strings; O(n) or O(n log n) with n <= 10^5.",
    "medium": "sorting, prefix sums, two pointers, hashing, simple greedy or BFS/DFS; needs one key insight.",
    "hard": "dynamic programming, graphs, binary search on answer, or combining two techniques.",
}

IO_RULES = (
    "The program reads from standard input and writes to standard output (Python 3, standard library only). "
    "Inputs are plain text: integers/strings separated by spaces and newlines. Output must be deterministic "
    "(if several answers are possible, the statement must define exactly one)."
)


def _dump(model: BaseModel | Dict) -> str:
    data = model.model_dump() if isinstance(model, BaseModel) else model
    return json.dumps(data, ensure_ascii=False)


class Agent:
    role = "agent"
    temperature = 0.3

    def __init__(self, llm: StructuredLLM):
        self.llm = llm

    def ask(self, prompt: str, schema: Type[BaseModel], temperature: float | None = None) -> BaseModel:
        raw = self.llm(prompt, schema, self.temperature if temperature is None else temperature)
        return schema.model_validate(raw)


class AuthorAgent(Agent):
    role = "author"
    temperature = 0.7

    def run(self, topic: str, difficulty: str, avoid_titles: List[str]) -> ProblemDraft:
        avoid = "; ".join(avoid_titles[:30]) or "(none)"
        return self.ask(
            "You are an experienced competitive-programming problem setter for a university coding club.\n"
            f"Write ONE original practice problem about: {topic}.\nDifficulty: {difficulty} — "
            f"{DIFFICULTY_GUIDE[difficulty]}\n{IO_RULES}\n"
            "Write title and all text fields in English. statement_md: a short story or context and the precise "
            "task (Markdown, no solution hints). input_format / output_format: exact line-by-line description. "
            "constraints_md: explicit numeric bounds for every value. Provide 1-2 samples whose outputs you have "
            "computed carefully by hand. Do NOT reuse these existing titles: " + avoid,
            ProblemDraft,
        )


class ReferenceSolverAgent(Agent):
    role = "reference"
    temperature = 0.2

    def run(self, draft: ProblemDraft) -> SolutionDraft:
        return self.ask(
            "You write the official reference solution for this problem. It must be correct for ALL inputs "
            f"within the constraints and fast enough in Python. {IO_RULES}\n"
            "Read the whole input with sys.stdin. Return the approach, its complexity and the full program.\n\n"
            f"PROBLEM:\n{_dump(draft)}",
            SolutionDraft,
        )

    def repair(self, draft: ProblemDraft, code: str, failing_input: str, problem: str) -> SolutionDraft:
        return self.ask(
            "Your reference solution failed. Fix it and return the complete corrected program.\n"
            f"PROBLEM:\n{_dump(draft)}\n\nCURRENT CODE:\n{code}\n\nFAILING INPUT:\n{failing_input[:1500]}\n\n"
            f"WHAT WENT WRONG:\n{problem[:1500]}",
            SolutionDraft,
        )


class TestDesignerAgent(Agent):
    role = "test_designer"
    temperature = 0.4

    def run(self, draft: ProblemDraft) -> CasePlan:
        return self.ask(
            "You design tests that catch wrong solutions. Return:\n"
            "1) edge_cases: 4-8 small hand-made inputs that respect the constraints exactly, each tagged "
            "(min, max, single, zero, negative, edge, special) with a one-line reason. Typical bugs to target: "
            "off-by-one, empty/one-element cases, all-equal values, extreme values, sign handling.\n"
            "2) generator_code: a Python function `def generate(rng, size):` (rng is random.Random) that returns ONE "
            "valid input as a string, where `size` controls the input size (number of elements / magnitude). "
            "It must ALWAYS produce input within the constraints for any size >= 1 (clamp size if needed). "
            "No imports other than `random`/`string`/`math`; no printing.\n"
            "3) large_size: a size near the upper constraint that the generator accepts.\n\n"
            f"PROBLEM:\n{_dump(draft)}",
            CasePlan,
        )


class IndependentSolverAgent(Agent):
    """Solve independently from the problem statement ONLY (without seeing the reference solution) — a cross-check to catch a wrong reference solution."""

    role = "independent_solver"
    temperature = 0.5

    def run(self, draft: ProblemDraft) -> SolutionDraft:
        return self.ask(
            "Solve this programming problem from scratch. Think about edge cases before writing code. "
            f"{IO_RULES}\nReturn approach, complexity and the full program.\n\nPROBLEM:\n"
            f"{_dump({k: v for k, v in draft.model_dump().items() if k != 'samples'})}\n"
            f"SAMPLES:\n{_dump({'samples': [s.model_dump() for s in draft.samples]})}",
            SolutionDraft,
        )


class ArbiterAgent(Agent):
    role = "arbiter"
    temperature = 0.1

    def run(self, draft: ProblemDraft, reference: str, solver: str, failing_input: str,
            reference_output: str, solver_output: str) -> ArbiterDecision:
        return self.ask(
            "Two solutions of the same problem disagree on an input. Work out the correct output BY HAND from "
            "the statement, then decide: reference_correct, solver_correct, or statement_ambiguous (the statement "
            "allows both outputs and must be clarified). If one solution is wrong you may return a fixed full "
            "program in fixed_code.\n\n"
            f"PROBLEM:\n{_dump(draft)}\n\nINPUT:\n{failing_input[:1500]}\n\n"
            f"REFERENCE OUTPUT:\n{reference_output[:800]}\nREFERENCE CODE:\n{reference}\n\n"
            f"SOLVER OUTPUT:\n{solver_output[:800]}\nSOLVER CODE:\n{solver}",
            ArbiterDecision,
        )


class ReviewerAgent(Agent):
    role = "reviewer"
    temperature = 0.1

    def run(self, draft: ProblemDraft, difficulty: str, approach: str, test_summary: Dict) -> Review:
        return self.ask(
            "You review a practice problem before it is shown to club members. Check: is the statement clear "
            "and unambiguous, are input/output formats and constraints complete, does the requested difficulty "
            "match the intended approach, is the English natural? List concrete issues. approve=true only if "
            "members could solve it without asking questions.\n\n"
            f"REQUESTED DIFFICULTY: {difficulty}\nINTENDED APPROACH: {approach}\n"
            f"TEST SUMMARY: {_dump(test_summary)}\n\nPROBLEM:\n{_dump(draft)}",
            Review,
        )
