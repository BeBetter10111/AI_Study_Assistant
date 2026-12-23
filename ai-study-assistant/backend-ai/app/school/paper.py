"""Paper of a practice test: checking every question against the blueprint, server-side grading, Word export.

An item (one question) is stored as::

    {"no", "row", "outcome", "level", "type", "question", "options" | "statements", "answer", "points",
     "explanation", "guide"}

``type`` is ``mcq`` (``answer`` = index of the right option), ``dien_so`` (``answer`` = the whole number),
``dung_sai`` (``answer`` = one boolean per statement, each statement worth ``points / len``) or ``dien_nhieu``
(``statements`` = lines in which every "?" is a blank, ``answer`` = one whole number per blank in reading order, each
blank worth ``points / len``). The points come from
the blueprint row and the marking guide (``guide``) is written here from the answer, so neither can disagree
with the blueprint or the key.

``check`` compares the paper with the blueprint question by question (right row, level, number of questions,
points, total 10) and catches what code can see: an invalid key, a missing explanation for a M3 question, two
questions that ask the same thing, numbers outside the outcome's range (e.g. above 10 before phạm vi 100 is
taught), and a wrong result of a written sum (``3 + 4 = ?``).
"""
from __future__ import annotations

import io
import math
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from app.school.blueprint import STEP, TOTAL_POINTS, _quarters, fmt, question_numbers
from app.school.curriculum import LEVEL_NAMES, OUTCOMES, QTYPE_NAMES, QTYPES

LETTERS = "ABCD"
MAX_TEXT = 400
MAX_OPTION = 120
MAX_BLANKS = 6                 # dien_nhieu: blanks (and so lines) of one question
DUPLICATE_SIMILARITY = 0.8

SHAPE_KINDS = {"tron", "vuong", "tamgiac", "chunhat", "thoi", "bauduc"}
SHAPE_COLOURS = {"do", "xanh", "vang", "tim"}
SHAPE_VARIANTS = {"tron": {"to", "nho", "vua"}, "bauduc": {"ngang", "dung"}, "vuong": {"to", "nho", "vua"},
                  "chunhat": {"ngang", "dung", "dai"}, "thoi": {"dung", "ngang"}, "tamgiac": {"deu", "vuong", "bet"}}
# Pictures put together from shapes: [[tau:<windows>:<wheels>]] (a train), [[nha:<windows>]] (a house).
SCENES = {"tau": ((2, 4), (2, 5)), "nha": ((1, 4),)}
BLOCK_VARIANTS = {"lapphuong": {"to", "nho"}, "hop": {"ngang", "dung"}}   # [[khoi:<kind>:<colour>:<variant>]]
RULER_MAX = 15                                                             # [[thuoc:<cm>:<colour>]]
# [[hang:<animal>:<animal>…]]: animals in a row, from left to right (drawn on one line, never wrapped).
ROW_ANIMALS = {"meo": "con mèo", "cho": "con chó", "tho": "con thỏ", "lon": "con lợn", "ga": "con gà",
               "ech": "con ếch", "khi": "con khỉ", "bo": "con bò"}
_TOKEN_RE = re.compile(r"\[\[([^\]]*)\]\]")
_NUMBER_RE = re.compile(r"(?<![\w.,])\d+(?![\w])")
_MINUS = "-–−"
_EXPR = r"(\d+)\s*([+" + _MINUS + r"])\s*(\d+)(?:\s*([+" + _MINUS + r"])\s*(\d+))?"
_BLANK_EXPR_RE = re.compile(_EXPR + r"\s*=\s*(?:\?|…|\.{2,}|_+|□)")
_FULL_EXPR_RE = re.compile(r"^\s*" + _EXPR + r"\s*=\s*(\d+)\s*$")
_COMPARE_RE = re.compile(r"^\s*(\d+)\s*([<>=])\s*(\d+)\s*$")
_WORD_RE = re.compile(r"\w+", re.UNICODE)
# A question that points at a picture it does not have ("quan sát hình dưới đây…") cannot be answered.
_PICTURE_TALK_RE = re.compile(r"hình vẽ|hình (?:bên|dưới|sau)(?: đây)?|bức tranh|trong tranh|quan sát (?:hình|tranh)",
                              re.IGNORECASE)


