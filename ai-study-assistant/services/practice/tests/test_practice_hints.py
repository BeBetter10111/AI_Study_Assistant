"""Laddered hints: the guard blocks solution leaks; if the LLM fails or is blocked we fall back to the template."""
from app.practice.hints import counterexample_block, guard_hint, produce_hint, template_hint

REFERENCE = (
    "import sys\n"
    "data = sys.stdin.buffer.read().split()\n"
    "n = int(data[0])\n"
    "best = cur = int(data[1])\n"
    "for x in map(int, data[2:n + 1]):\n"
    "    cur = max(x, cur + x)\n"
    "    best = max(best, cur)\n"
    "print(best)\n"
)
STUDENT = "n = int(input())\na = list(map(int, input().split()))\nprint(max(0, sum(a)))\n"
DIAG = {
    "category": "edge_case", "headline": "Sai ở test biên", "signals": [], "failed_tags": {"negative": 2},
    "error": None, "suspect_lines": [3], "first_failure": {"idx": 4, "verdict": "WA", "tag": "negative"},
    "counterexample": {"input": "1\n-5\n", "expected": "-5\n", "actual": "0\n", "verdict": "WA", "error": None},
}


def test_guard_accepts_plain_language_hint():
    hint = "Khi mọi phần tử đều âm, đoạn con tốt nhất vẫn phải khác rỗng. Dòng 3 có xử lý trường hợp đó không?"
    assert guard_hint(hint, REFERENCE, STUDENT).ok


def test_guard_rejects_code_block_and_code_lines():
    block = "Thử thế này:\n```python\nbest = cur = a[0]\nfor x in a[1:]:\n    cur = max(x, cur + x)\n```"
    assert guard_hint(block, REFERENCE, STUDENT).reason == "code_block"
    lines = "for x in a:\nif x > 0:\nreturn x\nprint(x)"
    assert guard_hint(lines, REFERENCE, STUDENT).reason == "code_lines"


def test_guard_rejects_reference_overlap_but_allows_quoting_student_code():
    leak = "Gợi ý: hãy cập nhật `cur = max(x, cur + x)` rồi `best = max(best, cur)` sau mỗi phần tử."
    assert guard_hint(leak, REFERENCE, STUDENT).reason == "overlaps_reference"
    quote = "Dòng `print(max(0, sum(a)))` luôn in ít nhất 0 — điều đó có đúng khi mọi số đều âm?"
    assert guard_hint(quote, REFERENCE, STUDENT).ok


def test_guard_rejects_mentions_and_length():
    assert guard_hint("Xem lời giải mẫu nhé", REFERENCE, STUDENT).reason == "mentions_solution"
    assert guard_hint("a" * 2000, REFERENCE, STUDENT).reason == "too_long"
    assert guard_hint("   ", REFERENCE, STUDENT).reason == "empty"


def test_templates_by_level():
    assert "edge cases" in template_hint(DIAG, 1)
    l2 = template_hint(DIAG, 2)
    assert "line(s) 3" in l2 and "test with negatives" in l2
    assert "counterexample" in template_hint(DIAG, 3)
    block = counterexample_block(DIAG)
    assert "-5" in block and "Your code printed" in block


def _common(llm, level=1):
    return produce_hint(problem_title="Đoạn con", statement="...", reference_solution=REFERENCE, code=STUDENT,
                        diagnosis=DIAG, level=level, previous_hints=[], llm=llm)


def test_produce_hint_uses_llm_when_guard_passes():
    result = _common(lambda prompt, system: "Nếu mọi số đều âm thì sao? Hãy thử tự tính tay.")
    assert result.source == "llm"
    assert "đều âm" in result.content


def test_produce_hint_retries_then_falls_back_to_template():
    calls = []

    def leaky(prompt, system):
        calls.append(prompt)
        return "```\nbest = cur = a[0]\nfor x in a[1:]:\n    cur = max(x, cur + x)\n```"

    result = _common(leaky)
    assert len(calls) == 2 and "rejected" in calls[1]
    assert result.source == "template" and result.guard_reason == "code_block"


def test_produce_hint_falls_back_when_llm_errors_or_absent():
    def broken(prompt, system):
        raise RuntimeError("ollama down")

    assert _common(broken).source == "template"
    assert _common(None).source == "template"


def test_level3_appends_counterexample_and_prompt_has_evidence():
    seen = {}

    def capture(prompt, system):
        seen["prompt"] = prompt
        return "Chạy tay với đầu vào bên dưới: biến tổng của bạn bắt đầu từ đâu?"

    result = _common(capture, level=3)
    assert "phan_vi_du" in seen["prompt"]
    assert REFERENCE not in seen["prompt"]  # the LLM never sees the reference solution
    assert result.content.endswith("```") and "Smallest counterexample" in result.content


MATERIAL = [{"document_id": "d", "filename": "giao-trinh.pdf", "page_number": 7, "slide_number": None,
             "section_title": "Quy hoạch động", "snippet": "Đoạn con phải khác rỗng...", "similarity": 0.7}]


def test_course_material_goes_into_prompt_and_is_cited_for_levels_1_2():
    seen = {}

    def capture(prompt, system):
        seen["prompt"] = prompt
        return "Xem lại phần quy hoạch động trong giáo trình: đoạn con có được rỗng không?"

    result = produce_hint(problem_title="Đoạn con", statement="...", reference_solution=REFERENCE, code=STUDENT,
                          diagnosis=DIAG, level=1, previous_hints=[], llm=capture, materials=MATERIAL)
    assert "THE LEARNER'S OWN STUDY MATERIAL" in seen["prompt"] and "giao-trinh.pdf, page 7" in seen["prompt"]
    assert result.content.endswith("Đoạn con phải khác rỗng...")
    assert "*giao-trinh.pdf, page 7, “Quy hoạch động”*" in result.content

    level3 = produce_hint(problem_title="Đoạn con", statement="...", reference_solution=REFERENCE, code=STUDENT,
                          diagnosis=DIAG, level=3, previous_hints=[], llm=None, materials=MATERIAL)
    assert "giao-trinh.pdf" not in level3.content and "Smallest counterexample" in level3.content


def test_material_query_combines_topics_and_mistake_concept():
    from app.practice.materials import build_query

    q = build_query("Chuỗi ngày lãi nhất", "mang,quy-hoach-dong", {"category": "complexity"})
    assert "quy hoach dong" in q and "độ phức tạp" in q and "Chuỗi ngày lãi nhất" in q
