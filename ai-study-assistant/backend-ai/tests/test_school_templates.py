"""Code-built questions (mẫu chuẩn), word problems keyed from their sum, repeats and pictures on a paper."""
import random
import re

import pytest

from app.school import blueprint as bp
from app.school import curriculum, generation, paper, templates
from app.school.curriculum import OUTCOMES
from tests.test_school_paper import fake_llm

CELLS = [(o.id, lv, t) for o in OUTCOMES.values() if templates.covers(o.id) for lv in o.levels for t in o.types]


def _parts(t):
    return (2, 3, 4) if t == "dung_sai" else (None,)


@pytest.mark.parametrize("outcome,level,qtype", CELLS)
def test_every_frame_gives_valid_questions_and_no_repeats(outcome, level, qtype):
    for k in _parts(qtype):
        rng, used, seen = random.Random(1), set(), []
        made = 0
        for _ in range(8):
            raw = templates.make(outcome, level, qtype, rng, used, k)
            if raw is None:
                break
            made += 1
            item, problems = paper.finish_item(raw, no=1, row={"id": "r1", "outcome": outcome, "level": level},
                                               points=0.25 * (k or 4), qtype=qtype)
            assert not problems and not paper.item_problems(item), (raw, problems, paper.item_problems(item))
            assert item["key"] == raw["key"]
            if k:
                assert len(item["statements"]) == k and True in item["answer"] and False in item["answer"]
            assert not any(paper.duplicate(prev, item) for prev in seen), raw
            seen.append(item)
        assert made >= 1, (outcome, level, qtype, k)


def test_template_keys_are_right_when_checked_independently():
    rng = random.Random(7)
    for _ in range(200):
        raw = templates.make("T1.SO.01", "M1", "dien_so", rng, set())
        picture = raw["question"].split("?", 1)[1]
        emoji = picture.strip()[0]
        assert raw["answer"] == picture.count(emoji)
        raw = templates.make("T1.SO.09", "M1", "dien_so", rng, set())
        a, op, b = re.match(r"(\d+) ([+-]) (\d+) = \?", raw["question"]).groups()
        assert raw["answer"] == (int(a) + int(b) if op == "+" else int(a) - int(b))
        if op == "+":
            assert int(a) % 10 + int(b) % 10 < 10                       # không nhớ
        else:
            assert int(a) % 10 >= int(b) % 10
        raw = templates.make("T1.SO.08", "M1", "mcq", rng, set())
        x, y = map(int, re.findall(r"(\d+) … (\d+)", raw["question"])[0])
        assert raw["options"][raw["answer"]] == (">" if x > y else "<" if x < y else "=")
        raw = templates.make("T1.HH.02", "M2", "dien_so", rng, set())
        kind = {v: k for k, v in templates._SHAPES.items()}[re.match(r"Có mấy (.+)\?", raw["question"]).group(1)]
        assert raw["answer"] == len(re.findall(rf"\[\[shape:{kind}:", raw["question"]))


SCOPE = curriculum.scope(1, "toan", "cuoi_hk2")


def test_a_math_paper_of_code_built_questions_calls_no_model():
    rows = bp.finalize([{"outcome": o, "level": lv, "count": 2} for o, lv in
                        [("T1.SO.02", "M1"), ("T1.SO.04", "M1"), ("T1.HH.02", "M1"), ("T1.HH.02", "M2"),
                         ("T1.HH.05", "M1"), ("T1.SO.08", "M2"), ("T1.SO.09", "M2"), ("T1.HH.06", "M3")]], SCOPE)
    llm = fake_llm()
    for seed in range(5):
        items = generation.make_paper(llm, grade=1, subject_title="Toán", rows=rows, seed=seed)
        report = paper.check(items, rows)
        assert report["ok"], report
        assert all(it["source"] == "template" for it in items)
    assert llm.calls["n"] == 0