# --- points and guide ------------------------------------------------------------------------------------------------
def dung_sai_parts(points: float) -> Optional[int]:
    """How many true/false statements an item of ``points`` has so each one is worth a multiple of 0.25."""
    q = _quarters(points)
    if not q:
        return None
    for k in (4, 3, 2):
        if q % k == 0:
            return k
    return None


def multi_parts(points: float) -> List[int]:
    """How many blanks (2..6, most first) an item of ``points`` can have, each worth a multiple of 0.25."""
    q = _quarters(points) or 0
    return [k for k in range(MAX_BLANKS, 1, -1) if q and q % k == 0]


def blanks(statements: Optional[Sequence[str]]) -> int:
    """Blanks ("?") in the lines of a ``dien_nhieu`` item."""
    return sum(_strip_tokens(s).count("?") for s in statements or [])


def picture_counts(token: str) -> Dict[str, int]:
    """Shapes a pupil counts in a train or a house: must match what KidFigure.jsx (Train, House) draws.

    As in Toán 1, a square is not also counted as a rectangle.
    """
    name, *args = token.strip("[]").split(":")
    windows = int(args[0])
    if name == "tau":        # wheels; windows and chimney; body and cab; chimney top and nose
        return {"tron": int(args[1]), "vuong": windows + 1, "chunhat": 2, "tamgiac": 2}
    if name == "nha":        # sun; windows; wall and door; roof
        return {"tron": 1, "vuong": windows, "chunhat": 2, "tamgiac": 1}
    raise ValueError(token)


def guide_for(item: Mapping[str, Any]) -> str:
    """Hướng dẫn chấm, written from the key and the points (never by the AI)."""
    pts = fmt(float(item["points"]))
    t = item["type"]
    if t == "mcq":
        i = item["answer"]
        return (f"Chọn đúng {LETTERS[i]} ({item['options'][i]}): {pts} điểm. "
                "Chọn sai hoặc không chọn: 0 điểm.")
    if t == "dien_so":
        return f"Điền đúng {item['answer']}: {pts} điểm. Điền sai hoặc để trống: 0 điểm."
    answers = item["answer"]
    each = fmt(float(item["points"]) / len(answers))
    if t == "dien_nhieu":
        return (f"Mỗi ô đúng được {each} điểm (đáp án theo thứ tự: {'; '.join(map(str, answers))}). "
                f"Tối đa {pts} điểm.")
    keys = "; ".join(f"{chr(97 + i)}) {'Đ' if a else 'S'}" for i, a in enumerate(answers))
    return f"Mỗi ý đúng được {each} điểm ({keys}). Tối đa {pts} điểm."


# --- item cleaning ---------------------------------------------------------------------------------------------------
def _repair_tokens(text: str) -> str:
    """``[[vuong:do:to]]`` (the "shape:" forgotten) → ``[[shape:vuong:do:to]]`` when the rest is a valid shape."""
    def fix(m: re.Match) -> str:
        parts = m.group(1).split(":")
        if len(parts) == 3 and parts[0] in SHAPE_KINDS and parts[1] in SHAPE_COLOURS \
                and parts[2] in SHAPE_VARIANTS[parts[0]]:
            return f"[[shape:{m.group(1)}]]"
        return m.group(0)
    return _TOKEN_RE.sub(fix, text)


def _text(v: Any, limit: int) -> str:
    return _repair_tokens(re.sub(r"\s+", " ", str(v or "")).strip()[:limit])


