"""Questions built by code (mẫu chuẩn): exact keys, valid pictures, no AI call.

Every requirement whose questions are numbers, pictures or sounds (đếm, so sánh, cộng trừ, hình, đồng hồ, lịch, âm,
vần, dấu thanh, chính tả) is written here from fixed sentence frames and numbers drawn by ``rng``; the key is
computed, so it is right by construction, and picture tokens are written only here, always in the form the web app
draws (``[[shape:<kind>:<colour>:<variant>]]``, ``[[clock:<hour>]]``). Bài toán có lời văn (T1.SO.06, T1.SO.10) are
told from fixed stories (gộp, thêm, bớt; "lúc đầu có bao nhiêu" at Mức 3) with the numbers drawn here. Requirements
that need real sentences (đọc hiểu, từ ngữ) are left to the AI (``generation``). Solids and a bar on a ruler are
drawn with ``[[khoi:<kind>:<colour>:<variant>]]`` and ``[[thuoc:<cm>:<colour>]]``, a train or a house made of shapes with
``[[tau:<windows>:<wheels>]]`` and ``[[nha:<windows>]]``.

A question with several blanks (``dien_nhieu``) has ``statements`` blanks; its frames follow the usual lớp 1 term test
(đếm nhiều nhóm, tính nhẩm nhiều phép, bộ ba số, dãy số, xếp thứ tự, đếm hình trong hình ghép).

``make(outcome, level, qtype, rng, used, statements)`` returns one raw item (question, options / statements, answer,
explanation, ``key``) or None when there is no frame for that cell. ``key`` names what the question asks (e.g.
``cong|3|4``): two questions with the same key ask the same thing, so ``used`` keeps a paper free of repeats.
"""
from __future__ import annotations

import random
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from app.kids import phonics, spelling
from app.kids.math1 import DAYS, read_number
from app.kids.tv_practice import GAP, marked_word, plain
from app.school.paper import ROW_ANIMALS, SCENES, picture_counts

Raw = Dict[str, Any]
Built = Optional[Tuple[str, Raw]]
TRIES = 40

_THINGS = [("🍎", "quả táo"), ("🐟", "con cá"), ("⭐", "ngôi sao"), ("🎈", "quả bóng bay"), ("🐥", "con gà con"),
           ("🌸", "bông hoa"), ("🚗", "chiếc ô tô"), ("🍌", "quả chuối"), ("🐞", "con bọ rùa"), ("✏️", "cái bút chì")]
_ANIMALS = list(ROW_ANIMALS.items())       # (code in [[hang:…]], name)
# Only the four shapes of the lớp 1 programme (thoi, bầu dục are taught later).
_SHAPES = {"tron": "hình tròn", "vuong": "hình vuông", "tamgiac": "hình tam giác", "chunhat": "hình chữ nhật"}
_COLOURS = ["do", "xanh", "vang", "tim"]
_VARIANTS = {"tron": ["to", "nho", "vua"], "vuong": ["to", "nho", "vua"], "tamgiac": ["deu", "vuong", "bet"],
             "chunhat": ["ngang", "dung", "dai"]}
DS_QUESTION = "Đúng ghi Đ, sai ghi S:"


# --- building blocks -------------------------------------------------------------------------------------------------
def _mcq(question: str, right: str, wrong: Sequence[str], rng: random.Random, explanation: str = "") -> Raw:
    options = [right]
    for w in wrong:
        if w not in options:
            options.append(w)
        if len(options) == 4:
            break
    if len(options) < 2:
        raise ValueError(question)
    rng.shuffle(options)
    return {"question": question, "options": options, "answer": options.index(right), "explanation": explanation}


def _num(question: str, answer: int, explanation: str = "") -> Raw:
    return {"question": question, "answer": answer, "explanation": explanation}


def _multi(question: str, lines: Sequence[str], answers: Sequence[int], explanation: str = "") -> Raw:
    """Several blanks: each "?" of ``lines`` takes the next number of ``answers``."""
    return {"question": question, "statements": list(lines), "answer": list(answers), "explanation": explanation}


def _ds(pool: Sequence[Tuple[str, bool]], k: int, rng: random.Random, question: str = DS_QUESTION,
        explanation: str = "") -> Optional[Raw]:
    """``k`` statements from ``pool`` (text, truth) with both a true and a false one."""
    seen: Dict[str, bool] = {}
    for text, truth in pool:
        seen.setdefault(text, truth)
    true = [t for t, v in seen.items() if v]
    false = [t for t, v in seen.items() if not v]
    if not true or not false or len(seen) < k:
        return None
    picked = [rng.choice(true), rng.choice(false)]
    rest = [t for t in seen if t not in picked]
    rng.shuffle(rest)
    picked += rest[: k - 2]
    rng.shuffle(picked)
    return {"question": question, "statements": picked, "answer": [seen[t] for t in picked],
            "explanation": explanation}


def _near(right: int, low: int, high: int, rng: random.Random, spread: Sequence[int] = (1, -1, 2, -2, 10, -10)) -> List[str]:
    out = []
    for d in spread:
        n = right + d
        if low <= n <= high and n != right and str(n) not in out:
            out.append(str(n))
    rng.shuffle(out)
    return out[:3]


def _sign(a: int, b: int) -> str:
    return ">" if a > b else "<" if a < b else "="


def _picture(n: int, emoji: str) -> str:
    return " ".join(emoji * min(5, n - i) for i in range(0, n, 5))      # in fives, as on the school's ten-frames


def _shape_token(kind: str, rng: random.Random) -> str:
    return f"[[shape:{kind}:{rng.choice(_COLOURS)}:{rng.choice(_VARIANTS[kind])}]]"


