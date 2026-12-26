"""What each pupil should work on after a practice test: advice for the teacher (never shown to pupils or parents).

Code decides, the model only words it. From the marks of the pupil's FIRST attempt, per learning outcome
(``app.school.curriculum``):

* **status** — under ``SUPPORT`` % of the points: ``support``; under ``SECURE`` %: ``learning``; else secure;
* **level** — the lowest level (M1 → M3) under ``SECURE`` %: M1 = teach again with objects and pictures, M2 = more
  practice, M3 = apply. It picks the class activity from ``advice_library/lop<grade>.json``;
* **blank** — at least half of the questions missed were left empty: the pupil may not have read them or run out of time;
* **trend** — against the pupil's own earlier tests on the same outcome (never against classmates);
* **unsure** — a single question, or a mostly empty paper, is not enough to call an outcome weak.

``build`` returns these facts, ``render`` words them from fixed sentences, and ``prompt`` / ``accept`` let the model
write a more natural paragraph from that text, refused when it adds a number, a label or anything else not given.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from asa_common.moderation import contains_cjk
from pydantic import BaseModel

from app.kids import elo, skill_report
from app.school.curriculum import LEVELS, OUTCOMES

SUPPORT, SECURE = 50, 80        # the same bands as the class "Mức thành thạo" table
TREND_POINTS = 15
MAX_PRIORITIES, MAX_STRENGTHS = 2, 2
MIN_TEXT, MAX_TEXT = 60, 900
RECHECK = "Sau 1–2 tuần, cho em làm 3–5 câu cùng dạng (có thể hỏi miệng); đúng từ 80% thì chuyển sang nội dung tiếp theo."

_DIR = Path(__file__).resolve().parent / "advice_library"


class LibraryError(ValueError):
    pass


def _load(directory: Path = _DIR) -> Dict[str, Dict[str, Any]]:
    """Outcome id → {"practice", "practice_text", "activities"}; every outcome of the curriculum must have its own."""
    taught = {}
    for bank in elo.banks().values():
        taught.update(bank.topics)
    out: Dict[str, Dict[str, Any]] = {}
    for path in sorted(directory.glob("lop*.json")):
        for oid, entry in json.loads(path.read_text(encoding="utf-8"))["outcomes"].items():
            outcome = OUTCOMES.get(oid)
            if outcome is None:
                raise LibraryError(f"{path.name}: unknown outcome {oid}")
            if set(entry["activities"]) != set(outcome.levels) or not all(entry["activities"].values()):
                raise LibraryError(f"{path.name}: {oid} needs one activity for each of {', '.join(outcome.levels)}")
            if entry.get("practice") and entry["practice"] not in taught:
                raise LibraryError(f"{path.name}: {oid}: unknown practice topic {entry['practice']}")
            out[oid] = entry
    missing = set(OUTCOMES) - set(out)
    if missing:
        raise LibraryError(f"no activities for {', '.join(sorted(missing))}")
    return out


LIBRARY = _load()


# --- the facts -------------------------------------------------------------------------------------------------------
def _blank(item: Mapping[str, Any]) -> bool:
    given = item.get("given")
    return given is None or (isinstance(given, list) and all(g is None for g in given))


def _percent(items: Iterable[Mapping[str, Any]]) -> Optional[int]:
    items = list(items)
    total = sum(p["points"] for p in items)
    return round(100 * sum(p["earned"] for p in items) / total) if total else None


def _activity(outcome: str, level: str) -> str:
    return LIBRARY[outcome]["activities"][level]


def _practice(outcome: str) -> Optional[str]:
    entry = LIBRARY[outcome]
    return skill_report.skill_label(entry["practice"]) if entry.get("practice") else entry.get("practice_text")


def _line(oid: str, items: List[Mapping[str, Any]], before: List[Mapping[str, Any]], mostly_blank: bool) -> Dict:
    percent, earlier = _percent(items), _percent(before)
    wrong = [p for p in items if not p["correct"]]
    low = [lv for lv in LEVELS if (pc := _percent(p for p in items if p["level"] == lv)) is not None and pc < SECURE]
    levels = OUTCOMES[oid].levels
    unsure = None
    if percent < SECURE:
        if mostly_blank:
            unsure = "blank"
        elif len(items) == 1 and (earlier is None or earlier >= SECURE):
            unsure = "one"
    trend = None
    if earlier is not None:
        trend = "up" if percent - earlier >= TREND_POINTS else "down" if earlier - percent >= TREND_POINTS else "same"
    level = next((lv for lv in low if lv in levels), levels[0]) if percent < SECURE else levels[-1]
    return {
        "outcome": oid, "text": OUTCOMES[oid].text.rstrip(". "), "percent": percent, "questions": len(items),
        "status": "secure" if percent >= SECURE else "unsure" if unsure else
                  "support" if percent < SUPPORT else "learning",
        "unsure": unsure, "level": level, "wrong": [p["no"] for p in wrong],
        "blank": bool(wrong) and 2 * sum(_blank(p) for p in wrong) >= len(wrong), "trend": trend,
        "lost": round(sum(p["points"] - p["earned"] for p in items), 2),
    }


def build(per_item: Sequence[Mapping[str, Any]], earlier: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """Facts from the graded questions (``paper.grade``) and those of the pupil's earlier tests (first attempts)."""
    known = [p for p in per_item if p["outcome"] in LIBRARY]
    mostly_blank = bool(known) and 2 * sum(_blank(p) for p in known) >= len(known)
    by_outcome: Dict[str, List[Mapping[str, Any]]] = {}
    for p in known:
        by_outcome.setdefault(p["outcome"], []).append(p)
    lines = [_line(oid, items, [p for p in earlier if p["outcome"] == oid], mostly_blank)
             for oid, items in by_outcome.items() if _percent(items) is not None]
    weak = sorted((x for x in lines if x["status"] != "secure"),
                  key=lambda x: (x["status"] == "unsure", LEVELS.index(x["level"]), OUTCOMES[x["outcome"]].term,
                                 -x["lost"], x["outcome"]))
    strong = sorted((x for x in lines if x["status"] == "secure"),
                    key=lambda x: (-x["percent"], -x["questions"], x["outcome"]))

    def with_activity(x: Dict) -> Dict:
        return {**x, "activity": _activity(x["outcome"], x["level"]), "practice": _practice(x["outcome"])}

    extension = None
    if strong and not weak:                     # everything secure: a harder task on what was tested
        extension = with_activity(max(strong, key=lambda x: LEVELS.index(x["level"])))
    return {"mostly_blank": mostly_blank, "strengths": strong[:MAX_STRENGTHS],
            "priorities": [with_activity(x) for x in weak[:MAX_PRIORITIES]], "more": max(0, len(weak) - MAX_PRIORITIES),
            "extension": extension, "recheck": RECHECK if weak else None}