def _whole(value: Any) -> Optional[int]:
    """A whole number written as a number or as digits; None for anything else."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value if value >= 0 else None
    text = value.strip() if isinstance(value, str) else ""
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 6 else None


def clean_item(raw: Mapping[str, Any], *, qtype: str) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Shape-check one question (from the AI or the teacher); returns (item or None, problems)."""
    problems: List[str] = []
    question = _text(raw.get("question"), MAX_TEXT)
    if not question:
        problems.append("Thiếu nội dung câu hỏi.")
    item: Dict[str, Any] = {"type": qtype, "question": question,
                            "explanation": _text(raw.get("explanation"), MAX_TEXT)}
    if qtype == "mcq":
        options = [_text(o, MAX_OPTION) for o in (raw.get("options") or [])]
        options = [o for o in options if o]
        if not 2 <= len(options) <= 4:
            problems.append("Câu trắc nghiệm cần từ 2 đến 4 phương án.")
        if len({o.lower() for o in options}) != len(options):
            problems.append("Có hai phương án giống nhau.")
        ans = raw.get("answer")
        if isinstance(ans, str) and len(ans.strip()) == 1 and ans.strip().upper() in LETTERS:
            ans = LETTERS.index(ans.strip().upper())
        if not isinstance(ans, int) or isinstance(ans, bool) or not 0 <= ans < len(options):
            problems.append("Đáp án trắc nghiệm không trỏ tới phương án nào.")
            ans = None
        item.update(options=options, answer=ans)
    elif qtype == "dien_so":
        ans = raw.get("answer")
        if isinstance(ans, str) and ans.strip().isdigit():
            ans = int(ans.strip())
        if not isinstance(ans, int) or isinstance(ans, bool) or not 0 <= ans <= 1000:
            problems.append("Đáp án điền số phải là một số tự nhiên.")
            ans = None
        item["answer"] = ans
    elif qtype == "dung_sai":
        statements = [_text(s, MAX_OPTION) for s in (raw.get("statements") or [])]
        statements = [s for s in statements if s]
        answers = raw.get("answer")
        if not 2 <= len(statements) <= 4:
            problems.append("Câu Đúng/Sai cần từ 2 đến 4 ý.")
        if not isinstance(answers, list) or len(answers) != len(statements) \
                or not all(isinstance(a, bool) for a in answers):
            problems.append("Câu Đúng/Sai cần đáp án Đ/S cho từng ý.")
            answers = None
        if len({s.lower() for s in statements}) != len(statements):
            problems.append("Có hai ý giống nhau.")
        item.update(statements=statements, answer=answers)
    elif qtype == "dien_nhieu":
        statements = [_text(s, MAX_OPTION) for s in (raw.get("statements") or [])]
        statements = [s for s in statements if s]
        n = blanks(statements)
        if not 2 <= n <= MAX_BLANKS or len(statements) > MAX_BLANKS:
            problems.append(f"Câu điền nhiều ô cần từ 2 đến {MAX_BLANKS} ô trống (ghi mỗi ô bằng dấu ?).")
        if any(not _strip_tokens(s).count("?") for s in statements):
            problems.append("Mỗi dòng cần ít nhất một ô trống (dấu ?).")
        given = raw.get("answer")
        answers = [_whole(a) for a in given] if isinstance(given, list) else []
        if len(answers) != n or any(a is None or a > 1000 for a in answers):
            problems.append("Câu điền nhiều ô cần đúng một số tự nhiên cho mỗi ô trống.")
            answers = None
        if len({s.lower() for s in statements}) != len(statements):
            problems.append("Có hai dòng giống nhau.")
        item.update(statements=statements, answer=answers)
    else:
        problems.append(f"Dạng câu “{qtype}” không chấm tự động được.")
    return (None if problems else item), problems


# --- checks ----------------------------------------------------------------------------------------------------------
def _eval(m: re.Match) -> int:
    a, op1, b, op2, c = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
    value = int(a) + int(b) if op1 == "+" else int(a) - int(b)
    if op2:
        value = value + int(c) if op2 == "+" else value - int(c)
    return value


def _row_words(text: str) -> str:
    """A row of animals as words (for the Word file): "(từ trái sang phải: con chó, con khỉ, con bò)"."""
    def say(m: re.Match) -> str:
        parts = m.group(1).split(":")
        if parts[0] != "hang":
            return m.group(0)
        return " – ".join(ROW_ANIMALS.get(a, a) for a in parts[1:]) + "."
    return _TOKEN_RE.sub(say, text)


def _strip_tokens(text: str) -> str:
    return _TOKEN_RE.sub(" ", text)


def _all_text(item: Mapping[str, Any]) -> List[str]:
    return [item.get("question", ""), *(item.get("options") or []), *(item.get("statements") or [])]