def test_word_problems_are_built_by_code_with_computed_keys():
    rng = random.Random(5)
    for oid, high in (("T1.SO.06", 10), ("T1.SO.10", 100)):
        for level in ("M2", "M3"):
            for _ in range(100):
                raw = templates.make(oid, level, "dien_so", rng, set())
                n = [int(x) for x in re.findall(r"\d+", raw["question"])]
                story = raw["question"]
                if "lúc đầu" in story:
                    expected = n[1] - n[0] if "thêm" in story else n[0] + n[1]
                elif "tất cả" in story:
                    expected = n[0] + n[1]
                else:
                    expected = n[0] - n[1]
                assert raw["answer"] == expected and 1 <= raw["answer"] <= high, raw
    raw = templates.make("T1.SO.06", "M2", "mcq", rng, set())
    a, op, b = raw["options"][raw["answer"]].split()
    assert raw["question"].count(a) and raw["question"].count(b)


def test_ai_word_problems_take_their_key_from_the_sum_and_use_few_calls(monkeypatch):
    # The AI path stays for a cell code cannot fill: switch the frames off to exercise it.
    monkeypatch.delitem(templates._GENERATORS, "T1.SO.10")
    rows = bp.finalize([{"outcome": "T1.SO.09", "level": "M1", "count": 3},
                        {"outcome": "T1.SO.10", "level": "M3", "count": 2}], SCOPE)
    llm = fake_llm()
    seen = []
    items = generation.make_paper(llm, grade=1, subject_title="Toán", rows=rows, seed=3,
                                  progress=lambda d, t: seen.append((d, t)))
    assert paper.check(items, rows)["ok"]
    words = [it for it in items if it["outcome"] == "T1.SO.10"]
    for it in words:
        a, b = map(int, re.findall(r"(\d+) cái", it["question"])[:2])
        got = it["answer"] if it["type"] == "dien_so" else int(it["options"][it["answer"]])
        assert it["source"] == "ai" and got == a + b
    assert llm.calls["n"] == 2                            # one request writes them, one reviews them
    assert seen[0] == (3, 5) and seen[-1] == (5, 5)


def test_word_problem_checks():
    slot = {"outcome": "T1.SO.10", "type": "dien_so", "level": "M3"}
    rng = random.Random(0)
    raw, problems = generation.word_problem({"question": "Có 25 quả cam, thêm 13 quả.", "expression": "25 + 13"},
                                            slot=slot, rng=rng)
    assert raw["answer"] == 38 and not problems
    _, problems = generation.word_problem({"question": "Có 27 quả cam, thêm 15 quả.", "expression": "27 + 15"},
                                          slot=slot, rng=rng)
    assert any("có nhớ" in p for p in problems)
    _, problems = generation.word_problem({"question": "Có 20 quả cam, thêm 10 quả.", "expression": "30 + 10"},
                                          slot=slot, rng=rng)
    assert any("không khớp" in p for p in problems)
    _, problems = generation.word_problem({"question": "Có 5 quả cam.", "expression": "năm cộng ba"}, slot=slot,
                                          rng=rng)
    assert problems
    raw, _ = generation.word_problem({"question": "Có 8 bạn, 3 bạn về.", "expression": "8 - 3"},
                                     slot={"outcome": "T1.SO.06", "type": "mcq", "level": "M2"}, rng=rng)
    assert raw["options"][raw["answer"]] == "8 - 3" and len(set(raw["options"])) == len(raw["options"])


def test_ai_questions_with_pictures_are_refused_and_rewritten(monkeypatch):
    monkeypatch.delitem(templates._GENERATORS, "T1.HH.04")      # exercise the AI path of this cell
    rows = bp.finalize([{"outcome": "T1.HH.04", "level": "M1", "count": 1}], SCOPE)
    calls = {"n": 0}

    def llm(prompt, schema, temperature):
        calls["n"] += 1
        if schema.__name__ == "ReviewBatch":
            return {"reviews": []}
        bad = calls["n"] == 1
        q = ("Quan sát hình dưới đây, bút nào dài hơn?" if bad else "Bút chì dài 8 cm, bút mực dài 12 cm. Bút nào "
             "dài hơn?")
        n = int(re.search(r"Viết (\d+) câu", prompt).group(1))
        return {"questions": [{"question": q, "options": ["[[shape:vuong:do:to]]" if bad else "bút mực", "bút chì"],
                               "answer_index": 0} for _ in range(n)]}
    items = generation.make_paper(llm, grade=1, subject_title="Toán", rows=rows, seed=1)
    assert "Bút chì dài 8 cm" in items[0]["question"] and not items[0]["warnings"]
    assert calls["n"] == 3                                # write, review, rewrite (then the rewrite is reviewed)


