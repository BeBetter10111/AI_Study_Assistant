"""Homework coach for child mode: guide the learner to the answer instead of handing it over.

When a school learner asks the assistant to do an exercise ("15 - 7 bằng mấy?", "Lan có 15 cái kẹo, cho Hoa 7
cái. Lan còn mấy cái?", "viết đoạn văn tả con mèo"), the reply walks through graded hints across turns:

    level 1  understand the problem      (what is given, what is asked)
    level 2  choose the method           (which operation / which idea from the lesson)
    level 3  almost there                (the calculation with the result left blank: "15 − 7 = ?")
    level 4  worked solution             (only after the hints: nobody stays stuck forever)

The learner moves on by asking for more help ("gợi ý tiếp", "con chưa hiểu") or by answering. For arithmetic the
answer is checked deterministically with the SymPy calculator, never by the LLM, and a hint that would leak the
final number is replaced by a fixed one. The conversation itself carries the state: every reply starts with a
visible marker ("💡 Gợi ý 2/3") that the next turn reads back.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Iterable, List, Optional, Sequence

from app.agent.tools import math_tool

# --- Markers (visible, and parsed back from the history) -------------------------------------------------------
HINT_PREFIX = "💡 Gợi ý"
SOLUTION_PREFIX = "✅ Lời giải"
_HINT_RE = re.compile(r"^💡 Gợi ý (\d+)/(\d+)")
_SOLUTION_RE = re.compile(r"^✅ Lời giải")

# --- Detection ---------------------------------------------------------------------------------------------------
_ASK_TO_DO = re.compile(
    r"(?<!\w)(?:giải|làm|viết|tính)\s+(?:giúp|hộ|dùm|giùm)(?!\w)"
    r"|(?<!\w)(?:đáp\s*án|lời\s*giải|kết\s*quả)\s+(?:của\s+)?(?:bài|câu)(?!\w)"
    r"|(?<!\w)giải\s+bài(?:\s+toán)?(?!\w)",
    re.IGNORECASE,
)
_MATH_TASK = re.compile(
    r"(?<!\w)(?:đặt\s+tính|tìm\s+x|tìm\s+số|điền\s+(?:số|dấu)|so\s+sánh\s+(?:hai\s+)?số)(?!\w)"
    # place value: "Số 27 gồm mấy chục và mấy đơn vị?" (one number only, so the word-problem rule misses it)
    r"|(?<!\w)(?:gồm|có)\s+(?:mấy|bao\s+nhiêu)\s+(?:chục|trăm|nghìn|đơn\s+vị)(?!\w)",
    re.IGNORECASE,
)
_WORD_PROBLEM_ASK = re.compile(
    r"(?<!\w)(?:bao\s+nhiêu|mấy|còn\s+lại|tất\s+cả|hỏi)(?!\w)", re.IGNORECASE,
)
_WRITING_TASK = re.compile(
    r"(?<!\w)(?:viết\s+(?:một\s+)?(?:đoạn|bài)\s+văn|tập\s+làm\s+văn|làm\s+văn"
    r"|viết\s+(?:một\s+)?đoạn|kể\s+lại\s+câu\s+chuyện)(?!\w)",
    re.IGNORECASE,
)
_ARITH = re.compile(r"\d+\s*[-+x×*:/÷]\s*\d+")
_NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?(?:/\d+)?")

_MORE_HELP = re.compile(
    r"(?<!\w)(?:gợi\s*ý|goi\s*y|hint|help|không\s+biết|ko\s+biết|chưa\s+hiểu|không\s+hiểu|khó\s+quá|chịu"
    r"|giúp\s+(?:con|em|mình|tớ)|tiếp|nữa)(?!\w)",
    re.IGNORECASE,
)


def kind_of(question: str) -> Optional[str]:
    """"math" | "writing" | "exercise" when the question asks for an exercise to be done, else None.

    Fact questions stay normal questions: "Trái Đất có bao nhiêu châu lục?" has a single number at most and no
    request to solve something, so it is answered from the textbook as usual.
    """
    q = question or ""
    if _WRITING_TASK.search(q):
        return "writing"
    numbers = _NUMBER_RE.findall(q)
    if _ARITH.search(q) or _MATH_TASK.search(q) or math_tool.looks_like_math(q):
        return "math"
    if len(numbers) >= 2 and _WORD_PROBLEM_ASK.search(q):
        return "math"
    if _ASK_TO_DO.search(q):
        return "exercise"
    return None


# --- Turn planning -----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Turn:
    kind: str                 # math | writing | exercise
    problem: str              # the exercise as the learner first wrote it
    level: int                # 1..hints = hint level, hints + 1 = worked solution
    hints: int                # number of hint levels before the solution
    attempt: Optional[str] = None   # the learner's answer, when this turn is an attempt

    @property
    def is_solution(self) -> bool:
        return self.level > self.hints


def _msg(m: Any) -> tuple:
    if isinstance(m, dict):
        return m.get("role"), m.get("content") or ""
    return getattr(m, "role", None), getattr(m, "content", "") or ""


def _hint_level(content: str) -> Optional[int]:
    m = _HINT_RE.match((content or "").strip())
    return int(m.group(1)) if m else None


def _find_problem(history: Sequence[Any]) -> Optional[str]:
    """The learner message that opened the current hint chain (the one right before "💡 Gợi ý 1/…")."""
    msgs = [_msg(m) for m in history]
    for i in range(len(msgs) - 1, -1, -1):
        role, content = msgs[i]
        if role != "assistant":
            continue
        level = _hint_level(content)
        if level is None:
            return None              # the chain is broken by a normal answer
        if level == 1:
            for j in range(i - 1, -1, -1):
                if msgs[j][0] == "user":
                    return msgs[j][1]
            return None
    # The start of a long chain fell out of the (truncated) history: use the latest message that was an exercise.
    return next((c for r, c in reversed(msgs) if r == "user" and kind_of(c)), None)


def plan_turn(question: str, history: Sequence[Any], hints: int = 3) -> Optional[Turn]:
    """Decide whether this message continues a hint chain, starts one, or is an ordinary question (None)."""
    hints = max(1, int(hints))
    msgs = [_msg(m) for m in history]
    last_assistant = next((c for r, c in reversed(msgs) if r == "assistant"), None)
    last_level = _hint_level(last_assistant) if last_assistant else None
    words = len((question or "").split())

    if last_level is not None:
        problem = _find_problem(history)
        kind = kind_of(problem or "") or "exercise"
        if problem:
            if _MORE_HELP.search(question) and words <= 12:
                return Turn(kind, problem, min(last_level + 1, hints + 1), hints)
            asks_something = question.strip().endswith("?") or _WORD_PROBLEM_ASK.search(question) \
                or _ASK_TO_DO.search(question)
            if kind == "math":
                # "8", "là 8 cái", "15 - 7 = 8" — a number, short, and not a new question.
                looks_like_answer = bool(_NUMBER_RE.search(question)) and words <= 12 and not asks_something
            else:
                looks_like_answer = words >= 3 and not asks_something and kind_of(question) is None
            if looks_like_answer:
                return Turn(kind, problem, last_level, hints, attempt=question.strip())

    kind = kind_of(question)
    if kind is None:
        return None
    return Turn(kind, question.strip(), 1, hints)


# --- Deterministic answers (arithmetic) --------------------------------------------------------------------------
@dataclass(frozen=True)
class Expected:
    expression: str               # what the calculator evaluated, e.g. "15 - 7"
    values: frozenset             # exact answer(s) as Fractions, e.g. {8}


def _to_fraction(token: str) -> Optional[Fraction]:
    try:
        return Fraction(token.replace(",", "."))
    except (ValueError, ZeroDivisionError):
        return None


def _values(text: str) -> List[Fraction]:
    return [v for v in (_to_fraction(t) for t in _NUMBER_RE.findall(text or "")) if v is not None]


_KID_OPERATORS = str.maketrans({"×": "*", "x": "*", "X": "*", ":": "/", "÷": "/"})


# Exercise labels whose ":" / "." would otherwise read as division / decimals: "Bài 3: 45 + 27", "Câu 2. 8 - 5".
_LABEL_RE = re.compile(r"(?<!\w)(?:bài|câu|ví\s+dụ|phần)\s*\d+\s*[.:)]", re.IGNORECASE)
_CANDIDATE_RE = re.compile(r"[\d(][\d\s+\-x×*:/÷().,]*[\d)]")
_DECIMAL_COMMA = re.compile(r"(?<=\d),(?=\d)")     # Vietnamese decimals: 2,5 = 2.5


# Primary-school arithmetic is computed right here: whole numbers / decimals, + - * /, brackets. It needs no SymPy
# sandbox (a subprocess that takes seconds to start when the machine is busy, e.g. while documents are embedded),
# and it is safe: only these AST nodes are accepted, no names, calls or powers, and numbers / length are capped.
_QUICK_OPS = {ast.Add: lambda x, y: x + y, ast.Sub: lambda x, y: x - y,
              ast.Mult: lambda x, y: x * y, ast.Div: lambda x, y: x / y}
_QUICK_MAX = 10 ** 12


def _quick_eval(expression: str) -> Optional[Fraction]:
    if len(expression) > 80:
        return None
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError):
        return None

    def walk(node: ast.AST) -> Fraction:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = Fraction(str(node.value))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = walk(node.operand)
            value = -value if isinstance(node.op, ast.USub) else value
        elif isinstance(node, ast.BinOp) and type(node.op) in _QUICK_OPS:
            value = _QUICK_OPS[type(node.op)](walk(node.left), walk(node.right))
        else:
            raise ValueError("unsupported")
        if abs(value.numerator) > _QUICK_MAX or value.denominator > _QUICK_MAX:
            raise ValueError("too big")
        return value

    try:
        return walk(tree)
    except (ValueError, ZeroDivisionError):
        return None


def expected_answer(problem: str) -> Optional[Expected]:
    """Exact answer of an arithmetic exercise via the SymPy sandbox, or None (word problem, writing...).

    Only an exercise with exactly ONE calculation is checked: with several ("Tính: 3 + 4; 5 + 6") the learner's
    reply cannot be matched to one of them, so those go to the LLM like word problems do.
    """
    text = _LABEL_RE.sub(" ", problem or "")
    candidates = [m.group(0).strip() for m in _CANDIDATE_RE.finditer(text) if _ARITH.search(m.group(0))]
    if len(candidates) != 1:
        return None
    shown = candidates[0]
    expression = " ".join(_DECIMAL_COMMA.sub(".", shown).translate(_KID_OPERATORS).split())
    if "," in expression:   # a list ("3 + 4, 5 + 6"), not one calculation
        return None
    quick = _quick_eval(expression)
    if quick is not None:
        return Expected(expression=shown, values=frozenset({quick}))
    result = math_tool.evaluate(expression)        # anything beyond plain arithmetic: the SymPy sandbox
    if not result.ok:
        return None
    values = _values(result.result)
    if not values or len(_NUMBER_RE.findall(result.result)) != len(values):
        return None
    return Expected(expression=shown, values=frozenset(values))


def is_correct(attempt: str, expected: Expected) -> bool:
    """True when every expected value appears among the numbers of the learner's answer."""
    return expected.values <= set(_values(attempt))


