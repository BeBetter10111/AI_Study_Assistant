"""Blueprint of a practice test: the matrix (ma trận) and the specification (bản đặc tả) are two views of ONE list.

A blueprint is a list of rows ``{"id", "outcome", "level", "count", "item_points"}``: ``count`` questions on one
learning outcome (``app.school.curriculum``) at one level, worth ``item_points`` each. The matrix groups the rows by
topic × level; the specification lists them per outcome. Both are computed here from the same rows, so they always
agree, and the percentages are computed, never typed.

Rules every blueprint must meet (``validate``): only outcomes of the scope, only levels the outcome allows, points in
steps of 0.25, total exactly 10, every level M1/M2/M3 present (the test must discriminate).
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from app.school.curriculum import LEVEL_NAMES, LEVELS, OUTCOMES, Outcome

TOTAL_POINTS = 10.0
STEP = 0.25
QUARTERS = int(TOTAL_POINTS / STEP)          # 40
MIN_QUESTIONS, MAX_QUESTIONS = 4, 30
DEFAULT_MIX = {"M1": 50, "M2": 30, "M3": 20}
LEVEL_WEIGHT = {"M1": 1.0, "M2": 1.0, "M3": 1.5}   # a M3 question is worth more points


def _quarters(points: float) -> Optional[int]:
    q = round(points / STEP)
    return q if abs(q * STEP - points) < 1e-9 else None


def _largest_remainder(total: int, weights: Sequence[float], minimum: int = 0) -> List[int]:
    """Split the integer ``total`` proportionally to ``weights`` (each share >= minimum when possible)."""
    if not weights:
        return []
    out = [minimum] * len(weights)
    left = total - minimum * len(weights)
    if left < 0:
        raise ValueError("total too small for the minimum share")
    wsum = sum(weights) or 1.0
    exact = [left * w / wsum for w in weights]
    for i, e in enumerate(exact):
        out[i] += int(e)
    rest = total - sum(out)
    order = sorted(range(len(weights)), key=lambda i: (-(exact[i] - int(exact[i])), -weights[i], i))
    for i in order[:rest]:
        out[i] += 1
    return out


def level_targets(n: int, mix: Mapping[str, float], available: Iterable[str]) -> Dict[str, int]:
    """Questions per level for ``n`` questions: proportional to ``mix``, at least one per available level."""
    levels = [lv for lv in LEVELS if lv in set(available)]
    if not levels:
        return {}
    weights = [max(float(mix.get(lv, 0) or 0), 0.0) or 1.0 for lv in levels]
    minimum = 1 if n >= len(levels) else 0
    counts = _largest_remainder(n, weights, minimum)
    return {lv: c for lv, c in zip(levels, counts) if c > 0}


def question_points(levels: Sequence[str]) -> List[float]:
    """Points of each question (in order) so that the total is exactly 10, in 0.25 steps, M3 weighted higher."""
    if not levels:
        return []
    if len(levels) > QUARTERS:
        raise ValueError("too many questions for 0.25-point steps")
    quarters = _largest_remainder(QUARTERS, [LEVEL_WEIGHT[lv] for lv in levels], minimum=1)
    return [q * STEP for q in quarters]


def _merge(raw: Iterable[Mapping[str, Any]], allowed: Mapping[str, Outcome]) -> Tuple[List[Dict], List[str]]:
    merged: "OrderedDict[Tuple[str, str], int]" = OrderedDict()
    notes: List[str] = []
    for r in raw:
        oid = str(r.get("outcome") or "").strip()
        level = str(r.get("level") or "").strip().upper()
        try:
            count = int(r.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        if oid not in allowed:
            notes.append(f"Bỏ yêu cầu “{oid}” vì nằm ngoài phạm vi chương trình đã chọn.")
            continue
        if level not in allowed[oid].levels:
            notes.append(f"Bỏ {oid} ở {level or '?'}: yêu cầu này không đánh giá ở mức đó.")
            continue
        if count <= 0:
            continue
        merged[(oid, level)] = merged.get((oid, level), 0) + count
    return [{"outcome": o, "level": lv, "count": c} for (o, lv), c in merged.items()], notes


def _order_key(row: Mapping[str, Any], order: Mapping[str, int]) -> Tuple[int, int]:
    return order.get(row["outcome"], 10**6), LEVELS.index(row["level"])


def finalize(rows: Iterable[Mapping[str, Any]], scope: Sequence[Outcome],
             item_points: Optional[Sequence[Sequence[float]]] = None) -> List[Dict[str, Any]]:
    """Order rows like the programme, number them r1.., and give each question its points (or keep the given)."""
    order = {o.id: i for i, o in enumerate(scope)}
    pairs = list(zip(rows, item_points)) if item_points is not None else [(r, None) for r in rows]
    pairs.sort(key=lambda p: _order_key(p[0], order))
    out = [{"id": f"r{i + 1}", "outcome": r["outcome"], "level": r["level"], "count": int(r["count"])}
           for i, (r, _) in enumerate(pairs)]
    if item_points is not None:
        for row, (_, pts) in zip(out, pairs):
            row["item_points"] = [float(p) for p in pts]
    else:
        levels = [row["level"] for row in out for _ in range(row["count"])]
        pts = question_points(levels)
        i = 0
        for row in out:
            row["item_points"] = pts[i:i + row["count"]]
            i += row["count"]
    return out


def normalize(raw: Iterable[Mapping[str, Any]], scope: Sequence[Outcome], n: int,
              mix: Mapping[str, float] = DEFAULT_MIX) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Turn a proposed blueprint (e.g. from the AI) into a valid one with exactly ``n`` questions.

    Out-of-scope outcomes and levels an outcome does not allow are dropped (with a note); the number of questions
    per level is brought to the target of ``mix``; a missing level gets the first unused outcome that allows it.
    Points are computed (``question_points``), never taken from the proposal.
    """
    allowed = {o.id: o for o in scope}
    rows, notes = _merge(raw, allowed)
    available = {lv for o in scope for lv in o.levels}
    targets = level_targets(n, mix, available)
    for level in LEVELS:
        target = targets.get(level, 0)
        mine = [r for r in rows if r["level"] == level]
        if target and not mine:
            used = {r["outcome"] for r in rows}
            pick = next((o for o in scope if level in o.levels and o.id not in used), None) \
                or next((o for o in scope if level in o.levels), None)
            if pick is None:
                continue
            row = {"outcome": pick.id, "level": level, "count": 0}
            rows.append(row)
            mine = [row]
            notes.append(f"Bổ sung {pick.id} ở {level} để đề có đủ ba mức độ.")
        total = sum(r["count"] for r in mine)
        while total > target and mine:
            biggest = max(mine, key=lambda r: r["count"])
            biggest["count"] -= 1
            total -= 1
            if biggest["count"] == 0:
                mine.remove(biggest)
                rows.remove(biggest)
        while total < target and mine:
            smallest = min(mine, key=lambda r: r["count"])
            smallest["count"] += 1
            total += 1
    rows = [r for r in rows if r["count"] > 0]
    return finalize(rows, scope), notes