# --- Toán: numbers ---------------------------------------------------------------------------------------------------
def _count(level: str, qtype: str, rng: random.Random, k: int, high: int) -> Built:
    """T1.SO.01 / T1.SO.07: đếm, đọc, viết số; chục và đơn vị; số liền trước, liền sau."""
    if qtype == "dien_nhieu":
        return _count_groups(rng, k) if level == "M1" else _sequence(rng, k)
    if high <= 10:
        if level == "M1":
            n = rng.randint(2, 10)
            emoji, name = rng.choice(_THINGS)
            q = f"Có bao nhiêu {name}? {_picture(n, emoji)}"
            why = f"Chạm vào từng hình và đếm: có {n} {name}."
            if qtype == "mcq":
                return f"dem|{n}", _mcq(q, str(n), _near(n, 1, 10, rng, (1, -1, 2)), rng, why)
            if qtype == "dien_so":
                return f"dem|{n}", _num(q, n, why)
            return None
        n = rng.randint(1, 9)
        if qtype in ("mcq", "dien_so"):
            if rng.random() < 0.5:
                q, a, key = f"Số liền sau của {n} là số nào?", n + 1, f"sau|{n}"
            else:
                q, a, key = f"Số nào lớn hơn {n - 1} và bé hơn {n + 1}?", n, f"giua|{n}"
            if qtype == "dien_so":
                return key, _num(q, a, f"Đếm thêm 1 từ {a - 1} được {a}.")
            return key, _mcq(q, str(a), _near(a, 0, 10, rng, (1, -1, 2)), rng, f"Đếm thêm 1 từ {a - 1} được {a}.")
        return None
    # phạm vi 100
    n = rng.randint(11, 99)
    tens, units = divmod(n, 10)
    if qtype == "dung_sai":
        pool = []
        for m in rng.sample(range(11, 100), 6):
            t, u = divmod(m, 10)
            pool.append((f"Số {m} gồm {t} chục và {u} đơn vị.", True))
            if u and u != t:
                pool.append((f"Số {m} gồm {u} chục và {t} đơn vị.", False))
            pool.append((f"Số liền sau của {m} là {m + 1}.", True))
            pool.append((f"Số liền trước của {m} là {m + 1}.", False))
        raw = _ds(pool, k, rng, explanation="Chữ số bên trái chỉ số chục, chữ số bên phải chỉ số đơn vị.")
        return (f"ds_so|{'|'.join(raw['statements'])}", raw) if raw else None
    if level == "M1":
        if qtype == "mcq":
            swapped = units * 10 + tens if units else n + 10
            wrong = [read_number(m) for m in (swapped, n + 10 if n < 90 else n - 10, n + 1) if 0 <= m <= 100 and m != n]
            return f"doc|{n}", _mcq(f"Số {n} đọc là:", read_number(n), wrong, rng,
                                    "Đọc hàng chục trước rồi hàng đơn vị.")
        return f"viet|{n}", _num(f"Số gồm {tens} chục và {units} đơn vị viết là: ?", n,
                                 f"{tens} chục và {units} đơn vị là {n}.")
    # M2
    if qtype == "mcq":
        while not units or units == tens:
            n = rng.randint(11, 99)
            tens, units = divmod(n, 10)
        wrong = [f"{units} chục và {tens} đơn vị", f"{tens + units} chục", f"{tens} chục và {units + 1} đơn vị"]
        return f"gom|{n}", _mcq(f"Số {n} gồm:", f"{tens} chục và {units} đơn vị", wrong, rng,
                                f"Chữ số {tens} ở hàng chục, chữ số {units} ở hàng đơn vị.")
    if rng.random() < 0.5:
        return f"sau|{n}", _num(f"Số liền sau của {n} là: ?", n + 1, f"Thêm 1 vào {n} được {n + 1}.")
    return f"truoc|{n}", _num(f"Số liền trước của {n} là: ?", n - 1, f"Bớt 1 từ {n} được {n - 1}.")


def _count_groups(rng: random.Random, k: int) -> Built:
    """Đếm nhiều nhóm đồ vật: one group per line, all of different sizes."""
    counts = rng.sample(range(2, 11), k)
    things = rng.sample(_THINGS, k)
    return f"dem_nhom|{counts}", _multi(
        "Đếm rồi điền số thích hợp:", [f"{_picture(n, emoji)} Có ? {name}" for n, (emoji, name) in zip(counts, things)],
        counts, "Chạm vào từng hình và đếm: " + ", ".join(f"{n} {name}" for n, (_, name) in zip(counts, things)) + ".")


def _sequence(rng: random.Random, k: int) -> Built:
    """Dãy số liên tiếp trong phạm vi 10, tăng hoặc giảm, có ô khuyết (the first number is always given)."""
    size = k + 4
    start = rng.randint(0, 11 - size)
    run = list(range(start, start + size))
    down = rng.random() < 0.5
    if down:
        run.reverse()
    gaps = set(rng.sample(range(1, size), k))
    line = ", ".join("?" if i in gaps else str(n) for i, n in enumerate(run))
    return f"day|{line}", _multi("Điền số thích hợp vào dãy số:", [line], [run[i] for i in sorted(gaps)],
                                 f"Đếm {'lùi' if down else 'thêm'} 1 mỗi lần: {', '.join(map(str, run))}.")


def _order(level: str, rng: random.Random, k: int) -> Built:
    """Xếp thứ tự k số; at Mức 3 one of them is the result of a sum."""
    if k < 3:
        return None
    nums = rng.sample(range(0, 11), k)
    if nums in (sorted(nums), sorted(nums, reverse=True)):
        return None                                      # already in order
    down = level != "M1" and rng.random() < 0.5
    right = sorted(nums, reverse=down)
    way = "từ lớn đến bé" if down else "từ bé đến lớn"
    row = ", ".join(map(str, right))
    if level == "M3":
        a, b = _no_carry_pair(rng, 10, op := rng.choice("+-"))
        r = a + b if op == "+" else a - b
        if r not in nums:
            return None
        rest = ", ".join(str(n) for n in nums if n != r)
        q = f"Tính {a} {op} {b}, rồi xếp kết quả cùng các số {rest} theo thứ tự {way}:"
        why = f"{a} {op} {b} = {r}. Thứ tự {way}: {row}."
    else:
        q = f"Xếp các số {', '.join(map(str, nums))} theo thứ tự {way}:"
        why = f"Thứ tự {way}: {row}."
    return f"xep_het|{sorted(nums)}", _multi(q, [", ".join("?" * k)], right, why)


def _compare(level: str, qtype: str, rng: random.Random, k: int, high: int) -> Built:
    """T1.SO.02 / T1.SO.08: so sánh, sắp xếp."""
    low = 0 if high <= 10 else 10
    span = (low, high if high <= 10 else 99)
    if qtype == "dien_nhieu":
        return _order(level, rng, k)
    if qtype == "dung_sai":
        pool = []
        for _ in range(6):
            a, b = rng.randint(*span), rng.randint(*span)
            right = _sign(a, b)
            pool.append((f"{a} {right} {b}", True))
            pool.append((f"{a} {'<' if right == '>' else '>'} {b}", False))
        raw = _ds(pool, k, rng, explanation="Số nào đứng sau khi đếm thì lớn hơn."
                  if high <= 10 else "So hàng chục trước, hàng chục bằng nhau mới so hàng đơn vị.")
        return (f"ds_ss|{'|'.join(raw['statements'])}", raw) if raw else None
    if level == "M1":
        a, b = rng.randint(*span), rng.randint(*span)
        if high > 10 and rng.random() < 0.5:          # the usual trap: same digits swapped (45 and 54)
            t, u = divmod(a, 10)
            if u and u != t:
                b = u * 10 + t
        if qtype == "mcq":
            s = _sign(a, b)
            return f"dau|{a}|{b}", _mcq(f"Chọn dấu thích hợp điền vào chỗ chấm: {a} … {b}", s,
                                        [x for x in (">", "<", "=") if x != s], rng,
                                        f"{a} {s} {b}.")
        nums = rng.sample(range(span[0], span[1] + 1), 3)
        big = rng.random() < 0.5
        word, ans = ("lớn nhất", max(nums)) if big else ("bé nhất", min(nums))
        return f"maxmin|{word}|{sorted(nums)}", _num(
            f"Trong các số {', '.join(map(str, nums))}, số {word} là: ?", ans, f"Số {word} là {ans}.")
    if level == "M2":
        nums = rng.sample(range(span[0], span[1] + 1), 4)
        if qtype == "mcq":
            big = rng.random() < 0.5
            word, ans = ("lớn nhất", max(nums)) if big else ("bé nhất", min(nums))
            return f"maxmin|{word}|{sorted(nums)}", _mcq(
                f"Trong các số {', '.join(map(str, nums))}, số {word} là:", str(ans),
                [str(x) for x in nums if x != ans], rng, f"So sánh từng cặp số: số {word} là {ans}.")
        three = sorted(nums[:3])
        shown = nums[:3]
        return f"xep|{three}", _num(
            f"Xếp các số {', '.join(map(str, shown))} theo thứ tự từ bé đến lớn. Số đứng ở giữa là: ?", three[1],
            f"Từ bé đến lớn: {', '.join(map(str, three))}.")
    # M3: compare a sum with a number / the greatest number that fits
    if qtype == "mcq":
        a, b = _no_carry_pair(rng, high, "+")
        total = a + b
        c = max(span[0], min(span[1], total + rng.choice((-1, 0, 1))))
        s = _sign(total, c)
        return f"ssphep|{min(a, b)}|{max(a, b)}|{c}", _mcq(
            f"Chọn dấu thích hợp điền vào chỗ chấm: {a} + {b} … {c}", s, [x for x in (">", "<", "=") if x != s],
            rng, f"Tính trước: {a} + {b} = {total}, rồi so sánh {total} với {c}.")
    c = rng.randint(span[0] + 2, span[1])
    return f"lonnhat|{c}", _num(f"Số lớn nhất có thể điền vào chỗ trống là: ? < {c}", c - 1,
                                f"Các số bé hơn {c} là …, {c - 2}, {c - 1}; số lớn nhất là {c - 1}.")


