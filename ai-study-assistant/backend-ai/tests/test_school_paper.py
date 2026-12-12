"""Paper of a class practice test: checks against the blueprint, key checks, grading, AI generation with a fake."""
import re

import pytest

from app.school import blueprint as bp
from app.school import curriculum, generation, paper

SCOPE = curriculum.scope(1, "toan", "cuoi_hk2")
ROWS = bp.finalize([
    {"outcome": "T1.SO.09", "level": "M1", "count": 2},
    {"outcome": "T1.SO.08", "level": "M2", "count": 1},
    {"outcome": "T1.SO.10", "level": "M3", "count": 1},
], SCOPE, item_points=[[2.5, 2.5], [2.0], [3.0]])


def _items():
    """Items 1..4 in blueprint order (programme order: T1.SO.08 M2, T1.SO.09 M1 ×2, T1.SO.10 M3)."""
    raw = {
        "T1.SO.08": [("dung_sai", {"question": "Đúng ghi Đ, sai ghi S:", "statements": ["45 > 54", "70 < 72"],
                                   "answer": [False, True]})],
        "T1.SO.09": [("dien_so", {"question": "35 + 4 = ?", "answer": 39}),
                     ("mcq", {"question": "Kết quả của 68 - 20 = ?", "options": ["48", "88", "40"], "answer": 0})],
        "T1.SO.10": [("dien_so", {"question": "Lan có 25 cái kẹo, mẹ cho thêm 13 cái. Lan có tất cả bao nhiêu cái "
                                              "kẹo?", "answer": 38,
                                  "explanation": "Thêm vào thì làm phép cộng: 25 + 13 = 38."})],
    }
    numbers = bp.question_numbers(ROWS)
    out = []
    for row in ROWS:
        for pos, (t, r) in enumerate(raw[row["outcome"]]):
            item, problems = paper.finish_item(r, no=numbers[row["id"]][pos], row=row,
                                               points=row["item_points"][pos], qtype=t)
            assert not problems, problems
            out.append(item)
    return out


def test_a_good_paper_passes_and_guides_are_written_from_the_key():
    items = _items()
    report = paper.check(items, ROWS)
    assert report["ok"], report
    assert items[2]["guide"].startswith("Chọn đúng A (48): 2,5 điểm")
    assert "Mỗi ý đúng được 1 điểm (a) S; b) Đ)" in items[0]["guide"]


@pytest.mark.parametrize("change, expected", [
    (lambda it: it[1].update(answer=40), "Đáp án 40 sai"),
    (lambda it: it[2].update(answer=1), "Đáp án B sai"),
    (lambda it: it[0].update(answer=[True, True]), "phải là S"),
    (lambda it: it[1].update(question="135 + 4 = ?", answer=139), "vượt phạm vi 100"),
    (lambda it: it[3].update(explanation=""), "Mức 3 cần có giải thích"),
    (lambda it: it[3].update(level="M1"), "phải ở Mức 3"),
    (lambda it: it[3].update(points=2.0), "Điểm phải là 3"),
    (lambda it: it[2].update(question=it[1]["question"], type="dien_so", answer=39, options=None), "Trùng ý"),
    (lambda it: it[1].update(question="[[shape:sao:do:to]] 3 + 4 = ?", answer=7), "Hình vẽ"),
    (lambda it: it.pop(), "đề có 3 câu"),
])
def test_check_catches_each_problem(change, expected):
    items = _items()
    change(items)
    report = paper.check(items, ROWS)
    assert not report["ok"]
    text = " ".join(report["errors"] + [i for r in report["items"] for i in r["issues"]])
    assert expected in text, text


def test_grading_on_the_server_with_partial_true_false():
    items = _items()
    result = paper.grade(items, {"1": [False, False], "2": "39", "3": 1, "4": 38})
    assert result["score"] == pytest.approx(1.0 + 2.5 + 0 + 3.0)
    assert [p["correct"] for p in result["per_item"]] == [False, True, False, True]
    assert paper.grade(items, {})["score"] == 0


def test_public_items_hide_the_key():
    for it in paper.public_items(_items()):
        assert "answer" not in it and "guide" not in it and "explanation" not in it


