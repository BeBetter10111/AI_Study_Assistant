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
    return {"dung_sai": (2, 3, 4), "dien_nhieu": (3, 4)}.get(t, (None,))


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
            if qtype == "dien_nhieu":
                assert len(item["answer"]) == paper.blanks(item["statements"]) == k
            elif k:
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


def _filled(raw):
    left = iter(raw["answer"])
    return [re.sub(r"\?", lambda _: str(next(left)), s) for s in raw["statements"]]


def _several(outcome, level, k, n=60):
    """Questions with ``k`` blanks from ``n`` different draws (at least half of them must work)."""
    made = [templates.make(outcome, level, "dien_nhieu", random.Random(seed), set(), k) for seed in range(n)]
    made = [raw for raw in made if raw]
    assert len(made) > n / 2, (outcome, level, k)
    return made


@pytest.mark.parametrize("k", [2, 3, 4, 5, 6])
def test_several_blanks_have_the_right_keys(k):
    """Every line is worked out again from its text, not from the generator."""
    for raw in _several("T1.SO.01", "M1", k):                                    # đếm nhiều nhóm
        assert raw["answer"] == [s.count(s[0]) for s in raw["statements"]]
    for raw in _several("T1.SO.01", "M2", k):                                    # dãy số
        run = [int(n) for n in _filled(raw)[0].split(", ")]
        assert {b - a for a, b in zip(run, run[1:])} in ({1}, {-1}) and 0 <= min(run) and max(run) <= 10
        assert not raw["statements"][0].startswith("?")
    for level in ("M1", "M2"):                                                   # tách, gộp
        for raw in _several("T1.SO.03", level, k):
            for line in _filled(raw):
                whole, a, b = map(int, re.fullmatch(r"(\d+) gồm (\d+) và (\d+)", line).groups())
                assert whole == a + b <= 10
    for level in ("M1", "M2"):                                                   # tính nhẩm, bộ ba số
        for raw in _several("T1.SO.04", level, k):
            sets = [set(map(int, m)) for m in re.findall(r"(\d+), (\d+), (\d+)", raw["question"])]
            for line in _filled(raw):
                a, op, b, r = re.fullmatch(r"(\d+) ([+-]) (\d+) = (\d+)", line).groups()
                assert int(r) == (int(a) + int(b) if op == "+" else int(a) - int(b)) >= 0
                assert level == "M1" or {int(a), int(b), int(r)} in sets
            assert level == "M1" or any(not s.endswith("?") for s in raw["statements"])


@pytest.mark.parametrize("k", [3, 4, 5, 6])
def test_ordering_asks_for_the_whole_row(k):
    for level in ("M1", "M2", "M3"):
        for raw in _several("T1.SO.02", level, k):
            q = raw["question"]
            if m := re.match(r"Tính (\d+) ([+-]) (\d+), rồi xếp kết quả cùng các số (.+) theo", q):
                a, op, b, rest = m.groups()
                shown = [int(a) + int(b) if op == "+" else int(a) - int(b)] + [int(n) for n in rest.split(", ")]
            else:
                shown = [int(n) for n in re.search(r"các số (.+) theo", q).group(1).split(", ")]
            assert ("Tính" in q) == (level == "M3") and len(set(shown)) == k
            assert raw["answer"] == sorted(shown, reverse="từ lớn đến bé" in q)


def test_shapes_of_a_row_a_train_and_a_house_are_counted_right():
    for w in range(2, 5):
        for n in range(2, 6):
            assert paper.picture_counts(f"[[tau:{w}:{n}]]") == {"tron": n, "vuong": w + 1, "chunhat": 2, "tamgiac": 2}
    assert paper.picture_counts("[[nha:3]]") == {"tron": 1, "vuong": 3, "chunhat": 2, "tamgiac": 1}
    kinds = {v: k for k, v in templates._SHAPES.items()}
    for level in ("M1", "M2", "M3"):
        for k in (2, 3, 4):
            for raw in _several("T1.HH.02", level, k):
                tokens = re.findall(r"\[\[[^\]]+\]\]", raw["question"])
                counts = ({x: sum(f"shape:{x}:" in t for t in tokens) for x in kinds.values()} if level == "M1"
                          else paper.picture_counts(tokens[0]))
                for line, got in zip(raw["statements"], raw["answer"]):
                    if m := re.fullmatch(r"Số (.+) nhiều hơn số (.+) là: \?", line):
                        assert got == counts[kinds[m.group(1)]] - counts[kinds[m.group(2)]] > 0 and level == "M3"
                    else:
                        assert got == counts[kinds[line.split(":")[0].lower()]]
    assert paper.token_problems("[[tau:4:5]] [[nha:1]]") == []
    for bad in ("[[tau:5:2]]", "[[tau:3]]", "[[nha:0]]", "[[nha:2:2]]", "[[nha:x]]"):
        assert paper.token_problems(bad), bad


def test_a_first_term_paper_has_the_forms_of_a_school_test_without_the_ai():
    scope = curriculum.scope(1, "toan", "cuoi_hk1")
    cells = [("T1.SO.01", "M1"), ("T1.SO.02", "M2"), ("T1.SO.03", "M1"), ("T1.SO.04", "M2"), ("T1.HH.02", "M3")]
    rows = bp.finalize([{"outcome": o, "level": lv, "count": 2} for o, lv in cells], scope,
                       item_points=[[1.0, 1.0]] * 5)
    llm = fake_llm()
    for seed in range(10):
        items = generation.make_paper(llm, grade=1, subject_title="Toán", rows=rows, seed=seed)
        assert paper.check(items, rows)["ok"], paper.check(items, rows)
        assert {it["outcome"] for it in items if it["type"] == "dien_nhieu"} == {o for o, _ in cells}
        assert sum(it["type"] == "dien_nhieu" for it in items) == 5          # one per outcome, not every question
    assert llm.calls["n"] == 0


def test_sums_of_one_question_are_not_asked_again():
    for seed in range(40):
        used, rng = set(), random.Random(seed)
        many = templates.make("T1.SO.04", "M1", "dien_nhieu", rng, used, 6)
        asked = {tuple(sorted(s[:-4].split(" + "))) if "+" in s else s for s in many["statements"]}
        for _ in range(5):
            q = templates.make("T1.SO.04", "M1", "dien_so", rng, used)["question"]
            assert (tuple(sorted(q[:-4].split(" + "))) if "+" in q else q) not in asked


def test_without_a_frame_the_ai_writes_another_type(monkeypatch):
    monkeypatch.delitem(templates._GENERATORS, "T1.SO.04")
    rows = bp.finalize([{"outcome": "T1.SO.04", "level": "M1", "count": 1}], SCOPE, item_points=[[1.0]])
    assert generation.slots(rows)[0]["type"] == "dien_nhieu"
    items = generation.make_paper(fake_llm(), grade=1, subject_title="Toán", rows=rows, seed=1)
    assert items[0]["type"] == "mcq" and items[0]["question"]