def token_problems(text: str) -> List[str]:
    out = []
    for m in _TOKEN_RE.finditer(text):
        parts = m.group(1).split(":")
        if parts[0] == "shape" and len(parts) == 4 and parts[1] in SHAPE_KINDS and parts[2] in SHAPE_COLOURS \
                and parts[3] in SHAPE_VARIANTS[parts[1]]:
            continue
        if parts[0] == "clock" and len(parts) == 2 and parts[1].isdigit() and 1 <= int(parts[1]) <= 12:
            continue
        if parts[0] == "khoi" and len(parts) == 4 and parts[1] in BLOCK_VARIANTS and parts[2] in SHAPE_COLOURS \
                and parts[3] in BLOCK_VARIANTS[parts[1]]:
            continue
        if parts[0] == "hang" and 3 <= len(parts) <= 7 and all(a in ROW_ANIMALS for a in parts[1:]) \
                and len(set(parts[1:])) == len(parts) - 1:
            continue
        if parts[0] in SCENES and len(parts) == len(SCENES[parts[0]]) + 1 \
                and all(p.isdigit() and lo <= int(p) <= hi for p, (lo, hi) in zip(parts[1:], SCENES[parts[0]])):
            continue
        if parts[0] == "thuoc" and len(parts) == 3 and parts[1].isdigit() and 1 <= int(parts[1]) <= RULER_MAX \
                and parts[2] in SHAPE_COLOURS:
            continue
        out.append(f"Hình vẽ “{m.group(0)}” không hợp lệ.")
    return out


def arithmetic_problems(item: Mapping[str, Any]) -> List[str]:
    """A written sum whose key disagrees with its result, or a result that cannot be right (negative)."""
    out: List[str] = []
    question = _strip_tokens(item.get("question", ""))
    blanks = list(_BLANK_EXPR_RE.finditer(question))
    t = item.get("type")
    if len(blanks) == 1:
        value = _eval(blanks[0])
        if value < 0:
            out.append(f"Phép tính “{blanks[0].group(0)}” cho kết quả âm.")
        elif t == "dien_so" and item.get("answer") is not None and item["answer"] != value:
            out.append(f"Đáp án {item['answer']} sai: {blanks[0].group(0).split('=')[0].strip()} = {value}.")
        elif t == "mcq" and item.get("answer") is not None:
            options = item.get("options") or []
            if all(o.strip().isdigit() for o in options):
                numbers = [int(o) for o in options]
                if numbers[item["answer"]] != value:
                    out.append(f"Đáp án {LETTERS[item['answer']]} sai: kết quả đúng là {value}.")
                if value not in numbers:
                    out.append(f"Không có phương án nào bằng {value}.")
    if t == "dung_sai" and item.get("answer"):
        for i, (s, a) in enumerate(zip(item.get("statements") or [], item["answer"])):
            m = _FULL_EXPR_RE.match(_strip_tokens(s))
            if m:
                truth = _eval(m) == int(m.group(6))
            else:
                c = _COMPARE_RE.match(_strip_tokens(s))
                if not c:
                    continue
                x, op, y = int(c.group(1)), c.group(2), int(c.group(3))
                truth = {"<": x < y, ">": x > y, "=": x == y}[op]
            if truth != a:
                out.append(f"Ý {chr(97 + i)}) “{s}” phải là {'Đ' if truth else 'S'}.")
    if t == "dien_nhieu" and item.get("answer"):
        out += _line_problems(item)
    return out


def _line_problems(item: Mapping[str, Any]) -> List[str]:
    """Lines that are sums or comparisons: true once the key is written in, and with no other number that fits."""
    out: List[str] = []
    left = iter(item["answer"])
    for s in item.get("statements") or []:
        line = _strip_tokens(s)
        filled = re.sub(r"\?", lambda _: str(next(left, "")), line)
        m, c = _FULL_EXPR_RE.match(filled), _COMPARE_RE.match(filled)
        if m:
            truth, unique = _eval(m) == int(m.group(6)), line.count("?") == 1
        elif c:
            x, op, y = int(c.group(1)), c.group(2), int(c.group(3))
            truth, unique = {"<": x < y, ">": x > y, "=": x == y}[op], op == "=" and line.count("?") == 1
        else:
            continue
        if not truth:
            out.append(f"Đáp án sai ở dòng “{s}”: {filled.strip()} không đúng.")
        elif not unique:
            out.append(f"Dòng “{s}” có nhiều cách điền đúng, không chấm tự động được.")
    return out