def test_repeats_pictures_and_tokens():
    a = {"type": "mcq", "question": "Hình nào là hình vuông?", "answer": 0,
         "options": ["[[shape:vuong:do:to]]", "[[shape:tron:xanh:nho]]"]}
    b = {**a, "options": ["[[shape:vuong:tim:nho]]", "[[shape:chunhat:vang:dai]]"]}
    assert not paper.duplicate(a, b)
    assert paper.duplicate(a, dict(a))
    c = {"type": "dien_so", "question": "3 + 4 = ?", "answer": 7}
    assert paper.duplicate(c, {"type": "dien_so", "question": "4 + 3 = ?", "answer": 7})
    apples = {"type": "dien_so", "question": "Có bao nhiêu quả táo? 🍎🍎🍎", "answer": 3}
    assert not paper.duplicate(apples, {"type": "dien_so", "question": "Có bao nhiêu quả táo? 🍎🍎🍎🍎🍎", "answer": 5})
    assert paper.duplicate({**a, "key": "x"}, {**b, "key": "x"})

    item, problems = paper.clean_item({"question": "[[vuong:do:to]] Đây là hình gì?", "options": ["a", "b"],
                                       "answer": 0}, qtype="mcq")
    assert not problems and item["question"].startswith("[[shape:vuong:do:to]]")
    talk = {"type": "mcq", "question": "Trong hình vẽ dưới đây, quả nào ở giữa?", "options": ["a", "b"], "answer": 0,
            "level": "M1", "outcome": "T1.HH.01", "points": 0.5}
    assert any("không có hình" in p for p in paper.item_problems(talk))


def test_solids_and_rulers_are_drawn_and_counted_right():
    rng = random.Random(11)
    for _ in range(100):
        raw = templates.make("T1.HH.04", "M1", "dien_so", rng, set())
        assert raw["answer"] == int(re.match(r"\[\[thuoc:(\d+):", raw["question"]).group(1))
        raw = templates.make("T1.HH.03", "M2", "dien_so", rng, set())
        kind = "lapphuong" if "lập phương" in raw["question"].split("?")[0] else "hop"
        assert raw["answer"] == raw["question"].count(f"[[khoi:{kind}:")
        assert "[[khoi:lapphuong:" in raw["question"] and "[[khoi:hop:" in raw["question"]
    assert paper.token_problems("[[khoi:hop:do:ngang]] [[thuoc:7:xanh]]") == []
    assert paper.token_problems("[[khoi:cau:do:to]]") and paper.token_problems("[[thuoc:16:do]]")


def test_positions_use_a_row_picture_and_the_right_neighbour():
    rng = random.Random(4)
    names = paper.ROW_ANIMALS
    for _ in range(200):
        raw = templates.make("T1.HH.01", "M1", "mcq", rng, set())
        codes = re.search(r"\[\[hang:([a-z:]+)\]\]", raw["question"]).group(1).split(":")
        row = [names[c] for c in codes]
        assert not re.search(r"[\U0001F400-\U0001F43F]", raw["question"])          # no loose emoji to wrap
        right = raw["options"][raw["answer"]]
        if m := re.search(r"ngay bên phải (.+) là:", raw["question"]):
            assert row.index(right) == row.index(m.group(1)) + 1 and m.group(1) not in raw["options"]
        elif m := re.search(r"ngay bên trái (.+) là:", raw["question"]):
            assert row.index(right) == row.index(m.group(1)) - 1 and m.group(1) not in raw["options"]
        else:
            assert len(row) % 2 and row.index(right) == len(row) // 2
    assert paper.token_problems("[[hang:cho:khi:bo]]") == []
    assert paper.token_problems("[[hang:cho]]") and paper.token_problems("[[hang:cho:rong]]")
    assert paper.token_problems("[[hang:cho:cho]]")