def leaks_answer(text: str, problem: str, expected: Optional[Expected]) -> bool:
    """A hint mentions the final number although the exercise itself does not."""
    if expected is None:
        return False
    in_problem = set(_values(problem))
    return any(v in expected.values and v not in in_problem for v in _values(text))


# --- Prompts & replies ----------------------------------------------------------------------------------------
_LEVEL_TASK = {
    ("math", 1): "Gợi ý mức 1: giúp bạn hiểu đề. Hỏi bạn: đề bài cho biết gì, và hỏi gì? KHÔNG nêu phép tính.",
    ("math", 2): "Gợi ý mức 2: giúp bạn chọn cách làm (phép tính nào, vì sao), có thể nhắc lại kiến thức trong "
                 "bài học. KHÔNG tính ra kết quả.",
    ("math", 3): "Gợi ý mức 3: viết ra phép tính cần làm nhưng ĐỂ TRỐNG kết quả cuối cùng (ví dụ: 15 − 7 = ?), "
                 "kèm một mẹo nhỏ để tự tính (đếm lùi, tách số...).",
    ("writing", 1): "Gợi ý mức 1: đặt 2–3 câu hỏi giúp bạn nghĩ ra ý (ví dụ: con vật đó trông thế nào, làm gì, "
                    "bạn thích nó vì sao). KHÔNG viết hộ câu văn nào.",
    ("writing", 2): "Gợi ý mức 2: đưa một dàn ý ngắn gồm mở đoạn – thân đoạn – kết đoạn, mỗi phần một dòng gợi "
                    "mở. KHÔNG viết hộ đoạn văn.",
    ("writing", 3): "Gợi ý mức 3: gợi ý vài từ ngữ hay và MỘT câu mở đầu mẫu để bạn viết tiếp.",
    ("exercise", 1): "Gợi ý mức 1: giúp bạn hiểu yêu cầu của bài. KHÔNG nêu đáp án.",
    ("exercise", 2): "Gợi ý mức 2: chỉ ra kiến thức hoặc cách làm cần dùng (lấy từ tài liệu nếu có). "
                     "KHÔNG nêu đáp án.",
    ("exercise", 3): "Gợi ý mức 3: hướng dẫn gần tới đáp án, để bạn tự làm bước cuối. KHÔNG nêu đáp án.",
}
_SOLUTION_TASK = {
    "math": "Giải chi tiết từng bước thật dễ hiểu và nêu đáp án. Khen bạn đã cố gắng.",
    "writing": "Đưa ra dàn ý chi tiết và 2 câu văn mẫu, rồi khuyến khích bạn tự viết đoạn văn của mình. "
               "KHÔNG viết hộ cả đoạn văn.",
    "exercise": "Giải thích từng bước và nêu đáp án. Khen bạn đã cố gắng.",
}