def range_problems(item: Mapping[str, Any]) -> List[str]:
    o = OUTCOMES.get(item.get("outcome", ""))
    if o is None or not o.max_number:
        return []
    numbers = [int(n) for text in _all_text(item) for n in _NUMBER_RE.findall(_strip_tokens(text))]
    if item.get("type") == "dien_so" and isinstance(item.get("answer"), int):
        numbers.append(item["answer"])
    if item.get("type") == "dien_nhieu":
        numbers += item.get("answer") or []
    big = [n for n in numbers if n > o.max_number]
    if big:
        return [f"Dùng số {max(big)}, vượt phạm vi {o.max_number} của yêu cầu {o.id}."]
    return []


def _words(item: Mapping[str, Any]) -> set:
    """Words of a question, its pictures counted as words (two questions about different pictures differ)."""
    out = set()
    for text in _all_text(item):
        out |= {m.group(0) for m in _TOKEN_RE.finditer(text)}
        out |= {w.lower() for w in _WORD_RE.findall(_strip_tokens(text))}
        out |= {w for w in _strip_tokens(text).split() if w and not _WORD_RE.search(w)}   # emoji pictures
    return out


def similarity(a: Mapping[str, Any], b: Mapping[str, Any]) -> float:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def _key_text(item: Mapping[str, Any]) -> str:
    """The right answer as text (the option, the number, or the Đ/S statements)."""
    a, t = item.get("answer"), item.get("type")
    if t == "mcq" and isinstance(a, int) and 0 <= a < len(item.get("options") or []):
        return str(item["options"][a]).lower()
    if t == "dung_sai" and isinstance(a, list):
        return "|".join(f"{s}={v}" for s, v in zip(item.get("statements") or [], a)).lower()
    return str(a)


def _content(item: Mapping[str, Any]) -> str:
    return re.sub(r"\s+", " ", " ".join(_all_text(item))).strip().lower()