def need(facts: Mapping[str, Any]) -> int:
    """How much help is needed, to list pupils: 3 support, 2 learning, 1 to be checked, 0 all secure."""
    rank = {"support": 3, "learning": 2, "unsure": 1}
    return max((rank[x["status"]] for x in facts.get("priorities", ())), default=0)


# --- wording ---------------------------------------------------------------------------------------------------------
def _nos(x: Mapping[str, Any]) -> str:
    return "câu " + ", ".join(str(n) for n in x["wrong"])


def render(facts: Mapping[str, Any]) -> str:
    out: List[str] = []
    if facts["mostly_blank"]:
        out.append("Em bỏ trống từ một nửa số câu trở lên, nên chưa thể kết luận về năng lực. Thầy/cô xem em có đọc "
                   "được đề và có đủ thời gian không, rồi cho em làm lại hoặc hỏi miệng.")
    if facts["strengths"]:
        out.append("Em làm tốt: " + "; ".join(
            f"“{x['text']}”" + (" (tiến bộ so với các bài trước)" if x["trend"] == "up" else "")
            for x in facts["strengths"]) + ".")
    for x in facts["priorities"]:
        if x["unsure"] == "one":
            out.append(f"Bài chỉ có một câu về “{x['text']}” và em chưa làm đúng hoàn toàn ({_nos(x)}), nên cần kiểm "
                       "tra thêm trước khi kết luận.")
        elif x["unsure"] == "blank":
            out.append(f"Cần kiểm tra lại yêu cầu “{x['text']}” ({_nos(x)}).")
        else:
            lead = "Em cần được hỗ trợ ở" if x["status"] == "support" else "Em đang tiến bộ nhưng chưa vững ở"
            out.append(f"{lead} yêu cầu “{x['text']}”: đạt {x['percent']}% số điểm, xem {_nos(x)}.")
        if x["blank"] and not facts["mostly_blank"]:
            out.append("Phần lớn các câu sai này em bỏ trống: thầy/cô xem em có đọc được đề và có đủ thời gian không.")
        if x["trend"] == "up":
            out.append("Ở yêu cầu này em đã tiến bộ so với các bài trước của chính em.")
        elif x["trend"] == "down":
            out.append("Ở yêu cầu này kết quả thấp hơn các bài trước của chính em.")
    if facts["extension"]:
        out.append("Em đã vững các nội dung của bài này, có thể giao thêm hoạt động nâng cao.")
    return " ".join(out) or "Chưa đủ dữ liệu để nhận xét."