# Used when the LLM is unavailable or its hint gave the answer away.
FALLBACK_HINTS = {
    1: "Bạn đọc kĩ đề nhé: đề bài cho biết những gì, và hỏi gì? 🤔",
    2: "Bạn thử nghĩ xem: mình cần dùng phép tính nào để tìm ra kết quả? ✏️",
    3: "Bạn thử tự tính phép tính đó nhé, làm từng bước một. ✏️",
}


def level_task(turn: Turn) -> str:
    if turn.is_solution:
        return _SOLUTION_TASK[turn.kind]
    return _LEVEL_TASK[(turn.kind, min(turn.level, 3))]


def system_prompt(turn: Turn, grade: int, security_rule: str, attempt_feedback: Optional[str] = None) -> str:
    age = grade + 5
    feedback = f"\n\nNHẬN XÉT BÀI LÀM: {attempt_feedback}" if attempt_feedback else ""
    return (
        f"Bạn là cô giáo/thầy giáo kiên nhẫn đang kèm một bạn học sinh lớp {grade} (khoảng {age} tuổi) làm bài "
        "tập. Mục tiêu là giúp bạn TỰ làm được bài, không làm hộ.\n\n"
        f"NHIỆM VỤ LẦN NÀY: {level_task(turn)}{feedback}\n\n"
        "CÁCH VIẾT: tiếng Việt (hoặc tiếng Anh nếu đề bài bằng tiếng Anh), không dùng chữ Trung/Nhật/Hàn; câu "
        "ngắn, ấm áp, khích lệ; tối đa 4 câu (lời giải: tối đa 6 bước). Kết thúc bằng một câu hỏi hoặc lời mời bạn "
        "thử làm.\n"
        "Nếu có đoạn tài liệu, có thể dựa vào đó để nhắc lại kiến thức và ghi số nguồn [1].\n\n"
        f"{security_rule}"
    )


