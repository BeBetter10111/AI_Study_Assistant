"""Toán lớp 1 by choosing: the parts of the lớp 1 programme that are not sums (CT GDPT 2018, Toán 1).

Sums (cộng / trừ trong phạm vi 10, 100) are practised on worksheets, in nhẩm nhanh and on review cards. What a
six-year-old also learns, and what this bank covers, is:
* đếm — how many things in a picture (1–10), drawn in groups of five as on the school's ten-frames;
* so sánh — >, < or = between two numbers (within 10, then within 100);
* tách, gộp số — "7 gồm 3 và mấy?", "3 và 4 gộp lại được mấy?" (within 10);
* số liền trước, liền sau — within 100;
* đọc số — 15 "mười lăm", 21 "hai mươi mốt", 34 "ba mươi tư" (within 100);
* hình phẳng — hình tròn, vuông, tam giác, chữ nhật;
* xem giờ đúng — a clock face with the minute hand on 12;
* các ngày trong tuần.

Items run on the engine of Tiếng Việt practice (app/kids/tv_practice.py): sessions bring missed items back, answers
are stored in ``skill_attempts`` (skill ``m1_*``) and the parent's report shows each topic. Unlike the Tiếng Việt
banks, items are generated here by fixed loops (no randomness, never the LLM), so they are right by construction;
an item id is ``<topic>:<index>`` in its list, so **only add items at the end of a topic's list** and never change a
topic's code: stored answers refer to the ids.

A picture in an item's text is a token the web app draws: ``[[shape:<kind>:<colour>:<variant>]]`` (kind: tron,
vuong, tamgiac, chunhat, thoi, bauduc: letters only, see ``SHAPES``) and ``[[clock:<hour>]]``. Every item is read aloud (lớp 1 cannot read yet): ``say_for``.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

from app.kids.tv_practice import GAP, MARK, Bank, Item, Topic

GRADE = 1


# --- number words ----------------------------------------------------------------------------------------------------
_DIGIT = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]


def read_number(n: int) -> str:
    """How a number up to 100 is read, as taught in lớp 1: 15 mười lăm, 21 hai mươi mốt, 24 hai mươi tư."""
    if not 0 <= n <= 100:
        raise ValueError(n)
    if n == 100:
        return "một trăm"
    if n < 10:
        return _DIGIT[n]
    tens, units = divmod(n, 10)
    head = "mười" if tens == 1 else f"{_DIGIT[tens]} mươi"
    if units == 0:
        return head
    if units == 5:
        tail = "lăm"
    elif units == 1 and tens >= 2:
        tail = "mốt"
    elif units == 4 and tens >= 2:
        tail = "tư"
    else:
        tail = _DIGIT[units]
    return f"{head} {tail}"


# --- the topics ------------------------------------------------------------------------------------------------------
Row = Tuple[str, Sequence[str], str, str]       # text, options (right one first), answer, said aloud


def _three(right: int, near: Sequence[int], low: int = 0, high: int = 100) -> List[int]:
    """``right`` and two other numbers: the first of ``near`` that are in [low, high] and differ."""
    out = [right]
    for n in near:
        if low <= n <= high and n not in out:
            out.append(n)
        if len(out) == 3:
            return out
    raise ValueError(right)


_THINGS = [("🍎", "quả táo"), ("🐟", "con cá"), ("⭐", "ngôi sao"), ("🎈", "quả bóng bay"), ("🐥", "con gà con"),
           ("🌸", "bông hoa"), ("🚗", "chiếc ô tô"), ("🍌", "quả chuối"), ("🐞", "con bọ rùa"), ("✏️", "cái bút chì")]


def _count_rows() -> List[Row]:
    rows = []
    for k in range(3):
        for n in range(1, 11):
            emoji, name = _THINGS[(n + 3 * k) % len(_THINGS)]
            picture = " ".join(emoji * min(5, n - i) for i in range(0, n, 5))   # in fives, as on a ten-frame
            options = _three(n, (n + 1, n - 1, n + 2, n - 2), low=1, high=10)
            rows.append((picture, [str(o) for o in options], str(n), f"Có mấy {name}?"))
    return rows


_COMPARE = [(7, 5), (3, 8), (6, 6), (9, 4), (2, 10), (5, 5), (8, 9), (10, 7), (1, 0), (4, 4), (0, 3), (6, 2),
            (45, 54), (38, 30), (71, 17), (60, 60), (29, 92), (55, 51), (83, 88), (100, 99), (46, 64), (19, 21),
            (70, 69), (33, 33), (58, 85), (90, 9), (12, 21), (67, 76)]


def _compare_rows() -> List[Row]:
    rows = []
    for a, b in _COMPARE:
        sign = ">" if a > b else "<" if a < b else "="
        rows.append((f"{a} {GAP} {b}", [sign] + [s for s in (">", "<", "=") if s != sign], sign,
                     f"Chọn dấu đúng để điền giữa {a} và {b}."))
    return rows


def _parts_rows() -> List[Row]:
    rows = []
    for whole, part in [(5, 2), (7, 3), (6, 4), (8, 5), (9, 6), (10, 3), (4, 1), (10, 7), (9, 2), (6, 3), (8, 1),
                        (7, 5), (10, 5), (5, 4), (9, 4), (8, 6)]:
        rest = whole - part
        options = _three(rest, (rest + 1, rest - 1, whole, rest + 2), low=0, high=10)
        rows.append((f"{whole} gồm {part} và {GAP}", [str(o) for o in options], str(rest),
                     f"{whole} gồm {part} và mấy?"))
    for a, b in [(3, 4), (2, 5), (6, 3), (4, 4), (1, 8), (5, 5), (7, 2), (3, 6), (2, 2), (4, 6), (8, 2), (1, 5)]:
        whole = a + b
        options = _three(whole, (whole - 1, whole + 1, whole + 2), low=1, high=11)
        rows.append((f"{a} và {b} gộp lại được {GAP}", [str(o) for o in options], str(whole),
                     f"{a} và {b} gộp lại được mấy?"))
    return rows


def _neighbour_rows() -> List[Row]:
    rows = []
    for n in [7, 9, 15, 19, 29, 40, 55, 69, 80, 99, 23, 49, 10, 61]:
        after = n + 1
        options = _three(after, (n - 1, n + 10, after + 1, n - 10), low=0, high=100)
        rows.append((f"Số liền sau của {n} là {GAP}", [str(o) for o in options], str(after),
                     f"Số liền sau của {n} là số nào?"))
    for n in [6, 10, 20, 31, 50, 47, 70, 100, 12, 60, 85, 39, 2, 91]:
        before = n - 1
        options = _three(before, (n + 1, n - 10, before - 1), low=0, high=100)
        rows.append((f"Số liền trước của {n} là {GAP}", [str(o) for o in options], str(before),
                     f"Số liền trước của {n} là số nào?"))
    return rows


def _read_rows() -> List[Row]:
    rows = []
    for n in [15, 11, 21, 25, 34, 10, 20, 45, 51, 17, 61, 75, 14, 81, 95, 100, 36, 50, 65, 71, 12, 44]:
        tens, units = divmod(n, 10)
        swapped = units * 10 + tens if units else None
        near = [m for m in (swapped, n + 10, n - 10, n + 1, n - 1) if m is not None and 0 <= m <= 100]
        options = _three(n, near)
        rows.append((str(n), [read_number(o) for o in options], read_number(n), "Số này đọc là gì?"))
    return rows


# Shape kinds in a picture token: letters only. "_" is the gap of an item and "*" marks a word, so a token holding
# either would be cut there by the web app (``_build`` checks it).
SHAPES = {"tron": "hình tròn", "vuong": "hình vuông", "tamgiac": "hình tam giác", "chunhat": "hình chữ nhật",
          "thoi": "hình thoi", "bauduc": "hình bầu dục"}
_FIRST_FOUR = ["tron", "vuong", "tamgiac", "chunhat"]     # the first items: keep their order (ids refer to it)
_COLOURS = ["do", "xanh", "vang", "tim"]
_VARIANTS = {"tron": ["to", "nho"], "vuong": ["to", "nho"], "tamgiac": ["deu", "vuong", "bet"],
             "chunhat": ["ngang", "dung"]}
# Added later (appended, so the ids above stay): hình thoi and hình bầu dục, and the shapes each is mistaken for
# among the choices (vuông / thoi / chữ nhật, tròn / bầu dục).
_MORE_SHAPES = [
    ("thoi", "do", "dung", ["vuong", "chunhat", "tamgiac"]),
    ("bauduc", "xanh", "ngang", ["tron", "chunhat", "thoi"]),
    ("thoi", "xanh", "ngang", ["vuong", "chunhat", "bauduc"]),
    ("bauduc", "do", "dung", ["tron", "chunhat", "tamgiac"]),
    ("tron", "xanh", "vua", ["bauduc", "vuong", "thoi"]),
    ("vuong", "tim", "vua", ["thoi", "chunhat", "tron"]),
    ("thoi", "vang", "dung", ["vuong", "tamgiac", "bauduc"]),
    ("bauduc", "tim", "ngang", ["tron", "thoi", "chunhat"]),
    ("chunhat", "xanh", "dai", ["vuong", "thoi", "bauduc"]),
    ("thoi", "tim", "ngang", ["chunhat", "vuong", "tron"]),
    ("bauduc", "vang", "dung", ["tron", "vuong", "thoi"]),
]


def _shape_rows() -> List[Row]:
    rows = []
    for i, colour in enumerate(_COLOURS):
        for kind in _FIRST_FOUR:
            name = SHAPES[kind]
            variants = _VARIANTS[kind]
            variant = variants[i % len(variants)]
            others = [SHAPES[k] for k in _FIRST_FOUR if k != kind]
            rows.append((f"[[shape:{kind}:{colour}:{variant}]]", [name, *others], name, "Đây là hình gì?"))
    for i, colour in enumerate(reversed(_COLOURS)):
        for kind in _FIRST_FOUR:
            name = SHAPES[kind]
            variants = _VARIANTS[kind]
            variant = variants[(i + 1) % len(variants)]
            text = f"[[shape:{kind}:{colour}:{variant}]]"
            if any(r[0] == text for r in rows):
                continue
            others = [SHAPES[k] for k in _FIRST_FOUR if k != kind]
            rows.append((text, [name, *others], name, "Đây là hình gì?"))
    for kind, colour, variant, mistaken_for in _MORE_SHAPES:
        rows.append((f"[[shape:{kind}:{colour}:{variant}]]", [SHAPES[kind], *(SHAPES[k] for k in mistaken_for)],
                     SHAPES[kind], "Đây là hình gì?"))
    return rows


def _clock_rows() -> List[Row]:
    rows = []
    for h in [3, 7, 12, 9, 1, 6, 10, 4, 8, 2, 11, 5]:
        mirror = 12 - h if h not in (6, 12) else (h - 1)
        options = _three(h, (12 if h != 12 else 6, mirror, h % 12 + 1), low=1, high=12)
        rows.append((f"[[clock:{h}]]", [f"{o} giờ" for o in options], f"{h} giờ", "Đồng hồ chỉ mấy giờ?"))
    return rows


DAYS = ["thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật"]


def _day_rows() -> List[Row]:
    rows = []
    for i, day in enumerate(DAYS):
        nxt, after_next = DAYS[(i + 1) % 7], DAYS[(i + 2) % 7]
        rows.append((f"Hôm nay là {day}. Ngày mai là {GAP}", [nxt, after_next, DAYS[(i - 1) % 7]], nxt,
                     f"Hôm nay là {day}. Ngày mai là thứ mấy?"))
    for i, day in enumerate(DAYS):
        prev = DAYS[(i - 1) % 7]
        rows.append((f"Hôm nay là {day}. Hôm qua là {GAP}", [prev, DAYS[(i + 1) % 7], DAYS[(i - 2) % 7]], prev,
                     f"Hôm nay là {day}. Hôm qua là thứ mấy?"))
    rows.append((f"Một tuần lễ có {GAP} ngày", ["7", "5", "6"], "7", "Một tuần lễ có mấy ngày?"))
    return rows


_SPECS = [
    # code, title (for the child), label (report), rule, parent tip, mistake, ask, rows
    ("m1_dem", "🍎 Đếm", "Toán 1: đếm số lượng",
     "Chạm vào từng hình và đếm to: một, hai, ba… Hình cuối cùng em đếm đến là số cần tìm.",
     "Cho con đếm đồ vật thật (kẹo, đũa, đồ chơi), chạm tay vào từng cái và đếm thành tiếng.",
     "đếm sai số lượng", "Đếm xem có bao nhiêu nhé!", _count_rows),
    ("m1_so_sanh", "⚖️ So sánh số", "Toán 1: so sánh số (>, <, =)",
     "Đầu nhọn của dấu chỉ vào số bé hơn: 7 > 5, 3 < 8. Hai số bằng nhau thì dùng dấu =. Số có hai chữ số: so "
     "hàng chục trước, hàng chục bằng nhau mới so hàng đơn vị.",
     "Dạy con mẹo “miệng cá sấu há về phía số lớn hơn”; với số có hai chữ số, so hàng chục trước.",
     "nhầm dấu >, <", "Chọn dấu đúng nhé!", _compare_rows),
    ("m1_tach_gop", "🧩 Tách, gộp số", "Toán 1: tách, gộp số trong phạm vi 10",
     "Tách: 7 gồm 3 và 4 vì 3 với 4 gộp lại được 7. Em có thể đếm thêm trên ngón tay: 3… 4, 5, 6, 7.",
     "Dùng 10 hạt hoặc que tính: chia thành hai phần rồi hỏi con mỗi phần mấy, gộp lại mấy.",
     "chưa thuộc tách, gộp số", None, _parts_rows),
    ("m1_lien_sau", "🔢 Số liền trước, liền sau", "Toán 1: số liền trước, số liền sau",
     "Số liền sau thì thêm 1 (29 → 30), số liền trước thì bớt 1 (40 → 39).",
     "Đếm xuôi, đếm ngược cùng con qua các số tròn chục (28, 29, 30, 31…).",
     "nhầm số liền trước, liền sau", None, _neighbour_rows),
    ("m1_doc_so", "🗣️ Đọc số", "Toán 1: đọc số đến 100",
     "Đọc hàng chục trước rồi hàng đơn vị: 45 là bốn mươi lăm. Nhớ: 5 đứng sau mươi, mười đọc là “lăm”; "
     "1 đứng sau mươi đọc là “mốt”; 4 đứng sau mươi thường đọc là “tư”.",
     "Chỉ số trên lịch, bảng số cho con đọc; chú ý các số có 1, 4, 5 ở hàng đơn vị (21, 24, 25).",
     "đọc sai số", "Số này đọc là gì?", _read_rows),
    ("m1_hinh", "🔺 Hình phẳng", "Toán 1: nhận dạng hình",
     "Hình tròn tròn đều, không có góc; hình bầu dục giống quả trứng, dài hơn hình tròn. Hình vuông có 4 cạnh dài "
     "bằng nhau và 4 góc vuông. Hình thoi cũng có 4 cạnh bằng nhau nhưng trông như bị nghiêng, đứng trên một góc. "
     "Hình chữ nhật có 4 cạnh, 2 cạnh dài và 2 cạnh ngắn. Hình tam giác có 3 cạnh.",
     "Cùng con tìm các hình trong nhà: mặt đồng hồ (tròn), quả trứng (bầu dục), cửa (chữ nhật), miếng bánh cắt "
     "chéo (tam giác), con diều (thoi).",
     "nhầm tên hình", "Đây là hình gì?", _shape_rows),
    ("m1_xem_gio", "🕒 Xem giờ", "Toán 1: xem giờ đúng",
     "Kim ngắn chỉ giờ, kim dài chỉ phút. Kim dài chỉ số 12 thì là giờ đúng: kim ngắn chỉ số mấy là mấy giờ.",
     "Cho con xem đồng hồ kim ở nhà vào các giờ đúng (7 giờ đi học, 11 giờ ăn trưa…).",
     "đọc nhầm kim giờ, kim phút", "Đồng hồ chỉ mấy giờ?", _clock_rows),
    ("m1_ngay_tuan", "📅 Ngày trong tuần", "Toán 1: các ngày trong tuần",
     "Một tuần có 7 ngày: thứ Hai, thứ Ba, thứ Tư, thứ Năm, thứ Sáu, thứ Bảy, Chủ nhật. Sau Chủ nhật lại là thứ Hai.",
     "Mỗi sáng hỏi con hôm nay thứ mấy, ngày mai thứ mấy; treo một tờ lịch tuần ở chỗ con hay nhìn.",
     "nhầm thứ tự các ngày trong tuần", None, _day_rows),
]


def _build() -> Tuple[List[Topic], Dict[str, str]]:
    topics, said = [], {}
    for code, title, label, rule, tip, mistake, ask, make in _SPECS:
        items = []
        for i, (text, options, answer, say) in enumerate(make()):
            options = tuple(options)
            assert answer in options and len(set(options)) == len(options), (code, text, options)
            assert text.count(GAP) <= 1, (code, text)
            for token in re.findall(r"\[\[.*?\]\]", text):
                assert GAP not in token and MARK not in token, (code, text)
            item = Item(f"{code}:{i}", code, text, options, answer)
            items.append(item)
            said[item.id] = say
        assert len({it.text for it in items}) == len(items), code
        topics.append(Topic(code, title, label, GRADE, rule, tip, tuple(items), mistake=mistake, ask=ask,
                            last_grade=GRADE))
    return topics, said


class _MathBank(Bank):
    """Each item has its own words to read aloud (a template could not say "Có mấy quả táo?")."""

    def __init__(self, topics: Sequence[Topic], said: Dict[str, str]):
        self._said = said
        super().__init__("math", topics, unit="câu", error_code="math_concept")

    def say_for(self, it: Item) -> Optional[str]:
        return self._said[it.id]


_TOPICS, _SAID = _build()
BANK = _MathBank(_TOPICS, _SAID)
TOPICS: Dict[str, Topic] = BANK.topics
ITEMS: Dict[str, Item] = BANK.items