class AdviceText(BaseModel):
    nhan_xet: str


def prompt(facts: Mapping[str, Any]) -> str:
    """The request to the model. It holds no name: the pupil is "em"."""
    todo = [x["activity"] for x in facts["priorities"]] or ([facts["extension"]["activity"]] if facts["extension"] else [])
    return "\n".join([
        "Bạn viết ghi chú chuyên môn cho GIÁO VIÊN lớp 1 về một học sinh sau bài kiểm tra. Học sinh không đọc ghi chú này.",
        "Hãy viết lại KẾT QUẢ dưới đây thành một đoạn 3–5 câu tiếng Việt tự nhiên, cụ thể: điều em làm tốt, điều cần "
        "ưu tiên, rồi việc thầy/cô nên làm theo HOẠT ĐỘNG.",
        "Luôn nói với thầy/cô, ví dụ: “Em đọc đúng các âm đã học. Em cần được hỗ trợ ở phần ghép vần. Thầy/cô nên cho "
        "em ghép thẻ chữ rồi đọc to từng tiếng.” Không viết lời khuyên, lời động viên hay lời chúc gửi học sinh "
        "(không viết “em hãy”, “em nên”, “cố gắng nhé”).",
        "Giữ đúng mức độ: chỗ ghi cần được hỗ trợ thì viết là cần được hỗ trợ, không nói nhẹ đi.",
        "Quy tắc: gọi học sinh là “em”; chỉ dùng thông tin đã cho; không thêm số liệu; không so sánh với bạn khác; "
        "không gắn nhãn học sinh; không đoán nguyên nhân về sức khoẻ, tính cách hay gia đình; chỗ nào ghi cần kiểm tra "
        "thêm thì không được nói là em chưa biết; không dùng gạch đầu dòng.",
        f"KẾT QUẢ: {render(facts)}",
        "HOẠT ĐỘNG: " + (" ".join(todo) or "không có"),
    ])


_BANNED = re.compile(
    r"(?<!\w)(yếu|kém|lười|chậm|dốt|ngu|hư|thua|tệ|bệnh|tự kỉ|tự kỷ|tăng động|rối loạn|khuyết tật|bố mẹ|cha mẹ|"
    r"phụ huynh|gia đình|so với (?:các |những )?bạn|cả lớp)(?!\w)", re.IGNORECASE)
# Written to the pupil, or in the model's own voice, instead of to the teacher.
_WRONG_READER = re.compile(
    r"(?<!\w)(em hãy|em nên|em (?:cũng )?có thể|hãy (?:tiếp tục )?cố gắng|cố gắng nhé|mong em|chúc em|tôi|mình tin)(?!\w)",
    re.IGNORECASE)
_VIETNAMESE = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.IGNORECASE)
_NUMBER = re.compile(r"\d+")


def accept(text: Any, facts: Mapping[str, Any]) -> Optional[str]:
    """The model's paragraph, tidied, or None when it cannot be shown."""
    if not isinstance(text, str):
        return None
    text = " ".join(text.replace("*", "").split())
    if not MIN_TEXT <= len(text) <= MAX_TEXT or contains_cjk(text) or not _VIETNAMESE.search(text):
        return None
    if _WRONG_READER.search(text):
        return None
    if _BANNED.search(text) or set(_NUMBER.findall(text)) - set(_NUMBER.findall(prompt_facts(facts))):
        return None
    return text


def prompt_facts(facts: Mapping[str, Any]) -> str:
    """Only what the model was told about the pupil (not the rules, whose numbers are not facts)."""
    return prompt(facts).split("KẾT QUẢ: ", 1)[1]