def user_prompt(turn: Turn, context: str, expected: Optional[Expected]) -> str:
    parts = []
    if context:
        parts.append(f"Đoạn tài liệu liên quan:\n{context}")
    parts.append(f"Đề bài của bạn nhỏ: {turn.problem}")
    if turn.attempt:
        parts.append(f"Bạn nhỏ trả lời: {turn.attempt}")
    if expected is not None and turn.kind == "math":
        if turn.is_solution:
            parts.append(f"Đáp án đã kiểm tra bằng máy tính: {expected.expression} = "
                         f"{', '.join(str(v) for v in sorted(expected.values))}")
        elif turn.level >= 3:
            parts.append(f"Phép tính cần làm: {expected.expression} (KHÔNG được nói kết quả).")
    return "\n\n".join(parts)


def fallback_hint(turn: Turn, expected: Optional[Expected]) -> str:
    if turn.kind == "math" and turn.level >= 3 and expected is not None:
        return f"Bạn thử tính: {expected.expression} = ? ✏️ Làm từng bước một nhé!"
    return FALLBACK_HINTS[min(turn.level, 3)]


def format_reply(turn: Turn, text: str) -> str:
    """Prefix the visible marker the next turn reads back."""
    text = (text or "").strip()
    if turn.is_solution:
        return f"{SOLUTION_PREFIX}:\n{text}"
    return f"{HINT_PREFIX} {turn.level}/{turn.hints}:\n{text}"


