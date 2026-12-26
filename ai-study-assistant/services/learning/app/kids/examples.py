"""Worked examples: a similar sum solved step by step, column by column, the way it is taught in class.

Used after the learner misses the same skill twice in a row (app/api/endpoints/kids_practice.py). The first miss gets
a short hint (app/kids/mistakes.py); a second miss means the hint was not enough, so the learner sees *how* the
method goes on another sum of the same kind — never on their own sum, so the answer is not given away.

Covered: column addition / subtraction, multiplication and division tables (as repeated addition / "multiply
back"), multiplication of a number by one digit, long division by one digit. Sums with a two-digit factor or divisor
and very long numbers return None (the hint alone is shown).
"""
from __future__ import annotations

from typing import List, Optional

from app.kids.mistakes import _col, _digits, _pad

MAX_COLUMNS = 5


def _add(a: int, b: int) -> List[str]:
    da, db = _pad(a, b)
    short = min(len(_digits(a)), len(_digits(b)))
    steps, carry = [], 0
    for i, (x, y) in enumerate(zip(da, db)):
        s = x + y + carry
        if i >= short:                              # only one number has a digit here
            if not carry:
                steps.append(f"Hàng {_col(i)}: hạ {s} xuống.")
                continue
            sum_text = f"{x + y} + 1 (nhớ)"
        else:
            sum_text = f"{x} + {y}" + (" + 1 (nhớ)" if carry else "")
        if s >= 10:
            steps.append(f"Hàng {_col(i)}: {sum_text} = {s}, viết {s % 10} nhớ 1.")
        else:
            steps.append(f"Hàng {_col(i)}: {sum_text} = {s}, viết {s}.")
        carry = s // 10
    if carry:
        steps.append(f"Còn nhớ 1: viết 1 ở hàng {_col(len(da))}.")
    return steps


def _sub(a: int, b: int) -> List[str]:
    da, db = _pad(a, b)
    nb = len(_digits(b))
    steps, borrow = [], 0
    for i, (x, y) in enumerate(zip(da, db)):
        if i >= nb and borrow == 0:
            steps.append(f"Hàng {_col(i)}: hạ {x} xuống.")
            continue
        take = y + borrow
        lead = f"{y} thêm 1 (nhớ) là {take}; " if borrow else ""
        if x < take:
            steps.append(f"Hàng {_col(i)}: {lead}{x} không trừ được {take}, lấy {10 + x} − {take} = "
                         f"{10 + x - take}, viết {10 + x - take} nhớ 1.")
            borrow = 1
        else:
            steps.append(f"Hàng {_col(i)}: {lead}{x} − {take} = {x - take}, viết {x - take}.")
            borrow = 0
    return steps


def _mul_table(a: int, b: int) -> List[str]:
    if b <= 5:
        return [f"{a} × {b} nghĩa là {b} lần {a}: " + " + ".join([str(a)] * b) + f" = {a * b}."]
    return [f"Em đã biết {a} × {b - 1} = {a * (b - 1)}.",
            f"{a} × {b} là thêm một lần {a} nữa: {a * (b - 1)} + {a} = {a * b}."]


def _div_table(a: int, b: int) -> List[str]:
    q = a // b
    return [f"Em nghĩ: {b} nhân mấy thì bằng {a}?",
            f"Đọc bảng nhân {b}: {b} × {q} = {a}.",
            f"Vậy {a} : {b} = {q}."]


def _mul_1digit(a: int, b: int) -> List[str]:
    digits = _digits(a)
    steps, carry = [], 0
    for i, d in enumerate(digits):
        p = d * b + carry
        text = f"{d} × {b} = {d * b}" + (f", thêm {carry} (nhớ) là {p}" if carry else "")
        last = i == len(digits) - 1
        if last or p < 10:
            steps.append(f"Hàng {_col(i)}: {text}, viết {p}.")
        else:
            steps.append(f"Hàng {_col(i)}: {text}, viết {p % 10} nhớ {p // 10}.")
        carry = 0 if last else p // 10
    return steps


def _div_1digit(a: int, b: int) -> List[str]:
    s = str(a)
    i, cur = 1, int(s[0])
    while cur < b and i < len(s):
        cur, i = cur * 10 + int(s[i]), i + 1
    q = cur // b
    r = cur - q * b
    steps = [f"Lấy {cur} chia {b} được {q}, viết {q}; {q} nhân {b} bằng {q * b}; {cur} trừ {q * b} bằng {r}."]
    while i < len(s):
        d = int(s[i])
        cur, i = r * 10 + d, i + 1
        q = cur // b
        r = cur - q * b
        if q == 0:
            steps.append(f"Hạ {d}, được {cur}; {cur} không chia được cho {b}, viết 0 vào thương.")
        else:
            steps.append(f"Hạ {d}, được {cur}; {cur} chia {b} được {q}, viết {q}; {q} nhân {b} bằng {q * b}; "
                         f"{cur} trừ {q * b} bằng {r}.")
    return steps


_SYMBOL = {"add": "+", "sub": "−", "mul": "×", "div": ":"}


def worked_example(op: str, a: int, b: int) -> Optional[List[str]]:
    """Steps solving ``a op b`` (the last one states the result), or None when the sum is not covered."""
    if max(len(str(a)), len(str(b))) > MAX_COLUMNS:
        return None
    if op == "mul" and a <= 10 and b <= 10:
        return _mul_table(a, b)
    if op == "div" and b and b <= 10 and a // b <= 10:
        return _div_table(a, b)
    if op == "add":
        steps = _add(a, b)
    elif op == "sub":
        steps = _sub(a, b)
    elif op == "mul" and b <= 9:
        steps = _mul_1digit(a, b)
    elif op == "div" and 2 <= b <= 9:
        steps = _div_1digit(a, b)
    else:
        return None
    result = {"add": a + b, "sub": a - b, "mul": a * b, "div": a // b}[op]
    return steps + [f"Vậy {a} {_SYMBOL[op]} {b} = {result}."]
