"""Skill report for parents: which skills the child has, which mistakes keep coming back, what improved.

Built from ``skill_attempts`` (worksheet answers, practise-again sums, review cards, nhẩm nhanh, the Toán lớp 1 ``m1_*``
skills of app/kids/math1.py, and the Tiếng Việt
``tv_*`` skills of app/kids/phonics.py, spelling.py, grammar.py, reading.py and writing.py) over the report window and the
window before it (for the trend), plus the child's review cards. Pure functions over aggregated rows, so the wording and thresholds
are tested directly; the endpoint (app/api/endpoints/family.py) only runs the queries.

A skill is
    strong    >= 5 answers and >= 90 % right
    weak      >= 3 answers and <  70 % right
    learning  anything in between (or too few answers to say)
and its trend compares this window with the previous one (both >= 3 answers): +/- 15 points or more is up / down.

Highlights are a few plain sentences a parent can act on, with a short tip for the most frequent mistake.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from app.kids import english, grammar, math1, phonics, reading, spelling, writing
from app.kids import worksheet as ws

STRONG_MIN, STRONG_ACC = 5, 90
WEAK_MIN, WEAK_ACC = 3, 70
TREND_MIN, TREND_POINTS = 3, 15
MAX_HIGHLIGHTS = 4

# What the mistake is, in a parent's words; "{op}" is the operation of the skill (cộng / trừ / nhân / chia).
MISTAKE_LABELS = {
    "forgot_carry": "quên nhớ khi {op}",
    "column_concat": "viết cả hai chữ số vào một cột khi cộng",
    "smaller_from_larger": "lấy số lớn trừ số bé ở từng hàng (chưa biết mượn)",
    "forgot_borrow": "mượn nhưng quên trả ở hàng bên cạnh",
    "table_neighbour": "nhầm sang dòng bên cạnh trong bảng nhân",
    "missing_zero": "thiếu chữ số 0 ở thương",
    "div_check": "nhầm bảng chia",
    "misaligned": "đặt tính lệch cột",
    "wrong_operation": "nhầm phép tính",
    "transposed_digits": "viết đảo chỗ các chữ số",
    "off_by_one": "đếm lệch 1",
    "word_operation": "chọn sai phép tính khi giải toán có lời văn",
    "unknown": "sai chưa rõ nguyên nhân",
}

TIPS = {
    "forgot_carry": "Cùng con đặt tính dọc và đọc to từng hàng: “7 cộng 5 bằng 12, viết 2 nhớ 1”.",
    "column_concat": "Nhắc con: mỗi hàng chỉ viết một chữ số, chữ số còn lại là số nhớ sang hàng bên trái.",
    "smaller_from_larger": "Dùng que tính hoặc tiền xu để con thấy khi số trên bé hơn thì phải “mượn” 1 chục.",
    "forgot_borrow": "Khi con đã mượn, nhắc con ghi số 1 nhỏ cạnh hàng chục để không quên trả.",
    "table_neighbour": "Mỗi ngày đọc thuộc một bảng nhân cùng con, đố nhanh vài phép không theo thứ tự.",
    "missing_zero": "Làm cùng con vài phép chia có số 0 ở giữa thương, nhấn mạnh: không chia được thì viết 0.",
    "div_check": "Dạy con nhân ngược lại để tự kiểm tra: thương × số chia phải bằng số bị chia.",
    "misaligned": "Cho con kẻ cột hoặc dùng giấy ô li để các hàng đơn vị, chục, trăm thẳng nhau.",
    "wrong_operation": "Trước khi làm, nhờ con đọc to dấu phép tính.",
    "transposed_digits": "Nhờ con đọc to kết quả trước khi viết để thấy thứ tự chữ số.",
    "off_by_one": "Nhắc con làm chậm lại và kiểm tra lại bằng cách đếm.",
    "word_operation": "Đọc đề cùng con và hỏi: bài cho biết gì, hỏi gì? Gạch chân các từ như “thêm”, “còn lại”, "
                      "“nhiều hơn”, “mỗi”, “chia đều”, rồi vẽ sơ đồ hoặc dùng đồ vật thật để con thấy phép tính.",
}

# Skills practised by choosing (Tiếng Việt ``tv_*``, Toán lớp 1 ``m1_*``, Tiếng Anh ``en_*``): label, mistake, tip.
_TV_TOPICS = {**phonics.TOPICS, **spelling.TOPICS, **grammar.TOPICS, **reading.TOPICS, **writing.TOPICS,
              **math1.TOPICS, **english.TOPICS}

_OP_WORD = {"add": "cộng", "sub": "trừ", "mul": "nhân", "div": "chia"}


@dataclass
class _Tally:
    answered: int = 0
    correct: int = 0
    mistakes: Counter = field(default_factory=Counter)

    @property
    def accuracy(self) -> Optional[int]:
        return round(100 * self.correct / self.answered) if self.answered else None


@dataclass
class SkillLine:
    skill: str
    label: str
    answered: int
    correct: int
    accuracy: int
    status: str                          # weak | learning | strong
    trend: str                           # up | down | steady | new
    previous_accuracy: Optional[int]
    top_mistake: Optional[Dict] = None   # {code, label, count, tip}


@dataclass
class SkillReport:
    answered: int
    correct: int
    skills: List[SkillLine]
    highlights: List[str]


def skill_label(skill: str) -> str:
    return _TV_TOPICS[skill].label if skill in _TV_TOPICS else ws.skill_label(skill)


def mistake_label(code: str, skill: str) -> str:
    if skill in _TV_TOPICS:
        return _TV_TOPICS[skill].mistake
    op = _OP_WORD.get(skill.split("_")[0], "tính")
    return MISTAKE_LABELS.get(code, MISTAKE_LABELS["unknown"]).format(op=op)


def _status(t: _Tally) -> str:
    if t.answered >= STRONG_MIN and t.accuracy >= STRONG_ACC:
        return "strong"
    if t.answered >= WEAK_MIN and t.accuracy < WEAK_ACC:
        return "weak"
    return "learning"


def _trend(cur: _Tally, prev: Optional[_Tally]) -> str:
    if prev is None or prev.answered < TREND_MIN:
        return "new"
    if cur.answered < TREND_MIN:
        return "steady"
    diff = cur.accuracy - prev.accuracy
    if diff >= TREND_POINTS:
        return "up"
    if diff <= -TREND_POINTS:
        return "down"
    return "steady"


def build(rows: Iterable[Tuple[str, bool, Optional[str], bool, int]]) -> SkillReport:
    """``rows``: (skill, is_correct, error_code, in_current_window, count) aggregated from ``skill_attempts``."""
    current: Dict[str, _Tally] = defaultdict(_Tally)
    previous: Dict[str, _Tally] = defaultdict(_Tally)
    for skill, is_correct, error_code, in_current, count in rows:
        tally = (current if in_current else previous)[skill]
        tally.answered += count
        if is_correct:
            tally.correct += count
        elif error_code and error_code != "not_a_number":
            tally.mistakes[error_code] += count

    lines: List[SkillLine] = []
    for skill, t in current.items():
        prev = previous.get(skill)
        top = None
        if t.mistakes:
            code, count = t.mistakes.most_common(1)[0]
            tip = _TV_TOPICS[skill].parent_tip if skill in _TV_TOPICS else TIPS.get(code)
            top = {"code": code, "label": mistake_label(code, skill), "count": count, "tip": tip}
        lines.append(SkillLine(
            skill=skill, label=skill_label(skill), answered=t.answered, correct=t.correct, accuracy=t.accuracy,
            status=_status(t), trend=_trend(t, prev),
            previous_accuracy=prev.accuracy if prev and prev.answered else None, top_mistake=top,
        ))
    order = {"weak": 0, "learning": 1, "strong": 2}
    lines.sort(key=lambda s: (order[s.status], -(s.answered - s.correct), -s.answered, s.skill))

    return SkillReport(
        answered=sum(t.answered for t in current.values()),
        correct=sum(t.correct for t in current.values()),
        skills=lines,
        highlights=_highlights(lines),
    )


def _highlights(lines: List[SkillLine]) -> List[str]:
    if not lines:
        return ["Trong thời gian này con chưa làm bài toán hay bài tiếng Việt nào."]
    out: List[str] = []
    for s in [s for s in lines if s.status == "weak"][:2]:
        label = s.label[0].lower() + s.label[1:]
        if s.top_mistake and s.top_mistake["count"] >= 2:
            out.append(f"Con hay {s.top_mistake['label']} ({s.top_mistake['count']} lần), ở phần {label}.")
        else:
            out.append(f"Con còn sai nhiều ở phần {label} ({s.correct}/{s.answered} bài đúng).")
    for s in [s for s in lines if s.trend == "up"][:2]:
        label = s.label[0].lower() + s.label[1:]
        out.append(f"Con đã tiến bộ ở phần {label}: từ {s.previous_accuracy}% lên {s.accuracy}% bài đúng.")
    for s in [s for s in lines if s.trend == "down"][:1]:
        label = s.label[0].lower() + s.label[1:]
        out.append(f"Phần {label} kém hơn trước: từ {s.previous_accuracy}% xuống {s.accuracy}% bài đúng.")
    strong = [s for s in lines if s.status == "strong" and s.trend != "up"]
    if strong:
        s = max(strong, key=lambda x: x.answered)
        label = s.label[0].lower() + s.label[1:]
        out.append(f"Con làm tốt phần {label} ({s.accuracy}% bài đúng).")
    if not out:
        total = sum(s.answered for s in lines)
        right = sum(s.correct for s in lines)
        out.append(f"Con đã làm {total} bài, đúng {right} bài. Cần thêm bài để thấy rõ điểm mạnh, điểm yếu.")
    return out[:MAX_HIGHLIGHTS]
