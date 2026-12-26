"""Class statistics of a practice test (pure functions over attempts; the API loads the rows).

Each pupil may take a practice test several times. The class picture uses each pupil's FIRST attempt (what they
knew), and the table also shows their best score (how far practice took them).
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from app.school.curriculum import LEVELS, OUTCOMES

BANDS = (("duoi_5", "Dưới 5", 0.0, 5.0), ("5_7", "5 – dưới 7", 5.0, 7.0), ("7_9", "7 – dưới 9", 7.0, 9.0),
         ("9_10", "9 – 10", 9.0, 10.01))


def _pct(right: float, total: float) -> Optional[float]:
    return round(100 * right / total, 1) if total else None


def per_student(attempts: Sequence[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """{student id: {"first", "best", "count", "first_attempt"}} from attempts (any order)."""
    out: Dict[str, Dict[str, Any]] = {}
    for a in sorted(attempts, key=lambda a: a["submitted_at"]):
        s = out.setdefault(a["student_id"], {"first": a["score"], "best": a["score"], "count": 0,
                                             "first_attempt": a, "last_at": a["submitted_at"]})
        s["best"] = max(s["best"], a["score"])
        s["count"] += 1
        s["last_at"] = a["submitted_at"]
    return out


def exam_stats(items: Sequence[Mapping[str, Any]], roster: Sequence[Mapping[str, Any]],
               attempts: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Summary, score bands, success per question / level / topic (first attempts), and one line per pupil."""
    students = per_student(attempts)
    firsts = [s["first_attempt"] for s in students.values()]
    scores = [a["score"] for a in firsts]
    bands = [{"code": code, "label": label,
              "count": sum(1 for x in scores if lo <= x < hi)} for code, label, lo, hi in BANDS]
    q_right: Dict[int, float] = {}
    q_seen: Dict[int, int] = {}
    level_earned = {lv: 0.0 for lv in LEVELS}
    level_max = {lv: 0.0 for lv in LEVELS}
    topic_earned: Dict[str, float] = {}
    topic_max: Dict[str, float] = {}
    for a in firsts:
        for p in a["per_item"]:
            no = p["no"]
            q_seen[no] = q_seen.get(no, 0) + 1
            q_right[no] = q_right.get(no, 0) + (p["earned"] / p["points"] if p["points"] else 0)
            level_earned[p["level"]] += p["earned"]
            level_max[p["level"]] += p["points"]
            o = OUTCOMES.get(p["outcome"])
            topic = o.topic if o else p["outcome"]
            topic_earned[topic] = topic_earned.get(topic, 0) + p["earned"]
            topic_max[topic] = topic_max.get(topic, 0) + p["points"]
    questions = []
    for it in items:
        no = it["no"]
        questions.append({"no": no, "level": it["level"], "outcome": it["outcome"], "type": it["type"],
                          "question": it.get("question", ""), "success": _pct(q_right.get(no, 0), q_seen.get(no, 0)),
                          "answered": q_seen.get(no, 0)})
    names = {r["id"]: r for r in roster}
    pupils = []
    for r in roster:
        s = students.get(r["id"])
        pupils.append({"id": r["id"], "name": r["name"], "avatar": r.get("avatar"),
                       "first": s["first"] if s else None, "best": s["best"] if s else None,
                       "attempts": s["count"] if s else 0,
                       "last_at": s["last_at"].isoformat() if s and hasattr(s["last_at"], "isoformat") else None})
    pupils.sort(key=lambda p: (p["first"] is None, -(p["first"] or 0), p["name"]))
    return {
        "summary": {
            "class_size": len(roster), "done": sum(1 for sid in students if sid in names),
            "average": round(sum(scores) / len(scores), 2) if scores else None,
            "highest": max(scores) if scores else None, "lowest": min(scores) if scores else None,
            "average_best": round(sum(s["best"] for s in students.values()) / len(students), 2) if students else None,
        },
        "bands": bands,
        "levels": [{"level": lv, "success": _pct(level_earned[lv], level_max[lv])} for lv in LEVELS
                   if level_max[lv]],
        "topics": [{"topic": t, "success": _pct(topic_earned[t], topic_max[t])} for t in topic_max],
        "questions": questions,
        "pupils": pupils,
    }