def validate(rows: Sequence[Mapping[str, Any]], scope: Sequence[Outcome]) -> List[str]:
    """Problems that stop a blueprint from being approved (empty list = valid)."""
    errors: List[str] = []
    allowed = {o.id: o for o in scope}
    if not rows:
        return ["Ma trận chưa có dòng nào."]
    total_q = 0
    quarters = 0
    levels_present = set()
    seen = set()
    for r in rows:
        rid, oid, level = r.get("id"), r.get("outcome"), r.get("level")
        label = f"Dòng {rid} ({oid}, {level})"
        if oid not in allowed:
            errors.append(f"{label}: yêu cầu cần đạt không thuộc phạm vi chương trình đã chọn.")
            continue
        if level not in allowed[oid].levels:
            errors.append(f"{label}: yêu cầu này không đánh giá ở {level}.")
        if (oid, level) in seen:
            errors.append(f"{label}: trùng với một dòng khác.")
        seen.add((oid, level))
        count = r.get("count")
        pts = list(r.get("item_points") or [])
        if not isinstance(count, int) or count < 1:
            errors.append(f"{label}: số câu phải từ 1 trở lên.")
            continue
        if len(pts) != count:
            errors.append(f"{label}: cần ghi điểm cho đủ {count} câu.")
        for p in pts:
            q = _quarters(float(p)) if isinstance(p, (int, float)) else None
            if q is None or q < 1:
                errors.append(f"{label}: điểm mỗi câu phải là bội của 0,25 và ít nhất 0,25.")
                break
            quarters += q
        total_q += count
        levels_present.add(level)
    if errors:
        return errors
    if not MIN_QUESTIONS <= total_q <= MAX_QUESTIONS:
        errors.append(f"Đề phải có từ {MIN_QUESTIONS} đến {MAX_QUESTIONS} câu (hiện có {total_q}).")
    if quarters != QUARTERS:
        errors.append(f"Tổng điểm phải đúng bằng 10 (hiện là {fmt(quarters * STEP)}).")
    available = {lv for o in scope for lv in o.levels}
    for lv in LEVELS:
        if lv in available and lv not in levels_present:
            errors.append(f"Đề chưa có câu nào ở {LEVEL_NAMES[lv]}: cần đủ ba mức để phân hóa.")
    return errors


