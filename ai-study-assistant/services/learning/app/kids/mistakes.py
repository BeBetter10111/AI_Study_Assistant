"""Why did the learner get this sum wrong? Deterministic diagnosis of common primary-school arithmetic mistakes.

Most wrong answers in cấp 1 arithmetic follow a handful of known patterns. Each one is recognised by recomputing the
sum the *wrong* way and comparing with what the learner typed — never by an LLM, so the diagnosis is instant and
always the same:

    add   forgot_carry        27 + 15 = 32    (7 + 5 = 12: wrote 2, dropped the 1)
          column_concat       27 + 15 = 312   (wrote the whole 12 in the units column)
    sub   smaller_from_larger 42 − 17 = 35    (did 7 − 2 instead of borrowing)
          forgot_borrow       41 − 17 = 34    (11 − 7 right, but did not carry the 1 to the tens)
    mul   forgot_carry        23 × 4  = 82    (3 × 4 = 12: wrote 2, dropped the 1)
          table_neighbour     7 × 8   = 48    (read the next row of the times table)
    div   missing_zero        618 : 6 = 13    (no 0 in the quotient when a digit cannot be divided)
          div_check           56 : 7  = 9     (off by one row: multiply back to check)
    any   misaligned          23 + 5  = 73    (the 5 was put under the tens)
          wrong_operation     12 + 5  = 7     (did − instead of +)
          transposed_digits   = 41 instead of 14
          off_by_one          8 + 5   = 12    (counting slip; add / sub only)

The hint names the column and the step to fix, without giving the final answer away. ``unknown`` falls back to a
generic hint for the operation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

_COLUMNS = ("đơn vị", "chục", "trăm", "nghìn", "chục nghìn", "trăm nghìn", "triệu")


@dataclass(frozen=True)
class Diagnosis:
    code: str
    hint: str


def _digits(n: int) -> List[int]:
    """Least significant digit first."""
    out = [int(c) for c in reversed(str(n))]
    return out or [0]


def _from_digits(digits: List[int]) -> int:
    return int("".join(str(d) for d in reversed(digits)) or "0")


def _col(i: int) -> str:
    return _COLUMNS[min(i, len(_COLUMNS) - 1)]


def _pad(a: int, b: int):
    da, db = _digits(a), _digits(b)
    width = max(len(da), len(db))
    return da + [0] * (width - len(da)), db + [0] * (width - len(db))


# --- the wrong ways to compute -----------------------------------------------------------------------------------
def add_without_carry(a: int, b: int) -> int:
    da, db = _pad(a, b)
    return _from_digits([(x + y) % 10 for x, y in zip(da, db)])


def add_concat_columns(a: int, b: int) -> int:
    da, db = _pad(a, b)
    return int("".join(str(x + y) for x, y in reversed(list(zip(da, db)))))


def sub_smaller_from_larger(a: int, b: int) -> int:
    da, db = _pad(a, b)
    return _from_digits([abs(x - y) for x, y in zip(da, db)])


def sub_borrow_not_returned(a: int, b: int) -> int:
    da, db = _pad(a, b)
    return _from_digits([(10 + x - y) if x < y else (x - y) for x, y in zip(da, db)])


def mul_without_carry(a: int, b: int) -> int:
    """Multi-digit × one digit, each column product reduced to its last digit."""
    return _from_digits([(d * b) % 10 for d in _digits(a)])


def _first_carry_column(a: int, b: int) -> Optional[int]:
    da, db = _pad(a, b)
    for i, (x, y) in enumerate(zip(da, db)):
        if x + y >= 10:
            return i
    return None


def _first_borrow_column(a: int, b: int) -> Optional[int]:
    da, db = _pad(a, b)
    for i, (x, y) in enumerate(zip(da, db)):
        if x < y:
            return i
    return None


def _first_mul_carry_column(a: int, b: int) -> Optional[int]:
    for i, d in enumerate(_digits(a)):
        if d * b >= 10:
            return i
    return None


# --- diagnosis -------------------------------------------------------------------------------------------------------
def _generic(op: str, a: int, b: int) -> Diagnosis:
    hints = {
        "add": "Em đặt tính thẳng cột rồi cộng từ hàng đơn vị nhé.",
        "sub": "Em đặt tính thẳng cột rồi trừ từ hàng đơn vị, chỗ nào không trừ được thì mượn 1 chục nhé.",
        "mul": "Em đọc lại bảng nhân rồi làm lại thật chậm nhé.",
        "div": f"Em thử nhân ngược lại nhé: kết quả × {b} phải bằng {a}.",
    }
    return Diagnosis("unknown", hints[op])


def diagnose(op: str, a: int, b: int, given: Optional[int]) -> Optional[Diagnosis]:
    """None when ``given`` is right; otherwise the most likely mistake and a hint that does not reveal the answer."""
    if given is None:
        return Diagnosis("not_a_number", "Em chỉ cần viết một số vào ô thôi nhé.")
    correct = {"add": a + b, "sub": a - b, "mul": a * b, "div": a // b if b else 0}[op]
    if given == correct:
        return None

    if op == "add":
        col = _first_carry_column(a, b)
        if col is not None:
            da, db = _pad(a, b)
            s = da[col] + db[col]
            if given == add_without_carry(a, b):
                return Diagnosis("forgot_carry", f"Ở hàng {_col(col)}: {da[col]} + {db[col]} = {s}. "
                                                 f"Em viết {s % 10} và nhớ 1 sang hàng {_col(col + 1)} nhé.")
            if given == add_concat_columns(a, b):
                return Diagnosis("column_concat", f"Ở hàng {_col(col)}: {da[col]} + {db[col]} = {s}, em chỉ viết "
                                                  f"{s % 10} thôi, còn 1 thì nhớ sang hàng {_col(col + 1)}.")
        if b < 10 <= a and given == a + b * 10:
            return Diagnosis("misaligned", f"Em đặt tính thẳng cột nhé: {b} phải thẳng hàng đơn vị với {a % 10}.")
        if a < 10 <= b and given == b + a * 10:
            return Diagnosis("misaligned", f"Em đặt tính thẳng cột nhé: {a} phải thẳng hàng đơn vị với {b % 10}.")
        if given == abs(a - b):
            return Diagnosis("wrong_operation", "Em xem lại dấu nhé: đây là phép cộng (+), mình gộp lại cho nhiều hơn.")

    elif op == "sub":
        col = _first_borrow_column(a, b)
        if col is not None:
            da, db = _pad(a, b)
            x, y = da[col], db[col]
            if given == sub_smaller_from_larger(a, b):
                return Diagnosis("smaller_from_larger",
                                 f"Ở hàng {_col(col)}: {x} không trừ được {y}. Em lấy {10 + x} trừ {y}, "
                                 f"rồi nhớ 1 sang hàng {_col(col + 1)} nhé.")
            if given == sub_borrow_not_returned(a, b):
                return Diagnosis("forgot_borrow",
                                 f"Em lấy {10 + x} − {y} đúng rồi! Nhưng còn phải nhớ 1: cộng thêm 1 vào số trừ "
                                 f"ở hàng {_col(col + 1)} nữa nhé.")
        if b < 10 <= a and given == a - b * 10:
            return Diagnosis("misaligned", f"Em đặt tính thẳng cột nhé: {b} phải thẳng hàng đơn vị với {a % 10}.")
        if given == a + b:
            return Diagnosis("wrong_operation", "Em xem lại dấu nhé: đây là phép trừ (−), mình bớt đi nên kết quả nhỏ hơn.")

    elif op == "mul":
        if given == a + b:
            return Diagnosis("wrong_operation", "Em xem lại dấu nhé: đây là phép nhân (×), không phải phép cộng.")
        neighbours = {a * (b - 1), a * (b + 1), (a - 1) * b, (a + 1) * b}
        if a <= 10 and b <= 10 and given in neighbours:
            table = a if a >= 2 else b
            return Diagnosis("table_neighbour", f"Gần đúng rồi! Em đọc lại bảng nhân {table} thật chậm nhé.")
        if b <= 9 < a:
            col = _first_mul_carry_column(a, b)
            if col is not None and given == mul_without_carry(a, b):
                d = _digits(a)[col]
                p = d * b
                return Diagnosis("forgot_carry", f"Ở hàng {_col(col)}: {d} × {b} = {p}. Em viết {p % 10} và nhớ "
                                                 f"{p // 10} để cộng vào hàng {_col(col + 1)} nhé.")

    else:  # div
        if "0" in str(correct) and given == int(str(correct).replace("0", "") or "0"):
            return Diagnosis("missing_zero", "Khi hạ một chữ số xuống mà không chia được, em nhớ viết 0 vào thương nhé.")
        if given in (correct - 1, correct + 1):
            return Diagnosis("div_check", f"Em thử nhân ngược lại để kiểm tra: {given} × {b} = {given * b}, "
                                          f"chưa bằng {a} đâu.")
        if given == a - b:
            return Diagnosis("wrong_operation", "Em xem lại dấu nhé: đây là phép chia (:), không phải phép trừ.")

    if given >= 10 and given != correct and sorted(str(given)) == sorted(str(correct)):
        return Diagnosis("transposed_digits", "Các chữ số đúng rồi nhưng bị đảo chỗ. Em viết lại theo đúng thứ tự hàng nhé.")
    if op in ("add", "sub") and abs(given - correct) == 1:
        return Diagnosis("off_by_one", "Gần đúng rồi, chỉ lệch 1 thôi! Em đếm lại thật cẩn thận nhé.")
    return _generic(op, a, b)