# --- Instant hints for a one-step sum (no LLM) -------------------------------------------------------------------
# "5 + 3", "15 - 7", "8 x 7", "56 : 8": the calculator already knows the answer, and these hints follow the way the
# sums are taught in primary school (fingers, counting on/back, columns, times tables). Writing them in code makes
# the reply instant, which matters most when the LLM runs on a CPU. Anything else (fractions, several operations,
# word problems) still goes to the LLM.
_SIMPLE_SUM = re.compile(r"^\s*(\d{1,4})\s*([-+x×X*:/÷])\s*(\d{1,4})\s*$")
_OP_KIND = {"+": "add", "-": "sub", "x": "mul", "×": "mul", "X": "mul", "*": "mul", ":": "div", "/": "div", "÷": "div"}
_OP_SHOWN = {"add": "+", "sub": "−", "mul": "×", "div": ":"}


def _simple_sum(expected: Expected) -> Optional[tuple]:
    m = _SIMPLE_SUM.match(expected.expression or "")
    if not m or len(expected.values) != 1:
        return None
    a, op, b = int(m.group(1)), _OP_KIND[m.group(2)], int(m.group(3))
    answer = next(iter(expected.values))
    if answer.denominator != 1 or answer < 0:       # 7 : 2, 3 - 5: leave those to the LLM
        return None
    return a, op, b, int(answer)


def _hint_text(a: int, op: str, b: int, level: int) -> str:
    big, small = max(a, b), min(a, b)
    s = _OP_SHOWN[op]
    if level >= 3:
        return f"Bạn tự tính {a} {s} {b} = ? nhé. Làm xong thì gõ kết quả vào ô bên dưới, mình sẽ kiểm tra giúp! 💪"
    if op == "add":
        if a + b <= 10:
            return (f"Bạn thử giơ {a} ngón tay, rồi giơ thêm {b} ngón nữa nhé. Có tất cả bao nhiêu ngón? ✋"
                    if level == 1 else
                    f"Bắt đầu từ số {big}, bạn đếm tiếp thêm {small} số nữa nhé. Số cuối cùng bạn đếm tới chính là "
                    "kết quả! 🔢")
        if level == 1:
            return (f"Đây là phép cộng: mình gộp {a} và {b} lại với nhau. Bạn thử đặt tính thẳng hàng (hàng đơn vị "
                    "thẳng hàng đơn vị) rồi cộng từ phải sang trái nhé! ✏️")
        return (f"Cộng hàng đơn vị trước: {a % 10} + {b % 10} = ? Nếu được từ 10 trở lên thì viết chữ số hàng đơn vị "
                "và nhớ 1 sang hàng chục nhé. 🔢")
    if op == "sub":
        if a <= 10:
            return (f"Bạn thử giơ {a} ngón tay, rồi gập {b} ngón xuống nhé. Còn lại mấy ngón đang giơ? ✋"
                    if level == 1 else
                    f"Bắt đầu từ số {a}, bạn đếm lùi {b} bước nhé. Số bạn dừng lại chính là kết quả! 🔢")
        if level == 1:
            return (f"Đây là phép trừ: lấy {a} bớt đi {b}. Bạn thử đặt tính thẳng hàng rồi trừ từ hàng đơn vị nhé! ✏️")
        if a % 10 >= b % 10:
            return f"Trừ hàng đơn vị trước: {a % 10} − {b % 10} = ? Sau đó trừ tiếp hàng chục nhé. 🔢"
        return (f"Hàng đơn vị: {a % 10} không trừ được {b % 10}, nên mình mượn 1 chục: {a % 10 + 10} − {b % 10} = ? "
                "Nhớ trả lại 1 ở hàng chục nhé. 🔢")
    if op == "mul":
        if level == 1:
            return (f"{a} × {b} nghĩa là lấy số {a} cộng lặp lại {b} lần. Bạn thử nghĩ xem nhé! 🤔"
                    if b <= 5 else f"{a} × {b} nghĩa là {b} nhóm, mỗi nhóm có {a}. Bạn thử nhớ lại bảng nhân {a} nhé! 🤔")
        if b >= 3:
            return (f"Bạn đọc lại bảng nhân {a} nhé: {a} × 1 = {a}, {a} × 2 = {a * 2}, … rồi đọc tiếp tới {a} × {b}. 🔢")
        return f"Bạn thử cộng: {' + '.join([str(a)] * max(b, 1))} = ? nhé. 🔢"
    # division
    if level == 1:
        return f"{a} : {b} nghĩa là chia đều {a} thành {b} phần bằng nhau. Mỗi phần được mấy? 🍬"
    return f"Bạn nghĩ xem: số nào nhân với {b} thì được {a}? Đọc lại bảng nhân {b} là thấy ngay nhé! 🔢"


