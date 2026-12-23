"""Paper of a class practice test: checks against the blueprint, key checks, grading, AI generation with a fake."""
import io
import re

import pytest
from docx import Document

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
    assert sum(p["earned"] for p in result["per_item"]) == pytest.approx(6.5) and result["score"] == 7
    assert [p["correct"] for p in result["per_item"]] == [False, True, False, True]
    assert paper.grade(items, {})["score"] == 0


def test_the_score_of_a_test_has_no_decimals():
    rounded = {0: 0, 0.25: 0, 0.5: 1, 6.25: 6, 6.5: 7, 7.5: 8, 8.75: 9, 9.49: 9, 9.5: 10, 10: 10}
    assert {total: paper.whole_score(total) for total in rounded} == rounded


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


def _many(**change):
    raw = {"question": "Tính nhẩm:", "statements": ["1 + 4 = ?", "9 - ? = 4", "2 + 5 = ?", "8 - 2 = ?"],
           "answer": [5, 5, 7, 6], **change}
    return paper.finish_item(raw, no=1, row={"id": "r1", "outcome": "T1.SO.04", "level": "M1"},
                             points=change.get("points", 1.0), qtype="dien_nhieu")


def test_several_blanks_are_graded_one_by_one():
    item, problems = _many()
    assert not problems and not paper.item_problems(item)
    assert "Mỗi ô đúng được 0,25 điểm (đáp án theo thứ tự: 5; 5; 7; 6)" in item["guide"]

    def graded(value):
        p = paper.grade([item], {"1": value})["per_item"][0]
        return p["earned"], p["correct"], p["given"]
    assert graded([5, "5", 7, 6]) == (1.0, True, [5, 5, 7, 6])
    assert graded([5, None, "", 6]) == (0.5, False, [5, None, None, 6])
    assert graded([5]) == (0.25, False, [5, None, None, None])
    assert graded([True, 5.0, "x", -6, 5]) == (0, False, [None] * 4)
    assert graded(None) == (0, False, None) and graded("5,5,7,6") == (0, False, None)
    assert "answer" not in paper.public_items([item])[0] and paper.public_items([item])[0]["statements"]


@pytest.mark.parametrize("change, expected", [
    ({"answer": [5, 5, 7]}, "một số tự nhiên cho mỗi ô"),
    ({"answer": [5, 5, 7, "sáu"]}, "một số tự nhiên cho mỗi ô"),
    ({"answer": None}, "một số tự nhiên cho mỗi ô"),
    ({"statements": ["1 + 4 = ?"], "answer": [5]}, "từ 2 đến 6 ô"),
    ({"statements": ["?, ?, ?, ?, ?, ?, ?"], "answer": [1] * 7}, "từ 2 đến 6 ô"),
    ({"statements": ["1 + 4 = ?", "2 + 2 = 4", "2 + 1 = ?"], "answer": [5, 3]}, "ít nhất một ô trống"),
    ({"statements": ["1 + 4 = ?", "1 + 4 = ?"], "answer": [5, 5]}, "hai dòng giống nhau"),
    ({"answer": [5, 6, 7, 6]}, "9 - 6 = 4 không đúng"),
    ({"answer": [5, 5, 7, 11]}, "vượt phạm vi 10"),
    ({"statements": ["? + ? = 5", "9 - ? = 4", "8 - 2 = ?"], "answer": [1, 4, 5, 6]}, "nhiều cách điền"),
    ({"statements": ["? < 5", "9 - ? = 4"], "answer": [1, 5]}, "nhiều cách điền"),
    ({"points": 0.75}, "cần đúng 3 ô trống"),
    ({"points": 1.75}, "dạng khác"),
])
def test_bad_questions_with_several_blanks_are_caught(change, expected):
    item, problems = _many(**change)
    assert expected in " ".join(problems or paper.item_problems(item))


def test_blanks_an_item_can_have_keep_quarter_points():
    assert paper.multi_parts(1.0) == [4, 2] and paper.multi_parts(1.5) == [6, 3, 2] and paper.multi_parts(1.25) == [5]
    assert paper.multi_parts(1.75) == [] and paper.multi_parts(0.25) == []


def test_word_file_has_blanks_and_no_picture_codes():
    many, _ = _many()
    scene, _ = _many(question="Hình dưới đây có bao nhiêu hình mỗi loại? [[tau:3:4]]",
                     statements=["Hình tròn: ?", "Hình vuông: ?"], answer=[4, 4])
    shapes, _ = paper.finish_item({"question": "Hình nào là hình tròn?", "answer": 1,
                                   "options": ["[[shape:vuong:do:to]]", "[[shape:tron:do:to]]"]},
                                  no=3, row={"id": "r1", "outcome": "T1.HH.02", "level": "M1"}, points=1.0, qtype="mcq")
    data = paper.to_docx(title="Đề", class_name="1A", subject="Toán", term="Cuối HK1", duration_min=None,
                         views=bp.views(ROWS), items=[many, scene, shapes], passage=None)
    doc = Document(io.BytesIO(data))
    text = "\n".join([p.text for p in doc.paragraphs] + [c.text for t in doc.tables for r in t.rows for c in r.cells])
    assert "[[" not in text and "9 - ...... = 4" in text and "B. (Hình: xem bản in)" in text
    assert "mỗi loại? (Hình: xem bản in)" in text and "5; 5; 7; 6" in text