def test_dung_sai_parts_keep_quarter_points():
    assert paper.dung_sai_parts(1.0) == 4 and paper.dung_sai_parts(0.75) == 3 and paper.dung_sai_parts(0.5) == 2
    assert paper.dung_sai_parts(0.25) is None and paper.dung_sai_parts(1.25) is None


def fake_llm(*, bad_first=False):
    calls = {"n": 0}

    def llm(prompt, schema, temperature):
        calls["n"] += 1
        name = schema.__name__
        if name == "BlueprintProposal":
            return {"rows": [{"outcome": "T1.SO.09", "level": "M1", "count": 5},
                             {"outcome": "T1.SO.08", "level": "M2", "count": 3},
                             {"outcome": "T1.SO.10", "level": "M3", "count": 2},
                             {"outcome": "NGOAI.PHAM.VI", "level": "M1", "count": 2}]}
        if name == "ReviewBatch":
            nos = [int(n) for n in re.findall(r"^- Câu (\d+) ", prompt, re.M)]
            return {"reviews": [{"no": n, "matches_requirement": True, "level_ok": True, "clear": True,
                                 "answer_correct": True} for n in nos]}
        k = int(re.search(r"Viết (\d+) câu", prompt).group(1))
        seed = calls["n"] * 7
        if name == "WordBatch":
            wrong = bad_first and calls["n"] < 4
            return {"questions": [{"question": f"Lan có {20 + seed % 40 + i} cái kẹo, mẹ cho thêm "
                                               f"{11 if not wrong else 19} cái. Hỏi Lan có tất cả bao nhiêu cái kẹo?",
                                   "expression": f"{20 + seed % 40 + i} + {11 if not wrong else 19}",
                                   "explanation": "Thêm vào thì làm phép cộng."} for i in range(k)]}
        if name == "MCQBatch":
            return {"questions": [{"question": f"Tính: {10 + seed % 50 + i} + 1 = ?",
                                   "options": [str(11 + seed % 50 + i), "5", "9"], "answer_index": 0,
                                   "explanation": "Cộng thêm 1."} for i in range(k)]}
        if name == "NumberBatch":
            wrong = bad_first and calls["n"] < 4
            return {"questions": [{"question": f"{20 + seed % 40 + i} + 2 = ?",
                                   "answer": 22 + seed % 40 + i + (1 if wrong else 0),
                                   "explanation": "Cộng thêm 2."} for i in range(k)]}
        return {"questions": [{"question": f"Đúng ghi Đ, sai ghi S (bộ {seed + i}):",
                               "statements": [f"{seed % 30 + i} + 1 = {seed % 30 + i + 1}",
                                              f"{seed % 30 + i + 40} < {seed % 30 + i}", "50 > 5",
                                              "3 = 4"][:4],
                               "answers": [True, False, True, False]} for i in range(k)]}
    llm.calls = calls
    return llm


def test_ai_blueprint_is_normalised_into_scope():
    rows, notes = generation.make_blueprint(fake_llm(), grade=1, subject_title="Toán", term="cuoi_hk2", scope=SCOPE,
                                            n=10, mix=bp.DEFAULT_MIX)
    assert bp.validate(rows, SCOPE) == []
    assert any("NGOAI.PHAM.VI" in n for n in notes)


def test_ai_blueprint_out_of_scope_only_is_an_error():
    def llm(prompt, schema, temperature):
        return {"rows": [{"outcome": "T9.XX.01", "level": "M1", "count": 10}]}
    with pytest.raises(generation.GenerationError):
        generation.make_blueprint(llm, grade=1, subject_title="Toán", term="cuoi_hk2", scope=SCOPE, n=10,
                                  mix=bp.DEFAULT_MIX)


def test_ai_paper_follows_the_blueprint_and_rewrites_wrong_keys():
    rows, _ = generation.make_blueprint(fake_llm(), grade=1, subject_title="Toán", term="cuoi_hk2", scope=SCOPE,
                                        n=10, mix=bp.DEFAULT_MIX)
    items = generation.make_paper(fake_llm(bad_first=True), grade=1, subject_title="Toán", rows=rows)
    assert [it["no"] for it in items] == list(range(1, 11))
    slots = generation.slots(rows)
    for it, slot in zip(items, slots):
        assert (it["row"], it["level"], it["points"]) == (slot["row"], slot["level"], slot["points"])
    report = paper.check(items, rows)
    assert report["ok"], report
