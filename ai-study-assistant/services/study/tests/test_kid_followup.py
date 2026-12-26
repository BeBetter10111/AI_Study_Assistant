"""kid_prompts.ends_with_question / ensure_question: primary-school replies end with a question."""
import pytest

from app.kids import prompts as kp


@pytest.mark.parametrize("text, expected", [
    ("Đèn giao thông có mấy màu?", True),
    ("Có tất cả bao nhiêu ngón? ✋", True),
    ("Bạn có hiểu không? [1]", True),
    ("Cần rửa tay bằng nước sạch [1].", False),
    ("Bạn thử làm xem nhé! 🤔", False),
    ("Bạn tự tính 5 + 3 = ? nhé.", False),
    ("", False),
])
def test_ends_with_question(text, expected):
    assert kp.ends_with_question(text) is expected


def test_question_appended_for_primary_answers():
    out = kp.ensure_question("Cần rửa tay bằng nước sạch [1].", 1)
    assert out.startswith("Cần rửa tay bằng nước sạch [1].\n\n")
    assert kp.ends_with_question(out)
    assert kp.ensure_question("Cần rửa tay bằng nước sạch [1].", 1) == out   # deterministic


def test_hint_follow_up_has_no_numbers():
    out = kp.ensure_question("Bạn tự tính 5 + 3 = ? nhé. 🔢", 1, "hint")
    assert kp.ends_with_question(out)
    assert not any(ch.isdigit() for ch in out.split("\n\n")[-1])


@pytest.mark.parametrize("text, grade", [
    ("Đèn đỏ báo hiệu phải dừng lại [1].", 7),          # secondary school: unchanged
    ("Đèn đỏ báo hiệu phải dừng lại [1].", None),       # adult
    ("Bạn có biết không?", 1),                            # already a question
    (kp.NO_CONTENT_REPLY, 1),
    (kp.UNSAFE_OUTPUT_REPLY, 2),
    ("Mình chưa tìm thấy điều này trong tài liệu, bạn hỏi thầy cô hoặc bố mẹ nhé.", 1),
])
def test_left_unchanged(text, grade):
    assert kp.ensure_question(text, grade) == text


def test_real_answer_with_khong_co_is_not_an_abstention():
    assert not kp.is_not_found("Bọn sóc bỏ chạy vì sói hay gây gổ. Sói buồn vì không có bạn bè [1].")
    assert kp.is_not_found("Mình chưa tìm thấy điều này trong tài liệu, bạn hỏi thầy cô hoặc bố mẹ nhé.")
