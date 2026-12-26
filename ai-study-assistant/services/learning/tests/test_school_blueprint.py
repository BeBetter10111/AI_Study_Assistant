"""Curriculum scope and blueprints of class practice tests: in scope only, total 10, matrix == specification."""
import pytest

from app.school import blueprint as bp
from app.school import curriculum
from app.school.curriculum import LEVELS, OUTCOMES, QTYPES


def test_curriculum_ids_levels_and_types_are_valid():
    assert OUTCOMES, "lop1.json must load"
    for o in OUTCOMES.values():
        assert o.levels and set(o.levels) <= set(LEVELS)
        assert o.types and set(o.types) <= set(QTYPES)
        assert o.term in (1, 2, 3, 4)
    assert curriculum.has_scope(1, "toan") and curriculum.has_scope(1, "tieng_viet")
    assert not curriculum.has_scope(2, "toan")


def test_scope_grows_with_the_term():
    sizes = [len(curriculum.scope(1, "toan", t)) for t in curriculum.TERMS]
    assert sizes == sorted(sizes) and sizes[0] > 0
    early = {o.id for o in curriculum.scope(1, "toan", "giua_hk1")}
    assert "T1.SO.09" not in early          # phạm vi 100 is not taught before HK2


@pytest.mark.parametrize("subject", ["toan", "tieng_viet"])
@pytest.mark.parametrize("term", list(curriculum.TERMS))
def test_every_size_gives_a_valid_blueprint(subject, term):
    scope = curriculum.scope(1, subject, term)
    for n in range(bp.MIN_QUESTIONS, bp.MAX_QUESTIONS + 1):
        rows, _ = bp.normalize([], scope, n)
        assert bp.validate(rows, scope) == [], (n, rows)
        assert sum(r["count"] for r in rows) == n
        assert sum(sum(r["item_points"]) for r in rows) == pytest.approx(10.0)


def test_out_of_scope_and_wrong_levels_are_dropped():
    scope = curriculum.scope(1, "toan", "cuoi_hk1")
    rows, notes = bp.normalize([
        {"outcome": "T1.SO.09", "level": "M1", "count": 3},     # phạm vi 100: not yet in cuối HK1
        {"outcome": "T1.SO.01", "level": "M3", "count": 2},     # outcome not assessed at M3
        {"outcome": "HACK", "level": "M1", "count": 9},
        {"outcome": "T1.SO.04", "level": "M1", "count": 4},
    ], scope, 10)
    allowed = {o.id for o in scope}
    assert all(r["outcome"] in allowed for r in rows)
    assert all(r["level"] in OUTCOMES[r["outcome"]].levels for r in rows)
    assert len(notes) >= 3
    assert bp.validate(rows, scope) == []


def test_every_level_is_present_and_follows_the_mix():
    scope = curriculum.scope(1, "toan", "cuoi_hk2")
    rows, _ = bp.normalize([{"outcome": "T1.SO.09", "level": "M1", "count": 10}], scope, 10, {"M1": 50, "M2": 30,
                                                                                               "M3": 20})
    per_level = {lv: sum(r["count"] for r in rows if r["level"] == lv) for lv in LEVELS}
    assert per_level == {"M1": 5, "M2": 3, "M3": 2}


def test_points_are_quarter_steps_and_m3_is_worth_more():
    pts = bp.question_points(["M1"] * 5 + ["M2"] * 3 + ["M3"] * 2)
    assert sum(pts) == pytest.approx(10.0)
    assert all(abs(p / 0.25 - round(p / 0.25)) < 1e-9 for p in pts)
    assert min(pts[-2:]) > max(pts[:5])


def test_matrix_and_specification_agree():
    scope = curriculum.scope(1, "tieng_viet", "cuoi_hk2")
    rows, _ = bp.normalize([], scope, 12)
    views = bp.views(rows)
    matrix, spec = views["matrix"], views["spec"]
    assert matrix["total"] == {"count": 12, "points": 10.0, "percent": 100.0}
    assert sum(s["count"] for s in spec) == matrix["total"]["count"]
    assert sum(s["points"] for s in spec) == pytest.approx(matrix["total"]["points"])
    assert sum(s["percent"] for s in spec) == pytest.approx(100.0)
    for lv in LEVELS:
        assert matrix["totals"][lv]["count"] == sum(s["count"] for s in spec if s["level"] == lv)
        assert matrix["totals"][lv]["points"] == pytest.approx(sum(s["points"] for s in spec if s["level"] == lv))
    numbers = sorted(n for s in spec for n in s["questions"])
    assert numbers == list(range(1, 13))
    assert sorted(n for line in matrix["lines"] for c in line["cells"].values() for n in c["questions"]) == numbers


def test_validate_reports_teacher_mistakes():
    scope = curriculum.scope(1, "toan", "cuoi_hk2")
    rows = bp.finalize([{"outcome": "T1.SO.09", "level": "M1", "count": 4}], scope, item_points=[[1, 1, 1, 1]])
    errors = bp.validate(rows, scope)
    assert any("Tổng điểm" in e for e in errors)
    assert any("Mức 3" in e for e in errors)
    bad = bp.finalize([{"outcome": "T1.SO.09", "level": "M1", "count": 2}], scope, item_points=[[0.3, 0.7]])
    assert any("0,25" in e for e in bp.validate(bad, scope))
    outside = bp.finalize([{"outcome": "V1.AV.01", "level": "M1", "count": 1}], scope, item_points=[[10]])
    assert any("phạm vi" in e for e in bp.validate(outside, scope))