def class_table(exams: Sequence[Mapping[str, Any]], roster: Sequence[Mapping[str, Any]],
                attempts: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Scores of every pupil on every test (first / best), with each pupil's average of first scores."""
    by_exam: Dict[str, List[Mapping[str, Any]]] = {}
    for a in attempts:
        by_exam.setdefault(a["exam_id"], []).append(a)
    per_exam = {e["id"]: per_student(by_exam.get(e["id"], [])) for e in exams}
    rows = []
    for r in roster:
        cells = []
        firsts = []
        for e in exams:
            s = per_exam[e["id"]].get(r["id"])
            cells.append({"exam_id": e["id"], "first": s["first"] if s else None, "best": s["best"] if s else None})
            if s:
                firsts.append(s["first"])
        rows.append({"id": r["id"], "name": r["name"], "avatar": r.get("avatar"), "cells": cells,
                     "average": round(sum(firsts) / len(firsts), 2) if firsts else None})
    return {"exams": [{"id": e["id"], "title": e["title"]} for e in exams], "rows": rows}


def mastery_table(roster: Sequence[Mapping[str, Any]], topics: Sequence[Tuple[str, str]],
                  by_pupil: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """Pupils × practice topics of Elo mastery (``by_pupil``: pupil id -> topic -> object with percent/answers/level).

    Topics no pupil has enough answers in are left out; each kept topic gets the class's average and how many pupils
    are weak in it, so the teacher sees which topic to reteach.
    """
    kept = [(code, label) for code, label in topics if any(code in by_pupil.get(r["id"], {}) for r in roster)]
    rows = []
    for r in roster:
        mine = by_pupil.get(r["id"], {})
        cells = []
        for code, _ in kept:
            m = mine.get(code)
            cells.append({"topic": code, "percent": m.percent, "answers": m.answers, "level": m.level} if m
                         else {"topic": code, "percent": None, "answers": 0, "level": None})
        rows.append({"id": r["id"], "name": r["name"], "avatar": r.get("avatar"), "cells": cells})
    summary = []
    for i, (code, label) in enumerate(kept):
        known = [row["cells"][i] for row in rows if row["cells"][i]["percent"] is not None]
        summary.append({"topic": code, "label": label, "pupils": len(known),
                        "average": round(sum(c["percent"] for c in known) / len(known)) if known else None,
                        "weak": sum(c["level"] == "weak" for c in known)})
    return {"topics": summary, "rows": rows}


# --- semester ranking (admin "Xếp hạng", teacher's term filter) -----------------------------------------------------
SEMESTER_TERMS = {1: ("giua_hk1", "cuoi_hk1"), 2: ("giua_hk2", "cuoi_hk2")}


def pupil_averages(exams: Sequence[Mapping[str, Any]], attempts: Sequence[Mapping[str, Any]]) -> Dict[str, Dict]:
    """{pupil id: {"average", "taken"}}: mean FIRST score over the given exams the pupil took (at least one)."""
    by_exam: Dict[str, List[Mapping[str, Any]]] = {}
    for a in attempts:
        by_exam.setdefault(a["exam_id"], []).append(a)
    firsts: Dict[str, List[float]] = {}
    for e in exams:
        for pupil, s in per_student(by_exam.get(e["id"], [])).items():
            firsts.setdefault(pupil, []).append(s["first"])
    return {p: {"average": round(sum(v) / len(v), 2), "taken": len(v)} for p, v in firsts.items()}


def top_ranked(entries: Sequence[Mapping[str, Any]], top: int) -> List[Dict[str, Any]]:
    """Best ``average`` first with competition ranks (1, 2, 2, 4); everyone tied with place ``top`` is kept."""
    ordered = sorted(entries, key=lambda e: (-e["average"], -e["taken"], e["name"]))
    out: List[Dict[str, Any]] = []
    for i, e in enumerate(ordered):
        rank = out[-1]["rank"] if out and out[-1]["average"] == e["average"] else i + 1
        if rank > top:
            break
        out.append({**e, "rank": rank})
    return out


def semester_ranking(classes: Sequence[Mapping[str, Any]], exams: Sequence[Mapping[str, Any]],
                     pupils: Sequence[Mapping[str, Any]], attempts: Sequence[Mapping[str, Any]],
                     top: int = 3) -> Dict[str, Any]:
    """Top ``top`` pupils of every class and of all the given classes together.

    ``classes``: {id, name}; ``exams``: {id, class_id} already limited to the semester (published or closed);
    ``pupils``: {id, name, avatar, class_id}; ``attempts``: attempt dicts of those exams. A pupil's score is the mean
    of their first scores over their class's exams they took; pupils who took none are not ranked.
    """
    by_class_exams: Dict[str, List[Mapping[str, Any]]] = {}
    for e in exams:
        by_class_exams.setdefault(e["class_id"], []).append(e)
    names = {c["id"]: c["name"] for c in classes}
    entries_by_class: Dict[str, List[Dict[str, Any]]] = {}
    for cid, class_exams in by_class_exams.items():
        ids = {e["id"] for e in class_exams}
        averages = pupil_averages(class_exams, [a for a in attempts if a["exam_id"] in ids])
        for p in pupils:
            if p["class_id"] == cid and p["id"] in averages:
                entries_by_class.setdefault(cid, []).append({
                    "id": p["id"], "name": p["name"], "avatar": p.get("avatar"), "class_id": cid,
                    "class_name": names.get(cid, ""), **averages[p["id"]], "assigned": len(class_exams)})
    every = [e for v in entries_by_class.values() for e in v]
    return {
        "overall": top_ranked(every, top),
        "classes": [{"id": c["id"], "name": c["name"], "assigned": len(by_class_exams.get(c["id"], [])),
                     "ranked": len(entries_by_class.get(c["id"], [])),
                     "top": top_ranked(entries_by_class.get(c["id"], []), top)} for c in classes],
    }