def fmt(points: float) -> str:
    """Vietnamese number: 1,5 / 0,25 / 10."""
    text = f"{points:.2f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def percent(points: float) -> float:
    return round(points / TOTAL_POINTS * 100, 1)


def question_numbers(rows: Sequence[Mapping[str, Any]]) -> Dict[str, List[int]]:
    """Question numbers of each row: the paper follows the row order of the blueprint."""
    out: Dict[str, List[int]] = {}
    n = 0
    for r in rows:
        out[r["id"]] = list(range(n + 1, n + 1 + int(r["count"])))
        n += int(r["count"])
    return out


def _row_points(r: Mapping[str, Any]) -> float:
    return float(sum(r.get("item_points") or []))


def spec_view(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Bản đặc tả: one line per row (topic, content, outcome, level, questions, points, %, question numbers)."""
    numbers = question_numbers(rows)
    out = []
    for r in rows:
        o = OUTCOMES[r["outcome"]]
        pts = _row_points(r)
        out.append({
            "row": r["id"], "topic": o.topic, "content": o.content, "outcome": o.id, "requirement": o.text,
            "level": r["level"], "level_name": LEVEL_NAMES[r["level"]], "count": r["count"], "points": pts,
            "percent": percent(pts), "questions": numbers[r["id"]],
        })
    return out


def matrix_view(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Ma trận: topic/content × level (questions, points), totals per line and per level, and percentages."""
    numbers = question_numbers(rows)
    lines: "OrderedDict[Tuple[str, str], Dict[str, Any]]" = OrderedDict()
    for r in rows:
        o = OUTCOMES[r["outcome"]]
        key = (o.topic, o.content)
        line = lines.setdefault(key, {
            "topic": o.topic, "content": o.content, "outcomes": [],
            "cells": {lv: {"count": 0, "points": 0.0, "questions": []} for lv in LEVELS},
        })
        if o.id not in line["outcomes"]:
            line["outcomes"].append(o.id)
        cell = line["cells"][r["level"]]
        cell["count"] += r["count"]
        cell["points"] += _row_points(r)
        cell["questions"] += numbers[r["id"]]
    out_lines = []
    for line in lines.values():
        count = sum(c["count"] for c in line["cells"].values())
        pts = sum(c["points"] for c in line["cells"].values())
        out_lines.append({**line, "count": count, "points": pts, "percent": percent(pts)})
    totals = {lv: {"count": sum(r["count"] for r in rows if r["level"] == lv),
                   "points": sum(_row_points(r) for r in rows if r["level"] == lv)} for lv in LEVELS}
    for t in totals.values():
        t["percent"] = percent(t["points"])
    all_pts = sum(_row_points(r) for r in rows)
    return {"lines": out_lines, "totals": totals,
            "total": {"count": sum(r["count"] for r in rows), "points": all_pts, "percent": percent(all_pts)}}


def views(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    return {"matrix": matrix_view(rows), "spec": spec_view(rows)}