def _parts(level: str, qtype: str, rng: random.Random, k: int) -> Built:
    """T1.SO.03: tách, gộp số trong phạm vi 10."""
    if qtype == "dien_nhieu":
        return _splits(level, rng, k)
    whole = rng.randint(3, 10)
    part = rng.randint(1, whole - 1)
    rest = whole - part
    key = f"tach|{whole}|{min(part, rest)}"
    if level == "M1":
        q, a, why = f"{whole} gồm {part} và ?", rest, f"{part} và {rest} gộp lại được {whole}."
    else:
        emoji, name = rng.choice(_THINGS)
        q = (f"Có {whole} {name} chia vào hai đĩa. Đĩa thứ nhất có {part} {name}. "
             f"Đĩa thứ hai có mấy {name}?")
        a, why = rest, f"{whole} gồm {part} và {rest}."
        key = f"tach_loi|{whole}|{part}"
    if qtype == "mcq":
        return key, _mcq(q, str(a), _near(a, 0, 10, rng, (1, -1, 2)), rng, why)
    if qtype == "dien_so":
        return key, _num(q, a, why)
    return None


def _splits(level: str, rng: random.Random, k: int) -> Built:
    """Tách một số theo nhiều cách (Mức 1); nhiều số, ô khuyết ở số bị tách hoặc ở một phần (Mức 2)."""
    if level == "M1":
        whole = rng.randint(max(4, k + 1), 10)
        parts = rng.sample(range(1, whole), k)
        return f"tach_nhieu|{whole}", _multi(
            f"Tách số {whole} theo nhiều cách:", [f"{whole} gồm {p} và ?" for p in parts], [whole - p for p in parts],
            "; ".join(f"{p} và {whole - p}" for p in parts) + f" gộp lại đều được {whole}.")
    wholes = rng.sample(range(3, 11), k)
    lines, answers, facts = [], [], []
    for i, whole in enumerate(wholes):
        p = rng.randint(1, whole - 1)
        q = whole - p
        text, a = ((f"? gồm {p} và {q}", whole), (f"{whole} gồm ? và {q}", p))[i % 2]
        lines.append(text)
        answers.append(a)
        facts.append(f"{whole} gồm {p} và {q}")
    return f"tach_gop|{sorted(facts)}", _multi("Điền số thích hợp vào ô trống:", lines, answers, "; ".join(facts) + ".")


