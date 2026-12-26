import random

from app.kids import worksheet as ws


def _ops(items):
    return [next(op for op, s in ws._SHOWN.items() if f" {s} " in it["q"]) for it in items]


def _check_answers(items):
    for it in items:
        a, sym, b = it["q"].split(" ")
        a, b = int(a), int(b)
        expected = {"+": a + b, "−": a - b, "×": a * b, ":": a // b}[sym]
        assert it["a"] == expected
        if sym == ":":
            assert a % b == 0
        if sym == "−":
            assert it["a"] >= 0


def test_requested_multiplication_is_never_dropped_even_in_grade_1():
    for grade in range(1, 6):
        items = ws.generate("cho em 10 bài tính cộng và nhân", grade, random.Random(grade))
        ops = _ops(items)
        assert len(items) == 10
        assert ops.count("add") == 5 and ops.count("mul") == 5
        _check_answers(items)


def test_grade_1_note_when_asking_for_multiplication():
    text = ws.reply("cho em 10 bài tính cộng và nhân", 1)
    assert "phép nhân" in text


def test_grade_2_mostly_carrying():
    rng = random.Random(7)
    items = ws.generate("cho em 10 bài tính cộng", 2, rng) + ws.generate("cho em 10 bài tính cộng", 2, rng)
    carry = sum(ws._carries(*map(int, it["q"].split(" + "))) for it in items)
    assert carry >= 10
    _check_answers(items)


def test_grade_3_bigger_numbers_and_all_answers_correct():
    for seed in range(30):
        items = ws.generate("cho em 10 bài toán", 3, random.Random(seed))
        assert set(_ops(items)) <= {"add", "sub", "mul", "div"}
        _check_answers(items)
    items = ws.generate("cho em 10 bài tính cộng trừ", 3, random.Random(1))
    assert all(max(map(int, it["q"].replace("−", "+").split(" + "))) >= 100 for it in items)


def test_grade_1_stays_within_100():
    for seed in range(30):
        for it in ws.generate("cho em 10 bài cộng trừ", 1, random.Random(seed)):
            nums = [int(x) for x in it["q"].replace("−", "+").split(" + ")]
            assert max(nums) < 100 and it["a"] <= 100