def _solution_text(a: int, op: str, b: int, answer: int) -> str:
    s = _OP_SHOWN[op]
    steps = ""
    if op == "add" and 0 < min(a, b) <= 5:
        big, small = max(a, b), min(a, b)
        counted = ", ".join(str(big + i) for i in range(1, small + 1))
        steps = f"Bắt đầu từ {big}, đếm thêm {small}: {counted}.\n"
    elif op == "sub" and 0 < b <= 5:
        counted = ", ".join(str(a - i) for i in range(1, b + 1))
        steps = f"Bắt đầu từ {a}, đếm lùi {b}: {counted}.\n"
    elif op == "mul":
        steps = f"Theo bảng nhân {a}: {a} × {b} = {answer}.\n"
    elif op == "div":
        steps = f"Vì {answer} × {b} = {a}.\n"
    return f"{steps}Vậy {a} {s} {b} = {answer}. Bạn đã cố gắng rất tốt! 🌟 Mình làm thêm một bài nữa nhé?"


# First hint of a word problem / any exercise the calculator cannot check: always the same question, so it is
# instant. The LLM takes over from the second hint (and judges the learner's answers).
FIRST_READING_HINT = (
    "Mình cùng đọc kĩ đề nhé! 📖\n"
    "• Đề bài cho biết những gì? Có những con số nào?\n"
    "• Đề bài hỏi gì?\n"
    "Bạn thử trả lời hai câu đó trước, được không? 🤔"
)


def first_reading_hint(turn: Turn, expected: Optional[Expected]) -> Optional[str]:
    """The instant first hint of a word problem ("Lan có 15 cái kẹo..."); None for anything else."""
    if turn.kind != "math" or expected is not None or turn.level != 1 or turn.attempt is not None:
        return None
    return FIRST_READING_HINT


def template_reply(turn: Turn, expected: Optional[Expected]) -> Optional[str]:
    """The hint (or worked solution) for a one-step whole-number sum, without the LLM; None for anything else."""
    if turn.kind != "math" or expected is None:
        return None
    parsed = _simple_sum(expected)
    if parsed is None:
        return None
    a, op, b, answer = parsed
    if turn.is_solution:
        return _solution_text(a, op, b, answer)
    text = _hint_text(a, op, b, turn.level)
    return None if leaks_answer(text, turn.problem, expected) else text


def praise(expected: Expected) -> str:
    answer = ", ".join(str(v) for v in sorted(expected.values))
    return (f"🎉 Đúng rồi! {expected.expression} = {answer}. Bạn giỏi lắm, tự mình làm ra luôn! "
            "Bạn muốn thử thêm một bài nữa không?")


WRONG_PREFIX = "Chưa đúng rồi, nhưng không sao đâu! Mình cùng xem lại nhé. 💪"

# When the answer cannot be checked by the calculator (word problems, other exercises), the LLM judges it and
# must start with one of these labels so the code — not the wording — decides "correct" vs "keep going".
JUDGE_INSTRUCTION = (
    "Bạn nhỏ vừa đưa ra câu trả lời. Hãy kiểm tra thật cẩn thận. Dòng ĐẦU TIÊN chỉ ghi đúng một nhãn: "
    "\"ĐÚNG\" hoặc \"CHƯA ĐÚNG\". Từ dòng thứ hai: nếu ĐÚNG thì khen và giải thích ngắn vì sao đúng; nếu CHƯA "
    "ĐÚNG thì nói nhẹ nhàng và đưa gợi ý tiếp theo theo NHIỆM VỤ, KHÔNG nêu đáp án."
)
WRITING_FEEDBACK = (
    "Bạn nhỏ vừa viết thử. Hãy khen một điểm tốt cụ thể, rồi gợi ý MỘT chỗ có thể viết hay hơn theo NHIỆM VỤ. "
    "KHÔNG viết lại hộ."
)
_JUDGE_RE = re.compile(r"^\W*(CHƯA\s+ĐÚNG|ĐÚNG)\W*\n?", re.IGNORECASE)


def split_judgement(text: str) -> tuple:
    """("correct" | "wrong" | None, text without the label)."""
    m = _JUDGE_RE.match(text or "")
    if not m:
        return None, (text or "").strip()
    verdict = "wrong" if m.group(1).upper().startswith("CHƯA") else "correct"
    return verdict, (text[m.end():] or "").strip()


def intents() -> Iterable[str]:
    return ("homework_hint", "homework_solution", "homework_correct")