def _no_carry_pair(rng: random.Random, high: int, op: str) -> Tuple[int, int]:
    if high <= 10:
        if op == "+":
            a = rng.randint(0, 9)
            return a, rng.randint(1, 10 - a)
        a = rng.randint(2, 10)
        return a, rng.randint(1, a)
    if op == "+":
        a = rng.randint(1, 8) * 10 + rng.randint(0, 8)
        b_t = rng.randint(0, 9 - a // 10)
        b_u = rng.randint(0, 9 - a % 10)
        b = b_t * 10 + b_u
        return a, (b if b else 1 if a % 10 < 9 else 10)
    a = rng.randint(2, 9) * 10 + rng.randint(1, 9)
    b = rng.randint(0, a // 10 - 1) * 10 + rng.randint(0, a % 10)
    return a, (b if b else 1)


def _sums(level: str, qtype: str, rng: random.Random, k: int, high: int) -> Built:
    """T1.SO.04 / T1.SO.09: cộng, trừ (không nhớ)."""
    if qtype == "dien_nhieu":
        return _many_sums(rng, k, high) if level == "M1" else _families(rng, k)
    op = rng.choice("+-")
    a, b = _no_carry_pair(rng, high, op)
    r = a + b if op == "+" else a - b
    key = f"phep|{op}|{min(a, b) if op == '+' else a}|{max(a, b) if op == '+' else b}"
    spread = (1, -1, 2, 10, -10) if high > 10 else (1, -1, 2, -2)
    if qtype == "dung_sai":
        pool = []
        for _ in range(5):
            o = rng.choice("+-")
            x, y = _no_carry_pair(rng, high, o)
            z = x + y if o == "+" else x - y
            pool.append((f"{x} {o} {y} = {z}", True))
            wrong = z + rng.choice([w for w in (1, -1, 10, -10) if 0 <= z + w <= high])
            pool.append((f"{x} {o} {y} = {wrong}", False))
        raw = _ds(pool, k, rng, explanation="Tính lại từng phép tính rồi so với kết quả đã ghi.")
        return (f"ds_phep|{'|'.join(raw['statements'])}", raw) if raw else None
    if level == "M1":
        q = f"{a} {op} {b} = ?"
        why = f"{a} {op} {b} = {r}."
        if qtype == "mcq":
            return key, _mcq(q, str(r), _near(r, 0, high, rng, spread), rng, why)
        return key, _num(q, r, why)
    # M2: the missing number of a sum
    if op == "+":
        q, ans, why = f"Điền số thích hợp: ? + {b} = {r}", a, f"Lấy {r} - {b} = {a}."
    else:
        q, ans, why = f"Điền số thích hợp: {a} - ? = {r}", b, f"Lấy {a} - {r} = {b}."
    key = f"thieu|{key}"
    if qtype == "mcq":
        return key, _mcq(q, str(ans), _near(ans, 0, high, rng, spread), rng, why)
    return key, _num(q, ans, why)


def _many_sums(rng: random.Random, k: int, high: int) -> Built:
    """Tính nhẩm: additions and subtractions in turn, none asked twice on the paper (``asks``)."""
    lines: Dict[str, Tuple[str, int]] = {}
    while len(lines) < k:
        op = "+-"[len(lines) % 2]
        a, b = _no_carry_pair(rng, high, op)
        lines.setdefault(f"phep|{op}|{min(a, b) if op == '+' else a}|{max(a, b) if op == '+' else b}",
                         (f"{a} {op} {b}", a + b if op == "+" else a - b))
    sums = list(lines.values())
    raw = _multi("Tính nhẩm:", [f"{s} = ?" for s, _ in sums], [r for _, r in sums],
                 "; ".join(f"{s} = {r}" for s, r in sums) + ".")
    return f"tinhnham|{sorted(lines)}", {**raw, "asks": list(lines)}


def _families(rng: random.Random, k: int) -> Built:
    """Từ ba số viết phép cộng, phép trừ (2, 7, 9: 2 + 7 = 9, 9 - 7 = 2…): one blank per sum, up to 4 sums a set."""
    triples = [(a, b, a + b) for a in range(1, 5) for b in range(a + 1, 11 - a)]
    sets = rng.sample(triples, 1 if k <= 4 else 2)
    lines, answers, facts = [], [], []
    for i, (a, b, c) in enumerate(sets):
        sums = [(a, "+", b, c), (b, "+", a, c), (c, "-", a, b), (c, "-", b, a)]
        for j, (x, op, y, r) in enumerate(rng.sample(sums, k // len(sets) + (i < k % len(sets)))):
            hole = 1 if j == 0 else rng.randrange(3)      # at least one missing number inside a sum (Mức 2)
            shown = ["?" if n == hole else str(v) for n, v in enumerate((x, y, r))]
            lines.append(f"{shown[0]} {op} {shown[1]} = {shown[2]}")
            answers.append((x, y, r)[hole])
            facts.append(f"{x} {op} {y} = {r}")
    which = " và ".join(f"{a}, {b}, {c}" for a, b, c in sets)
    q = f"Viết phép tính từ {'ba số' if len(sets) == 1 else 'các bộ ba số'} {which}:"
    return f"baso|{sorted(sets)}", _multi(q, lines, answers, "; ".join(facts) + ".")


def _two_ops(level: str, qtype: str, rng: random.Random, k: int) -> Built:
    """T1.SO.05: hai dấu phép tính, từ trái sang phải, trong phạm vi 10."""
    a = rng.randint(1, 8)
    b = rng.randint(1, 10 - a)
    c = rng.randint(1, a + b)
    r = a + b - c
    if level == "M2":
        q, ans = f"{a} + {b} - {c} = ?", r
        why = f"Tính từ trái sang phải: {a} + {b} = {a + b}, {a + b} - {c} = {r}."
        key = f"hai|{a}|{b}|{c}"
    else:
        q, ans = f"Điền số thích hợp: {a} + ? - {c} = {r}", b
        why = f"{r} + {c} = {r + c}, mà {a} + {b} = {r + c} nên số cần điền là {b}."
        key = f"hai_thieu|{a}|{b}|{c}"
    if qtype == "mcq":
        return key, _mcq(q, str(ans), _near(ans, 0, 10, rng, (1, -1, 2, -2)), rng, why)
    if qtype == "dien_so":
        return key, _num(q, ans, why)
    return None


# --- Toán: bài toán có lời văn ------------------------------------------------------------------------------------
_NAMES = ["An", "Bình", "Lan", "Mai", "Minh", "Hoa", "Nam", "Hà", "Tú", "Linh"]
_OBJECTS = ["quả cam", "cái kẹo", "viên bi", "quyển vở", "bông hoa", "cái bút chì", "quả bóng", "cái bánh",
            "con tem", "chiếc lá"]
_PLACES = [("con chim", "đậu trên cành", "bay đi", "trên cành"), ("con vịt", "bơi dưới ao", "lên bờ", "dưới ao"),
           ("bạn", "chơi ở sân", "vào lớp", "ở sân"), ("con gà", "ăn thóc ở sân", "chạy vào chuồng", "ở sân")]


def _pair(rng: random.Random, high: int, op: str) -> Tuple[int, int]:
    """Numbers of a story: both at least 1, and something left after taking away (a > b)."""
    while True:
        a, b = _no_carry_pair(rng, high, op)
        if a >= 1 and b >= 1 and (op == "+" or a > b):
            return a, b


def _story(level: str, rng: random.Random, high: int) -> Tuple[str, str, int, str, int, int, str]:
    """(frame, story, a, op, b, answer, explanation) of a one-step word problem, numbers within ``high``, không nhớ."""
    name, other = rng.sample(_NAMES, 2)
    thing = rng.choice(_OBJECTS)
    if level == "M3":                                  # vận dụng: find what there was at first
        if rng.random() < 0.5:
            a, b = _pair(rng, high, "-")              # had ?, got b more, now a  →  a - b
            story = (f"{name} có một số {thing}. Mẹ cho {name} thêm {b} {thing} thì {name} có tất cả {a} {thing}. "
                     f"Hỏi lúc đầu {name} có bao nhiêu {thing}?")
            return "dau_them", story, a, "-", b, a - b, \
                f"Lấy số {thing} có tất cả trừ đi số được cho thêm: {a} - {b} = {a - b}."
        a, b = _pair(rng, high, "+")                  # had ?, gave b away, a left  →  a + b
        story = (f"{name} cho bạn {b} {thing} thì {name} còn lại {a} {thing}. "
                 f"Hỏi lúc đầu {name} có bao nhiêu {thing}?")
        return "dau_bot", story, a, "+", b, a + b, \
            f"Lúc đầu có số {thing} còn lại và số đã cho bạn: {a} + {b} = {a + b}."
    frame = rng.choice(("gop", "them", "bot", "di"))
    if frame in ("gop", "them"):
        a, b = _pair(rng, high, "+")
        if frame == "gop":
            story = (f"{name} có {a} {thing}, {other} có {b} {thing}. "
                     f"Hỏi cả hai bạn có tất cả bao nhiêu {thing}?")
        else:
            story = f"{name} có {a} {thing}. Mẹ cho {name} thêm {b} {thing}. Hỏi {name} có tất cả bao nhiêu {thing}?"
        return frame, story, a, "+", b, a + b, f"Gộp lại thì làm phép cộng: {a} + {b} = {a + b}."
    a, b = _pair(rng, high, "-")
    if frame == "bot":
        story = f"{name} có {a} {thing}. {name} cho bạn {b} {thing}. Hỏi {name} còn lại bao nhiêu {thing}?"
    else:
        animal, doing, leave, where = rng.choice(_PLACES)
        story = (f"Có {a} {animal} {doing}, sau đó {b} {animal} {leave}. "
                 f"Hỏi {where} còn lại bao nhiêu {animal}?")
    return frame, story, a, "-", b, a - b, f"Bớt đi thì làm phép trừ: {a} - {b} = {a - b}."


def _sum_options(a: int, op: str, b: int, high: int) -> Tuple[str, List[str]]:
    """The right sum of a story and sums a pupil may wrongly pick (other sign, a number changed), within ``high``."""
    right = f"{a} {op} {b}"
    other = "-" if op == "+" else "+"
    wrong = []
    for x, o, y in ((a, other, b), (b, op, a), (a, op, b + 1), (a, op, b - 1), (a + 1, op, b), (a - 1, op, b)):
        value = x + y if o == "+" else x - y
        if 0 <= x <= high and 0 <= y <= high and 0 <= value <= high:
            text = f"{x} {o} {y}"
            if text != right and text not in wrong:
                wrong.append(text)
    return right, wrong[:3]


def _story_problem(level: str, qtype: str, rng: random.Random, k: int, high: int, choose_sum: bool) -> Built:
    """T1.SO.06 (phạm vi 10: chọn / viết phép tính phù hợp) and T1.SO.10 (phạm vi 100: giải bài toán)."""
    frame, story, a, op, b, ans, why = _story(level, rng, high)
    key = f"loivan|{frame}|{a}|{op}|{b}"
    if qtype == "dien_so":
        return key, _num(story, ans, why)
    if qtype != "mcq":
        return None
    if choose_sum:
        right, wrong = _sum_options(a, op, b, high)
        return key, _mcq(f"{story} Chọn phép tính đúng:", right, wrong, rng, why)
    return key, _mcq(story, str(ans), _near(ans, 0, high, rng, (1, -1, 10, -10, 2)), rng, why)


# --- Toán: shapes, positions, clocks, calendar -------------------------------------------------------------------------
def _positions(level: str, qtype: str, rng: random.Random, k: int) -> Built:
    """T1.HH.01: vị trí trái – phải – ở giữa, in a row of animals (seen from the pupil's side)."""
    n = rng.choice((4, 5)) if qtype == "mcq" else rng.choice((3, 4, 5))
    row = rng.sample(_ANIMALS, n)
    # Drawn as one picture on its own line: emoji in the text wrap on a narrow screen ("bò" under "khỉ").
    picture = "[[hang:" + ":".join(code for code, _ in row) + "]]"
    intro = f"Các con vật xếp thành một hàng ngang (nhìn từ trái sang phải): {picture}"
    names = [name for _, name in row]
    if qtype == "mcq":
        i = rng.randrange(n - 1)
        form = rng.choice(("giua", "phai", "trai")) if level == "M1" and n % 2 else rng.choice(("phai", "trai"))
        key = f"vitri|{'|'.join(names)}|{form}|{i}"
        ref = None
        if form == "giua":
            right, q = names[n // 2], f"{intro} Con vật đứng ở giữa hàng là:"
            why = f"Hàng có {n} con, con đứng giữa là {names[n // 2]}."
        elif form == "phai":
            ref, right, q = names[i], names[i + 1], f"{intro} Con vật đứng ngay bên phải {names[i]} là:"
            why = f"Ngay bên phải {names[i]} là {names[i + 1]}."
        else:
            ref, right, q = names[i + 1], names[i], f"{intro} Con vật đứng ngay bên trái {names[i + 1]} là:"
            why = f"Ngay bên trái {names[i + 1]} là {names[i]}."
        return key, _mcq(q, right, [x for x in names if x not in (right, ref)], rng, why)   # not the animal asked about
    pool = []
    for i in range(n - 1):
        pool.append((f"{names[i + 1].capitalize()} đứng ngay bên phải {names[i]}.", True))
        pool.append((f"{names[i].capitalize()} đứng ngay bên phải {names[i + 1]}.", False))
    raw = _ds(pool, k, rng, question=f"{intro} {DS_QUESTION}", explanation="Nhìn hàng từ trái sang phải.")
    return (f"ds_vitri|{'|'.join(names)}", raw) if raw else None


def _shapes(level: str, qtype: str, rng: random.Random, k: int) -> Built:
    """T1.HH.02: hình vuông, tròn, tam giác, chữ nhật."""
    if qtype == "dien_nhieu":
        return _count_shapes(level, rng, k)
    kinds = list(_SHAPES)
    target = rng.choice(kinds)
    if level == "M1" and qtype == "mcq":
        if rng.random() < 0.5:
            confusable = {"vuong": "chunhat", "chunhat": "vuong", "tron": "vuong", "tamgiac": "vuong"}[target]
            others = [confusable] + [x for x in kinds if x not in (target, confusable)]
            right = _shape_token(target, rng)
            return f"chonhinh|{target}", _mcq(f"Hình nào là {_SHAPES[target]}?", right,
                                              [_shape_token(x, rng) for x in others], rng,
                                              _RULES[target])
        token = _shape_token(target, rng)
        return f"tenhinh|{target}", _mcq(f"{token} Đây là hình gì?", _SHAPES[target],
                                         [_SHAPES[x] for x in kinds if x != target], rng, _RULES[target])
    # count shapes in a row
    size = rng.randint(4, 6) if level == "M1" else rng.randint(6, 9)
    seq = [rng.choice(kinds) for _ in range(size)]
    if seq.count(target) == 0:
        seq[rng.randrange(size)] = target
    row = " ".join(_shape_token(x, rng) for x in seq)
    if level == "M3":
        other = rng.choice([x for x in kinds if x != target])
        if seq.count(other) == 0:
            seq[(seq.index(target) + 1) % size] = other
            row = " ".join(_shape_token(x, rng) for x in seq)
        a, b = seq.count(target), seq.count(other)
        if a == b:
            return None
        if a < b:
            target, other, a, b = other, target, b, a
        q = f"Số {_SHAPES[target]} nhiều hơn số {_SHAPES[other]} mấy hình? {row}"
        ans = a - b
        why = f"Có {a} {_SHAPES[target]} và {b} {_SHAPES[other]}; {a} - {b} = {ans}."
        key = f"hondem|{target}|{other}|{a}|{b}"
    else:
        ans = seq.count(target)
        q = f"Có mấy {_SHAPES[target]}? {row}"
        why = f"Đếm từng {_SHAPES[target]}: có {ans} hình."
        key = f"demhinh|{target}|{ans}"
    if qtype == "mcq":
        return key, _mcq(q, str(ans), _near(ans, 0, 10, rng, (1, -1, 2)), rng, why)
    if qtype == "dien_so":
        return key, _num(q, ans, why)
    return None


def _count_shapes(level: str, rng: random.Random, k: int) -> Built:
    """Đếm từng loại hình: in a row (Mức 1), in a train or a house (Mức 2), then compare two counts (Mức 3)."""
    ask = k - 1 if level == "M3" else k
    if not 1 <= ask <= len(_SHAPES):
        return None
    kinds = rng.sample(list(_SHAPES), ask)
    if level == "M1":
        seq = kinds + [rng.choice(kinds) for _ in range(rng.randint(2, 4))]
        rng.shuffle(seq)
        counts = {x: seq.count(x) for x in kinds}
        picture, key = " ".join(_shape_token(x, rng) for x in seq), f"demcac|{sorted(counts.items())}"
    else:
        name = "tau" if level == "M3" else rng.choice(list(SCENES))
        low = 3 if level == "M3" else 0
        args = [rng.randint(max(lo, low), hi) for lo, hi in SCENES[name]]
        picture = key = f"[[{':'.join([name, *map(str, args)])}]]"
        counts = picture_counts(picture)
    lines = [f"{_SHAPES[x].capitalize()}: ?" for x in kinds]
    answers = [counts[x] for x in kinds]
    why = "Đếm lần lượt từng loại hình: " + ", ".join(f"{counts[x]} {_SHAPES[x]}" for x in kinds) + "."
    if level == "M3":
        pairs = [(x, y) for x in counts for y in counts if counts[x] > counts[y]]
        x, y = rng.choice(pairs)
        lines.append(f"Số {_SHAPES[x]} nhiều hơn số {_SHAPES[y]} là: ?")
        answers.append(counts[x] - counts[y])
        why += f" Có {counts[x]} {_SHAPES[x]} và {counts[y]} {_SHAPES[y]}: {counts[x]} - {counts[y]} = {answers[-1]}."
    return key, _multi(f"Hình dưới đây có bao nhiêu hình mỗi loại? {picture}", lines, answers, why)


_RULES = {
    "tron": "Hình tròn tròn đều, không có góc.",
    "vuong": "Hình vuông có 4 cạnh dài bằng nhau.",
    "tamgiac": "Hình tam giác có 3 cạnh.",
    "chunhat": "Hình chữ nhật có 4 cạnh, 2 cạnh dài và 2 cạnh ngắn.",
}


def _clocks(level: str, qtype: str, rng: random.Random, k: int) -> Built:
    """T1.HH.05: giờ đúng."""
    h = rng.randint(1, 12)
    if level == "M1":
        q = f"[[clock:{h}]] Đồng hồ chỉ mấy giờ?"
        why = f"Kim dài chỉ số 12, kim ngắn chỉ số {h}: {h} giờ."
        if qtype == "mcq":
            wrong = [f"{x} giờ" for x in (12 if h != 12 else 6, h % 12 + 1, (h - 2) % 12 + 1) if x != h]
            return f"gio|{h}", _mcq(q, f"{h} giờ", wrong, rng, why)
        return f"gio|{h}", _num(f"[[clock:{h}]] Đồng hồ chỉ ? giờ.", h, why)
    if qtype == "mcq":
        others = [x for x in (12 if h != 12 else 6, h % 12 + 1, (h + 5) % 12 + 1) if x != h]
        return f"chongio|{h}", _mcq(f"Đồng hồ nào chỉ {h} giờ?", f"[[clock:{h}]]",
                                    [f"[[clock:{x}]]" for x in others], rng,
                                    f"Kim ngắn chỉ số {h}, kim dài chỉ số 12.")
    h = rng.randint(1, 10)
    d = rng.randint(1, 12 - h)
    return f"saugio|{h}|{d}", _num(f"[[clock:{h}]] Đồng hồ đang chỉ {h} giờ. Sau {d} giờ nữa là mấy giờ? Trả lời: ? giờ.",
                                   h + d, f"{h} + {d} = {h + d}: sau {d} giờ nữa là {h + d} giờ.")


def _calendar(level: str, qtype: str, rng: random.Random, k: int) -> Built:
    """T1.HH.06: các ngày trong tuần, lịch tờ."""
    i = rng.randrange(7)
    today = DAYS[i]
    if qtype == "dung_sai":
        pool = []
        for j in rng.sample(range(7), 4):
            pool.append((f"Sau {DAYS[j]} là {DAYS[(j + 1) % 7]}.", True))
            pool.append((f"Sau {DAYS[j]} là {DAYS[(j + 2) % 7]}.", False))
        pool.append(("Một tuần lễ có 7 ngày.", True))
        raw = _ds(pool, k, rng, explanation="Thứ tự các ngày: " + ", ".join(DAYS) + ".")
        return (f"ds_lich|{'|'.join(raw['statements'])}", raw) if raw else None
    if qtype != "mcq":
        return None
    if level == "M1":
        tomorrow = rng.random() < 0.5
        right = DAYS[(i + 1) % 7] if tomorrow else DAYS[(i - 1) % 7]
        word = "Ngày mai" if tomorrow else "Hôm qua"
        return f"lich|{word}|{i}", _mcq(f"Hôm nay là {today}. {word} là:", right,
                                        [DAYS[(i + d) % 7] for d in (2, -2, 1, -1) if DAYS[(i + d) % 7] != right],
                                        rng, "Thứ tự các ngày: " + ", ".join(DAYS) + ".")
    if level == "M2":
        date = rng.randint(1, 30)
        right = f"{DAYS[(i + 1) % 7]}, ngày {date + 1}"
        wrong = [f"{DAYS[(i + 1) % 7]}, ngày {date}", f"{DAYS[(i - 1) % 7]}, ngày {date + 1}",
                 f"{DAYS[(i + 2) % 7]}, ngày {date + 1}"]
        return f"lichngay|{i}|{date}", _mcq(f"Tờ lịch hôm nay ghi: {today}, ngày {date}. Ngày mai là:", right, wrong,
                                            rng, "Ngày mai là thứ liền sau và ngày liền sau.")
    d = rng.randint(2, 3)
    right = DAYS[(i + d) % 7]
    return f"lichsau|{i}|{d}", _mcq(f"Hôm nay là {today}. Còn {d} ngày nữa là:", right,
                                    [DAYS[(i + x) % 7] for x in (d - 1, d + 1, 1) if DAYS[(i + x) % 7] != right],
                                    rng, f"Đếm tiếp {d} ngày từ {today}: " + ", ".join(
                                        DAYS[(i + x) % 7] for x in range(1, d + 1)) + ".")


# --- Toán: khối hình, độ dài ---------------------------------------------------------------------------------------
_BLOCKS = {"lapphuong": "khối lập phương", "hop": "khối hộp chữ nhật"}
_BLOCK_VARIANTS = {"lapphuong": ["to", "nho"], "hop": ["ngang", "dung"]}
_BLOCK_THINGS = [("con xúc xắc", "lapphuong"), ("khối ru-bích", "lapphuong"), ("hộp sữa", "hop"),
                 ("viên gạch", "hop"), ("bao diêm", "hop"), ("tủ lạnh", "hop"), ("hộp bút", "hop")]


def _block_token(kind: str, rng: random.Random) -> str:
    return f"[[khoi:{kind}:{rng.choice(_COLOURS)}:{rng.choice(_BLOCK_VARIANTS[kind])}]]"


def _blocks(level: str, qtype: str, rng: random.Random, k: int) -> Built:
    """T1.HH.03: khối lập phương, khối hộp chữ nhật."""
    target = rng.choice(list(_BLOCKS))
    other = "hop" if target == "lapphuong" else "lapphuong"
    rule = "Khối lập phương có các mặt đều là hình vuông; khối hộp chữ nhật có mặt là hình chữ nhật."
    if qtype == "mcq" and level == "M1":
        if rng.random() < 0.5:
            token = _block_token(target, rng)
            return f"tenkhoi|{target}", _mcq(f"{token} Đây là khối gì?", _BLOCKS[target],
                                             [_BLOCKS[other], "hình vuông" if target == "lapphuong" else
                                              "hình chữ nhật"], rng, rule)
        return f"chonkhoi|{target}", _mcq(f"Khối nào là {_BLOCKS[target]}?", _block_token(target, rng),
                                          [_block_token(other, rng),
                                           _shape_token("vuong" if target == "lapphuong" else "chunhat", rng)],
                                          rng, rule)
    if qtype == "mcq" and rng.random() < 0.6:            # M2: things around us
        thing, kind = rng.choice(_BLOCK_THINGS)
        if rng.random() < 0.5:
            return f"dovat|{thing}", _mcq(f"{thing.capitalize()} có dạng khối gì?", _BLOCKS[kind],
                                          [_BLOCKS[x] for x in _BLOCKS if x != kind] + ["hình tròn"], rng,
                                          f"{thing.capitalize()} có dạng {_BLOCKS[kind]}. {rule}")
        right = thing
        wrong = [t for t, x in _BLOCK_THINGS if x != kind]
        return f"tim_dovat|{kind}|{thing}", _mcq(f"Đồ vật nào có dạng {_BLOCKS[kind]}?", right,
                                                 rng.sample(wrong, min(2, len(wrong))), rng,
                                                 f"{thing.capitalize()} có dạng {_BLOCKS[kind]}.")
    size = rng.randint(3, 5) if level == "M1" else rng.randint(5, 7)
    seq = [rng.choice(list(_BLOCKS)) for _ in range(size)]
    if target not in seq or other not in seq:           # both kinds in the row, so the pupil has to tell them apart
        i, j = rng.sample(range(size), 2)
        seq[i], seq[j] = target, other
    row = " ".join(_block_token(x, rng) for x in seq)
    ans = seq.count(target)
    q = f"Có mấy {_BLOCKS[target]}? {row}"
    why = f"Đếm từng {_BLOCKS[target]}: có {ans} khối. {rule}"
    key = f"demkhoi|{target}|{'|'.join(seq)}"
    if qtype == "mcq":
        return key, _mcq(q, str(ans), _near(ans, 0, 10, rng, (1, -1, 2)), rng, why)
    return key, _num(q, ans, why)


_LONG = ["bút chì", "thước kẻ", "sợi dây", "băng giấy", "cái kéo", "cái bút mực", "chiếc lược", "cành cây"]
_TALL = ["chậu cây", "lọ hoa", "cái cốc", "con gấu bông", "chồng sách", "cái hộp"]
_WORDS = {"dai": ("dài", "dài hơn", "ngắn hơn", "dài nhất", "ngắn nhất"),
          "cao": ("cao", "cao hơn", "thấp hơn", "cao nhất", "thấp nhất")}


def _things(rng: random.Random, n: int) -> Tuple[str, List[str]]:
    dim = rng.choice(("dai", "cao"))
    return dim, rng.sample(_LONG if dim == "dai" else _TALL, n)


def _lengths(rng: random.Random, n: int, low: int = 3, high: int = 40) -> List[int]:
    return rng.sample(range(low, high + 1), n)


def _cm_pair(rng: random.Random, op: str) -> Tuple[int, int]:
    """Two lengths in cm for a sum without carrying (a > b when taking away)."""
    while True:
        a, b = rng.randint(5, 60), rng.randint(2, 30)
        if op == "+" and a % 10 + b % 10 < 10 and a + b <= 99:
            return a, b
        if op == "-" and a > b and a % 10 >= b % 10:
            return a, b


def _lengths_q(level: str, qtype: str, rng: random.Random, k: int) -> Built:
    """T1.HH.04: dài hơn, ngắn hơn, cao hơn, thấp hơn; đo và tính với đơn vị xăng-ti-mét."""
    if qtype == "dung_sai":
        dim, names = _things(rng, 3)
        word, more, less = _WORDS[dim][:3]
        cms = _lengths(rng, 3)
        facts = ", ".join(f"{n} {word} {c} cm" for n, c in zip(names, cms))
        pool = []
        for i in range(3):
            for j in range(3):
                if i != j:
                    pool.append((f"{names[i].capitalize()} {more} {names[j]}.", cms[i] > cms[j]))
                    pool.append((f"{names[i].capitalize()} {less} {names[j]}.", cms[i] < cms[j]))
                    if level == "M3" and cms[i] > cms[j]:
                        d = cms[i] - cms[j]
                        pool.append((f"{names[i].capitalize()} {more} {names[j]} {d} cm.", True))
                        pool.append((f"{names[i].capitalize()} {more} {names[j]} {d + 1} cm.", False))
        raw = _ds(pool, k, rng, question=f"{facts[0].upper()}{facts[1:]}. {DS_QUESTION}",
                  explanation="So sánh các số đo: số đo lớn hơn thì vật dài hơn (cao hơn).")
        return (f"ds_dodai|{'|'.join(raw['statements'])}", raw) if raw else None
    if level == "M1":
        if rng.random() < 0.5:                               # đo: a bar on a ruler
            n = rng.randint(2, 13)
            colour = rng.choice(_COLOURS)
            q = f"[[thuoc:{n}:{colour}]] Băng giấy dài mấy xăng-ti-mét?"
            why = f"Đầu băng giấy đặt ở vạch 0, cuối băng giấy ở vạch {n}: dài {n} cm."
            if qtype == "mcq":
                return f"do|{n}", _mcq(q, f"{n} cm", [f"{x} cm" for x in (n + 1, n - 1, n + 2) if x > 0], rng, why)
            return f"do|{n}", _num(f"{q} Trả lời: ? cm.", n, why)
        dim, names = _things(rng, 2)
        word, more, less = _WORDS[dim][:3]
        a, b = _lengths(rng, 2)
        ask_more = rng.random() < 0.5
        right = names[0] if (a > b) == ask_more else names[1]
        q = (f"{names[0].capitalize()} {word} {a} cm, {names[1]} {word} {b} cm. "
             f"Vật nào {more if ask_more else less}?")
        why = f"{max(a, b)} cm > {min(a, b)} cm."
        if qtype == "mcq":
            return f"ss|{dim}|{a}|{b}|{ask_more}", _mcq(q, right, [x for x in names if x != right], rng, why)
        return None
    if level == "M2":
        if qtype == "mcq":
            dim, names = _things(rng, 3)
            word, _, _, most, least = _WORDS[dim]
            cms = _lengths(rng, 3)
            ask_most = rng.random() < 0.5
            pick = cms.index(max(cms) if ask_most else min(cms))
            facts = ", ".join(f"{n} {word} {c} cm" for n, c in zip(names, cms))
            return f"nhat|{dim}|{'|'.join(map(str, cms))}|{ask_most}", _mcq(
                f"{facts[0].upper()}{facts[1:]}. Vật nào {most if ask_most else least}?", names[pick],
                [n for n in names if n != names[pick]], rng, "So sánh các số đo xăng-ti-mét.")
        op = rng.choice("+-")
        a, b = _cm_pair(rng, op)
        r = a + b if op == "+" else a - b
        return f"tinhcm|{op}|{a}|{b}", _num(f"Tính: {a} cm {op} {b} cm = ? cm", r,
                                            f"Tính như với số rồi viết thêm cm: {a} {op} {b} = {r}.")
    # M3: thực tế
    frame = rng.choice(("cat", "noi", "hon"))
    if frame == "cat":
        a, b = _cm_pair(rng, "-")
        q = f"Một sợi dây dài {a} cm. Bạn cắt đi {b} cm. Hỏi sợi dây còn lại dài bao nhiêu xăng-ti-mét?"
        ans, why = a - b, f"Cắt đi thì làm phép trừ: {a} - {b} = {a - b} (cm)."
    elif frame == "noi":
        a, b = _cm_pair(rng, "+")
        q = (f"Băng giấy xanh dài {a} cm, băng giấy đỏ dài {b} cm. Nối hai băng giấy thành một băng dài "
             f"(không chồng lên nhau). Hỏi băng giấy mới dài bao nhiêu xăng-ti-mét?")
        ans, why = a + b, f"Nối lại thì làm phép cộng: {a} + {b} = {a + b} (cm)."
    else:
        dim, names = _things(rng, 2)
        word, more = _WORDS[dim][:2]
        a, b = _cm_pair(rng, "-")
        q = (f"{names[0].capitalize()} {word} {a} cm, {names[1]} {word} {b} cm. "
             f"Hỏi {names[0]} {more} {names[1]} bao nhiêu xăng-ti-mét?")
        ans, why = a - b, f"Lấy số đo lớn trừ số đo bé: {a} - {b} = {a - b} (cm)."
    key = f"cm3|{frame}|{a}|{b}"
    if qtype == "mcq":
        return key, _mcq(q, f"{ans} cm", [f"{x} cm" for x in (ans + 1, ans - 1, ans + 10, a + b if frame != "noi"
                                                               else a - b) if 0 < x <= 100 and x != ans],
                         rng, why)
    return key, _num(q, ans, why)


# --- Tiếng Việt: âm, vần, dấu thanh, chính tả (from the Học vần and Chính tả banks) ---------------------------------
def _bank(bank, topic: str):
    return list(bank.TOPICS[topic].items)


def _word(it) -> str:
    return marked_word(it.text) or plain(it.text)


def _phrase(it) -> str:
    return plain(it.text)


# Letters that write one sound (c/k/q, g/gh, ng/ngh): never offered against each other as "another sound".
_SAME_SOUND = [{"c", "k", "q"}, {"g", "gh"}, {"ng", "ngh"}]


def _same_sound(a: str, b: str) -> bool:
    return a == b or any(a in g and b in g for g in _SAME_SOUND)


def _has(word: str, topic: str, value: str) -> str:
    """“Tiếng “cá” có âm đầu c.” / “… có vần eo.” / “… có dấu sắc.” / “… không có dấu thanh.”"""
    if topic == "tv_dau_thanh":
        return f"Tiếng “{word}” không có dấu thanh." if value == "không dấu" else f"Tiếng “{word}” có {value}."
    return f"Tiếng “{word}” có {'âm đầu' if topic == 'tv_am_dau' else 'vần'} {value}."


def _sound(level: str, qtype: str, rng: random.Random, k: int, topic: str) -> Built:
    """V1.AV.01 (âm đầu) / V1.AV.03 (vần) / V1.AV.02 (dấu thanh)."""
    what = {"tv_am_dau": "âm đầu", "tv_van": "vần", "tv_dau_thanh": "dấu thanh"}[topic]
    items = _bank(phonics, topic)
    it = rng.choice(items)
    w, ans = _word(it), it.answer
    if qtype == "dung_sai":
        pool = []
        for x in rng.sample(items, 5):
            pool.append((_has(_word(x), topic, x.answer), True))
            wrong = next((o for o in x.options if not _same_sound(o, x.answer)), None)
            if wrong:
                pool.append((_has(_word(x), topic, wrong), False))
        raw = _ds(pool, k, rng, explanation=f"Đọc to từng tiếng và tìm {what}.")
        return (f"ds_{topic}|{'|'.join(raw['statements'])}", raw) if raw else None
    if qtype != "mcq":
        return None
    if level == "M1":
        return f"{topic}|{w}", _mcq(f"{_phrase(it)}: tiếng “{w}” có {what} gì?", ans,
                                    [o for o in it.options if not _same_sound(o, ans)], rng, _has(w, topic, ans))
    # M2 / M3: find the word that has the sound
    others = [x for x in items if not _same_sound(x.answer, ans) and _word(x) != w]
    wrong = [_word(x) for x in rng.sample(others, min(3, len(others)))]
    if topic == "tv_dau_thanh":
        q = "Tiếng nào không có dấu thanh?" if ans == "không dấu" else f"Tiếng nào có {ans}?"
    else:
        q = f"Tiếng nào có {what} {ans}?"
    return f"{topic}_tim|{ans}", _mcq(q, w, wrong, rng, _has(w, topic, ans))


def _join(level: str, qtype: str, rng: random.Random, k: int) -> Built:
    """V1.AV.02: dấu thanh (M1, M3, Đ/S); ghép âm, vần thành tiếng (M2)."""
    if qtype == "dung_sai" or level != "M2":
        return _sound(level, qtype, rng, k, "tv_dau_thanh")
    it = rng.choice(_bank(phonics, "tv_ghep_tieng"))
    return f"ghep|{it.text}", _mcq(f"Ghép {it.text} được tiếng nào?", it.answer,
                                   [o for o in it.options if o != it.answer], rng,
                                   f"{it.text} → {it.answer}.")


_SPELL_TOPICS = ("tv_c_k", "tv_g_gh", "tv_ng_ngh")
_SPELL_RULE = "Viết k, gh, ngh trước e, ê, i; viết c, g, ng trước các chữ còn lại."


def _spell(level: str, qtype: str, rng: random.Random, k: int) -> Built:
    """V1.AV.04: c/k, g/gh, ng/ngh."""
    items = [it for t in _SPELL_TOPICS for it in _bank(spelling, t)]
    it = rng.choice(items)
    right = it.text.replace(GAP, it.answer)
    wrongs = [it.text.replace(GAP, o) for o in it.options if o != it.answer]
    if qtype == "dung_sai":
        pool = []
        for x in rng.sample(items, 5):
            pool.append((f"“{x.text.replace(GAP, x.answer)}” viết đúng chính tả.", True))
            bad = next(o for o in x.options if o != x.answer)
            pool.append((f"“{x.text.replace(GAP, bad)}” viết đúng chính tả.", False))
        raw = _ds(pool, k, rng, explanation=_SPELL_RULE)
        return (f"ds_ct|{'|'.join(raw['statements'])}", raw) if raw else None
    if qtype != "mcq":
        return None
    if level == "M1":
        return f"ct|{it.text}", _mcq(f"Chọn chữ đúng điền vào chỗ chấm: {it.text.replace(GAP, '…')}", it.answer,
                                     [o for o in it.options if o != it.answer], rng, _SPELL_RULE)
    return f"ct_tu|{it.text}", _mcq("Từ nào viết đúng chính tả?", right, wrongs, rng, _SPELL_RULE)


# --- dispatch --------------------------------------------------------------------------------------------------------
_GENERATORS: Dict[str, Callable[[str, str, random.Random, int], Built]] = {
    "T1.SO.01": lambda lv, t, r, k: _count(lv, t, r, k, 10),
    "T1.SO.02": lambda lv, t, r, k: _compare(lv, t, r, k, 10),
    "T1.SO.03": _parts,
    "T1.SO.04": lambda lv, t, r, k: _sums(lv, t, r, k, 10),
    "T1.SO.05": _two_ops,
    "T1.SO.06": lambda lv, t, r, k: _story_problem(lv, t, r, k, 10, choose_sum=True),
    "T1.SO.10": lambda lv, t, r, k: _story_problem(lv, t, r, k, 100, choose_sum=False),
    "T1.SO.07": lambda lv, t, r, k: _count(lv, t, r, k, 100),
    "T1.SO.08": lambda lv, t, r, k: _compare(lv, t, r, k, 100),
    "T1.SO.09": lambda lv, t, r, k: _sums(lv, t, r, k, 100),
    "T1.HH.01": _positions,
    "T1.HH.02": _shapes,
    "T1.HH.03": _blocks,
    "T1.HH.04": _lengths_q,
    "T1.HH.05": _clocks,
    "T1.HH.06": _calendar,
    "V1.AV.01": lambda lv, t, r, k: _sound(lv, t, r, k, "tv_am_dau"),
    "V1.AV.02": _join,
    "V1.AV.03": lambda lv, t, r, k: _sound(lv, t, r, k, "tv_van"),
    "V1.AV.04": _spell,
}


def _story_used(key: str, used: Set[str]) -> bool:
    """A word problem told with a story (gộp, thêm, bớt…) the paper already tells."""
    if not key.startswith("loivan|"):
        return False
    frame = key.split("|")[1]
    return any(k.startswith(f"loivan|{frame}|") for k in used)


def covers(outcome: str) -> bool:
    return outcome in _GENERATORS


def make(outcome: str, level: str, qtype: str, rng: random.Random, used: Set[str],
         statements: Optional[int] = None) -> Optional[Raw]:
    """One question for a blueprint cell, not asking what ``used`` already asks; None if no frame fits."""
    gen = _GENERATORS.get(outcome)
    if gen is None:
        return None
    for attempt in range(TRIES):
        try:
            built = gen(level, qtype, rng, statements or 2)
        except (ValueError, IndexError):
            continue
        if built is None:          # no frame for this cell, or this draw did not fit: draw again
            continue
        key, raw = built
        asks = raw.pop("asks", [])          # what the parts of a question ask, not to be asked again either
        if key in used or used.intersection(asks):
            continue
        if _story_used(key, used) and attempt < TRIES // 2:     # word problems: vary the story first
            continue
        used.update([key, *asks])
        return {**raw, "key": key}
    return None


__all__ = ["covers", "make"]