def duplicate(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Two questions that ask the same thing.

    Code-built questions carry a ``key`` naming what they ask: equal keys repeat, different keys do not. Otherwise
    the same text is a repeat, and so is a question that shares most words (pictures included) AND has the same
    answer ("3 + 4 = ?" and "4 + 3 = ?"); a counting question about 3 apples and one about 5 apples is not.
    """
    if a.get("key") and b.get("key"):
        return a["key"] == b["key"]
    if _content(a) and _content(a) == _content(b):
        return True
    return similarity(a, b) >= DUPLICATE_SIMILARITY and _key_text(a) == _key_text(b)


def item_problems(item: Mapping[str, Any]) -> List[str]:
    """Everything code can check on one finished item (its own content, not its place in the blueprint)."""
    cleaned, problems = clean_item(item, qtype=item.get("type", ""))
    if cleaned is None:
        return problems
    out: List[str] = []
    for text in _all_text(item):
        out += token_problems(text)
    out += arithmetic_problems(item)
    out += range_problems(item)
    texts = _all_text(item)
    if _PICTURE_TALK_RE.search(item.get("question", "")) and not any(_TOKEN_RE.search(t) for t in texts):
        out.append("Câu nhắc tới hình vẽ nhưng không có hình nào.")
    if item.get("type") == "dung_sai" and item.get("statements"):
        each = float(item.get("points", 0)) / len(item["statements"])
        if _quarters(each) is None:
            parts = dung_sai_parts(float(item.get("points", 0)))
            out.append(f"Câu {fmt(float(item.get('points', 0)))} điểm cần "
                       + (f"đúng {parts} ý Đúng/Sai" if parts else "dạng khác (không chia đều được cho các ý)")
                       + " để mỗi ý là bội của 0,25 điểm.")
    if item.get("type") == "dien_nhieu" and len(item["answer"]) not in multi_parts(float(item.get("points", 0))):
        parts = multi_parts(float(item.get("points", 0)))
        out.append(f"Câu {fmt(float(item.get('points', 0)))} điểm cần "
                   + (f"đúng {' hoặc '.join(map(str, sorted(parts)))} ô trống" if parts
                      else "dạng khác (không chia đều được cho các ô)")
                   + " để mỗi ô là bội của 0,25 điểm.")
    if item.get("level") == "M3" and not (item.get("explanation") or "").strip():
        out.append("Câu Mức 3 cần có giải thích ngắn.")
    return out


def check(items: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Đối chiếu: each question against its blueprint row, plus the whole paper (count, points, total 10)."""
    by_row = {r["id"]: r for r in rows}
    numbers = question_numbers(rows)
    expected_rows = {no: r["id"] for r in rows for no in numbers[r["id"]]}
    errors: List[str] = []
    report: List[Dict[str, Any]] = []
    quarters = 0
    for idx, item in enumerate(items):
        no = item.get("no")
        issues: List[str] = []
        row = by_row.get(item.get("row"))
        if row is None:
            issues.append("Câu không gắn với dòng nào của ma trận.")
        else:
            if expected_rows.get(no) != row["id"]:
                issues.append(f"Theo ma trận, câu {no} phải thuộc dòng {expected_rows.get(no, '?')}.")
            if item.get("outcome") != row["outcome"]:
                issues.append(f"Câu phải đánh giá yêu cầu {row['outcome']}.")
            if item.get("level") != row["level"]:
                issues.append(f"Câu phải ở {LEVEL_NAMES[row['level']]}.")
            pos = numbers[row["id"]].index(no) if no in numbers[row["id"]] else None
            if pos is not None and abs(float(item.get("points", 0)) - float(row["item_points"][pos])) > 1e-9:
                issues.append(f"Điểm phải là {fmt(row['item_points'][pos])} theo ma trận.")
        o = OUTCOMES.get(item.get("outcome", ""))
        if o is not None and item.get("type") not in o.types:
            issues.append(f"Dạng câu {QTYPE_NAMES.get(item.get('type'), item.get('type'))} không dùng cho yêu cầu {o.id}.")
        issues += item_problems(item)
        for prev in items[:idx]:
            if prev.get("question") and duplicate(prev, item):
                issues.append(f"Trùng ý với câu {prev.get('no')}.")
                break
        q = _quarters(float(item.get("points", 0)))
        quarters += q or 0
        report.append({
            "no": no, "row": item.get("row"), "outcome": item.get("outcome"),
            "requirement": o.text if o else "", "topic": o.topic if o else "",
            "level": item.get("level"), "type": item.get("type"), "points": item.get("points"),
            "ok": not issues, "issues": issues, "warnings": list(item.get("warnings") or []),
        })
    want = sum(r["count"] for r in rows)
    if len(items) != want:
        errors.append(f"Ma trận có {want} câu nhưng đề có {len(items)} câu.")
    for r in rows:
        have = sum(1 for it in items if it.get("row") == r["id"])
        if have != r["count"]:
            errors.append(f"Dòng {r['id']} ({r['outcome']}, {r['level']}) cần {r['count']} câu, đề có {have}.")
    if quarters * STEP != TOTAL_POINTS:
        errors.append(f"Tổng điểm của đề là {fmt(quarters * STEP)}, phải đúng bằng 10.")
    ok = not errors and all(r["ok"] for r in report)
    return {"ok": ok, "errors": errors, "items": report,
            "warnings": sum(len(r["warnings"]) for r in report)}


def finish_item(raw: Mapping[str, Any], *, no: int, row: Mapping[str, Any], points: float,
                qtype: str) -> Tuple[Dict[str, Any], List[str]]:
    """A cleaned item placed in the blueprint (number, row, outcome, level, points) with its marking guide."""
    cleaned, problems = clean_item(raw, qtype=qtype)
    item = dict(cleaned or {"type": qtype, "question": _text(raw.get("question"), MAX_TEXT),
                            "explanation": _text(raw.get("explanation"), MAX_TEXT),
                            "options": raw.get("options"), "statements": raw.get("statements"),
                            "answer": raw.get("answer")})
    item.update(no=no, row=row["id"], outcome=row["outcome"], level=row["level"], points=float(points))
    for extra in ("key", "source"):              # what a code-built question asks / who wrote it
        if isinstance(raw.get(extra), str) and raw[extra]:
            item[extra] = raw[extra][:200]
    item = {k: v for k, v in item.items() if v is not None or k == "answer"}
    if cleaned is not None:
        item["guide"] = guide_for(item)
    return item, problems


# --- grading ---------------------------------------------------------------------------------------------------------
def _given(item: Mapping[str, Any], value: Any) -> Any:
    t = item["type"]
    if t == "mcq":
        return value if isinstance(value, int) and not isinstance(value, bool) else None
    if t == "dien_so":
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        text = str(value or "").strip()
        return int(text) if text.isdigit() and len(text) <= 6 else None
    if not isinstance(value, list):
        return None
    if t == "dien_nhieu":
        n = len(item["answer"])
        return ([_whole(v) for v in value[:n]] + [None] * n)[:n]
    return [v if isinstance(v, bool) else None for v in value][: len(item["answer"])]


def whole_score(total: float) -> float:
    """Score of the whole test: no decimals (Thông tư 27/2020), 0.5 and above rounded up (``round`` would give 6.5 → 6)."""
    return float(math.floor(round(total, 2) + 0.5))


def grade(items: Sequence[Mapping[str, Any]], answers: Mapping[str, Any]) -> Dict[str, Any]:
    """Grade on the server. ``answers``: {"<no>": index | number | [true/false, ...] | [number, ...]}.

    Each question keeps its exact points; only the score of the whole test is rounded.
    """
    per_item: List[Dict[str, Any]] = []
    total = 0.0
    for item in items:
        given = _given(item, answers.get(str(item["no"])))
        pts = float(item["points"])
        if item["type"] in ("dung_sai", "dien_nhieu"):
            right = sum(1 for g, a in zip(given or [], item["answer"]) if g is not None and g == a)
            earned = pts / len(item["answer"]) * right
            correct = right == len(item["answer"])
        else:
            correct = given is not None and given == item["answer"]
            earned = pts if correct else 0.0
        total += earned
        per_item.append({"no": item["no"], "given": given, "correct": correct, "earned": round(earned, 2),
                         "points": pts, "level": item["level"], "outcome": item["outcome"]})
    return {"score": whole_score(total), "per_item": per_item}


# --- views -----------------------------------------------------------------------------------------------------------
def public_items(items: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """What a pupil sees before submitting: no key, no explanation, no marking guide."""
    keep = ("no", "type", "question", "options", "statements", "points")
    return [{k: it[k] for k in keep if k in it} for it in items]


def review_items(items: Sequence[Mapping[str, Any]], graded: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """After submitting: each question with the pupil's answer, the key and the short explanation."""
    by_no = {p["no"]: p for p in graded["per_item"]}
    out = []
    for it in items:
        p = by_no.get(it["no"], {})
        out.append({**public_items([it])[0], "answer": it["answer"], "explanation": it.get("explanation", ""),
                    "given": p.get("given"), "correct": p.get("correct", False), "earned": p.get("earned", 0)})
    return out


def answer_text(item: Mapping[str, Any]) -> str:
    if item["type"] == "mcq":
        return f"{LETTERS[item['answer']]}. {item['options'][item['answer']]}"
    if item["type"] == "dien_so":
        return str(item["answer"])
    if item["type"] == "dien_nhieu":
        return "; ".join(map(str, item["answer"]))
    return "; ".join(f"{chr(97 + i)}) {'Đ' if a else 'S'}" for i, a in enumerate(item["answer"]))


def _word_text(text: str) -> str:
    """Text for the Word file, which has no pictures: rows of animals in words, a note where a picture is missing."""
    text = re.sub(r"(?:\[\[[^\]]*\]\]\s*)+", " (Hình: xem bản in) ", _row_words(text))
    return re.sub(r" {2,}", " ", text).strip()


# --- Word export -----------------------------------------------------------------------------------------------------
def to_docx(*, title: str, class_name: str, subject: str, term: str, duration_min: Optional[int],
            views: Mapping[str, Any], items: Sequence[Mapping[str, Any]], passage: Optional[Mapping[str, Any]],
            include_answers: bool = True) -> bytes:
    """Ma trận + bản đặc tả + đề + đáp án/hướng dẫn chấm, as a Word file a teacher can print or file."""
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    doc.styles["Normal"].font.name = "Times New Roman"
    doc.styles["Normal"].font.size = Pt(13)
    doc.add_heading(title, level=1)
    doc.add_paragraph(f"Lớp: {class_name} · Môn: {subject} · {term}"
                      + (f" · Thời gian: {duration_min} phút" if duration_min else ""))

    matrix = views["matrix"]
    doc.add_heading("I. Ma trận đề", level=2)
    table = doc.add_table(rows=1, cols=9)
    table.style = "Table Grid"
    head = ["Chủ đề", "Nội dung", "M1 (câu/điểm)", "M2 (câu/điểm)", "M3 (câu/điểm)", "Số câu", "Số điểm", "Tỷ lệ %",
            "Câu số"]
    for cell, text in zip(table.rows[0].cells, head):
        cell.text = text
    for line in matrix["lines"]:
        cells = table.add_row().cells
        cells[0].text, cells[1].text = line["topic"], line["content"]
        for i, lv in enumerate(("M1", "M2", "M3")):
            c = line["cells"][lv]
            cells[2 + i].text = f"{c['count']} / {fmt(c['points'])}" if c["count"] else ""
        cells[5].text, cells[6].text = str(line["count"]), fmt(line["points"])
        cells[7].text = f"{fmt(line['percent'])}%"
        cells[8].text = ", ".join(str(n) for lv in ("M1", "M2", "M3") for n in line["cells"][lv]["questions"])
    cells = table.add_row().cells
    cells[0].text = "Tổng"
    for i, lv in enumerate(("M1", "M2", "M3")):
        t = matrix["totals"][lv]
        cells[2 + i].text = f"{t['count']} / {fmt(t['points'])} ({fmt(t['percent'])}%)"
    cells[5].text, cells[6].text = str(matrix["total"]["count"]), fmt(matrix["total"]["points"])
    cells[7].text = f"{fmt(matrix['total']['percent'])}%"

    doc.add_heading("II. Bản đặc tả đề", level=2)
    table = doc.add_table(rows=1, cols=8)
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, ["Chủ đề", "Nội dung", "Yêu cầu cần đạt", "Mức độ", "Số câu",
                                               "Số điểm", "Tỷ lệ %", "Câu số"]):
        cell.text = text
    for s in views["spec"]:
        cells = table.add_row().cells
        cells[0].text, cells[1].text, cells[2].text = s["topic"], s["content"], s["requirement"]
        cells[3].text, cells[4].text, cells[5].text = s["level_name"], str(s["count"]), fmt(s["points"])
        cells[6].text = f"{fmt(s['percent'])}%"
        cells[7].text = ", ".join(str(n) for n in s["questions"])

    doc.add_page_break()
    doc.add_heading("III. Đề kiểm tra", level=2)
    doc.add_paragraph("Họ và tên: ......................................   Lớp: ..........")
    if passage:
        doc.add_paragraph().add_run(passage.get("title", "")).bold = True
        doc.add_paragraph(passage.get("text", ""))
    for it in items:
        p = doc.add_paragraph()
        p.add_run(f"Câu {it['no']} ({fmt(it['points'])} điểm). ").bold = True
        p.add_run(_word_text(it["question"]))
        for i, opt in enumerate(it.get("options") or []):
            doc.add_paragraph(f"{LETTERS[i]}. {_word_text(opt)}")
        for i, st in enumerate(it.get("statements") or []):
            if it["type"] == "dien_nhieu":
                doc.add_paragraph(_word_text(st).replace("?", "......"))
            else:
                doc.add_paragraph(f"{chr(97 + i)}) {_word_text(st)}   ☐ Đ   ☐ S")
        if it["type"] == "dien_so":
            doc.add_paragraph("Trả lời: ..........")

    if include_answers:
        doc.add_page_break()
        doc.add_heading("IV. Đáp án và hướng dẫn chấm", level=2)
        table = doc.add_table(rows=1, cols=5)
        table.style = "Table Grid"
        for cell, text in zip(table.rows[0].cells, ["Câu", "Đáp án", "Điểm", "Hướng dẫn chấm", "Giải thích"]):
            cell.text = text
        for it in items:
            cells = table.add_row().cells
            cells[0].text, cells[1].text, cells[2].text = str(it["no"]), _word_text(answer_text(it)), fmt(it["points"])
            cells[3].text, cells[4].text = _word_text(it.get("guide", "")), it.get("explanation", "")
        doc.add_paragraph("Điểm toàn bài được làm tròn đến số nguyên: từ 0,5 trở lên làm tròn lên.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


__all__ = ["QTYPES", "QTYPE_NAMES", "check", "clean_item", "duplicate", "dung_sai_parts", "finish_item", "grade", "guide_for",
           "multi_parts", "picture_counts", "public_items", "review_items", "to_docx"]
