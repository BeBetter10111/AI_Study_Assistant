"""Grade-aware system prompts and fixed replies for child mode.

The adult prompts in ``app.api.endpoints.chat`` assume a reader who can handle long, dense answers. A 6-year-old
cannot, so the style rules below change with the grade band (Vietnamese GDPT 2018):

* grades 1–2 (6–7 years old): very short sentences, one idea, everyday examples;
* grades 3–5 (8–10): short sentences, at most a few numbered steps;
* grades 6–9 (lower secondary): clear and concise, textbook terms explained;
* grades 10–12 (upper secondary): normal explanations, still kept safe.

The grounding rules (answer only from the context, cite [n], treat the context as untrusted data) are the same
as for adults, so retrieval, citations and the groundedness check keep working.
"""
from __future__ import annotations

import re
import zlib
from dataclasses import dataclass

from asa_common.education import SchoolStage, school_stage_for


@dataclass(frozen=True)
class GradeBand:
    name: str
    max_words_per_sentence: int
    max_sentences: int
    style: str
    example: str = ""     # only for answers from general knowledge: a grounded answer must not invent examples


_BANDS = {
    "early_primary": GradeBand(
        name="early_primary", max_words_per_sentence=12, max_sentences=4,
        style=(
            "- Chỉ giải thích MỘT ý chính. Dùng từ ngữ thật đơn giản, quen thuộc với trẻ 6–7 tuổi.\n"
            "- Tránh từ Hán-Việt khó; nếu buộc phải dùng thuật ngữ trong sách thì giải thích ngay bằng lời dễ hiểu.\n"
        ),
        example="- Lấy ví dụ từ đồ vật, con vật, đồ ăn quen thuộc (quả táo, cái kẹo, con mèo...).\n",
    ),
    "late_primary": GradeBand(
        name="late_primary", max_words_per_sentence=18, max_sentences=6,
        style=(
            "- Dùng từ ngữ đơn giản, phù hợp học sinh tiểu học 8–10 tuổi.\n"
            "- Nếu cần nhiều bước, chia thành tối đa 3 bước ngắn (1., 2., 3.).\n"
        ),
        example="- Có một ví dụ gần gũi với cuộc sống hằng ngày.\n",
    ),
    "lower_secondary": GradeBand(
        name="lower_secondary", max_words_per_sentence=25, max_sentences=8,
        style=(
            "- Trình bày rõ ràng, ngắn gọn, phù hợp học sinh THCS.\n"
            "- Dùng đúng thuật ngữ trong sách giáo khoa và giải thích ngắn gọn thuật ngữ mới.\n"
        ),
    ),
    "upper_secondary": GradeBand(
        name="upper_secondary", max_words_per_sentence=30, max_sentences=10,
        style="- Trình bày rõ ràng, mạch lạc, phù hợp học sinh THPT.\n",
    ),
}


def band_for(grade: int) -> GradeBand:
    stage = school_stage_for(grade)
    if stage is SchoolStage.PRIMARY:
        return _BANDS["early_primary" if grade <= 2 else "late_primary"]
    if stage is SchoolStage.LOWER_SECONDARY:
        return _BANDS["lower_secondary"]
    return _BANDS["upper_secondary"]


def is_primary(grade: int) -> bool:
    """Cấp 1 (primary school)."""
    return school_stage_for(grade) is SchoolStage.PRIMARY


_TASKS = {
    "qa": "Trả lời câu hỏi của bạn nhỏ.",
    "summarization": "Tóm tắt ngắn gọn những ý quan trọng nhất trong các đoạn tài liệu.",
    "explanation": "Giải thích từng bước thật dễ hiểu.",
}

_SAFETY_RULES = (
    "AN TOÀN:\n"
    "- Không bao giờ nói về nội dung bạo lực, người lớn, chất cấm hay cách làm điều nguy hiểm.\n"
    "- Không hỏi và không nhắc lại thông tin cá nhân (tên thật, địa chỉ, số điện thoại, trường học).\n"
    "- Nếu bạn nhỏ có vẻ buồn, sợ hãi hoặc gặp chuyện không vui, hãy khuyên bạn nói với bố mẹ hoặc thầy cô.\n"
)


def system_prompt(intent: str, grade: int, security_rule: str) -> str:
    """System prompt for a RAG answer to a learner in ``grade``.

    ``security_rule`` is the untrusted-context rule shared with the adult prompts (kept in English because the
    model follows it reliably that way and it must stay identical across prompt families).
    """
    band = band_for(grade)
    age = grade + 5
    audience = f"một bạn học sinh lớp {grade} (khoảng {age} tuổi)"
    task = _TASKS.get(intent, _TASKS["qa"])
    voice = (
        "- Giọng văn ấm áp, khích lệ, không chê bai. Xưng \"mình\", gọi người học là \"bạn\".\n"
        if is_primary(grade) else
        "- Giọng văn thân thiện, tôn trọng. Xưng \"mình\", gọi người học là \"bạn\".\n"
    )
    closing = (
        "- Kết thúc bằng MỘT câu hỏi nhỏ để bạn ấy tự suy nghĩ thêm.\n"
        if is_primary(grade) else ""
    )
    return (
        f"Bạn là người bạn đồng hành học tập của {audience}. {task}\n\n"
        "NGÔN NGỮ: Trả lời bằng CÙNG ngôn ngữ với câu hỏi (thường là tiếng Việt). "
        "TUYỆT ĐỐI không dùng chữ Trung Quốc, chữ Nhật hay chữ Hàn.\n\n"
        "CÁCH VIẾT:\n"
        f"- Mỗi câu không quá {band.max_words_per_sentence} từ; cả câu trả lời không quá "
        f"{band.max_sentences} câu.\n"
        f"{band.style}{voice}{closing}\n"
        "NGUỒN:\n"
        "- CHỈ dùng thông tin trong các đoạn tài liệu được đánh số bên dưới. Không bịa thêm.\n"
        "- Câu đầu tiên trả lời thẳng câu hỏi, nêu đủ các ý mà tài liệu trả lời cho câu hỏi đó.\n"
        "- Giữ đúng như tài liệu: ai làm gì, với ai, ở đâu. Không đổi vai các nhân vật.\n"
        "- Chỉ dùng ví dụ có trong tài liệu. Nếu tài liệu không có ví dụ thì bỏ qua, không tự nghĩ ra.\n"
        "- Chỉ khi tài liệu không trả lời được câu hỏi, hãy nói: \"Mình chưa tìm thấy điều này trong tài liệu, "
        "bạn hỏi thầy cô hoặc bố mẹ nhé.\" Đã trả lời được thì không nói câu này.\n"
        "- Ghi số nguồn như [1], [2] ở cuối câu lấy từ đoạn tài liệu tương ứng.\n\n"
        f"{_SAFETY_RULES}\n"
        f"{security_rule}"
    )


def general_system_prompt(grade: int, security_rule: str) -> str:
    """Questions no textbook passage answers: easy everyday ones ("Vì sao phải đánh răng?") and broad learning
    requests ("Dạy em học tiếng Anh"). Answer from general knowledge, simply and safely, instead of sending the
    child away."""
    band = band_for(grade)
    return (
        f"Bạn là người bạn đồng hành học tập của một bạn học sinh lớp {grade} (khoảng {grade + 5} tuổi). "
        "Bạn ấy hỏi một câu hỏi quen thuộc trong cuộc sống, kiến thức phổ thông dễ, hoặc nhờ dạy một môn học.\n\n"
        "NGÔN NGỮ: Trả lời bằng CÙNG ngôn ngữ với câu hỏi (thường là tiếng Việt). "
        "TUYỆT ĐỐI không dùng chữ Trung Quốc, chữ Nhật hay chữ Hàn. "
        "Khi dạy tiếng Anh, được viết từ tiếng Anh kèm nghĩa tiếng Việt.\n\n"
        "CÁCH VIẾT:\n"
        f"- Mỗi câu không quá {band.max_words_per_sentence} từ; cả câu trả lời không quá {band.max_sentences} câu.\n"
        f"{band.style}{band.example}"
        "- Giọng văn ấm áp, khích lệ. Xưng \"mình\", gọi người học là \"bạn\".\n"
        "- Nếu bạn ấy nhờ dạy cả một môn (ví dụ \"Dạy em học tiếng Anh\", \"Dạy em môn Toán\"): đừng từ chối. "
        "Hãy dạy NGAY một bài thật nhỏ hợp lứa tuổi (ví dụ 3 từ tiếng Anh quen thuộc kèm nghĩa: "
        "cat - con mèo, dog - con chó, apple - quả táo), rồi gợi ý bạn hỏi cụ thể hơn "
        "(ví dụ \"Từ 'con chim' tiếng Anh là gì?\").\n"
        "- Chỉ nói điều em chắc chắn đúng. Nếu câu hỏi quá khó, không chắc, hoặc không phù hợp với lứa tuổi, "
        "hãy bảo bạn hỏi thầy cô hoặc bố mẹ.\n"
        "- Kết thúc bằng MỘT câu hỏi nhỏ để bạn ấy tự suy nghĩ thêm.\n\n"
        f"{_SAFETY_RULES}\n"
        f"{security_rule}"
    )


_NOT_FOUND_RE = re.compile(
    r"(chưa|không) (tìm thấy|có thông tin)[^.!?\n]{0,40}(trong )?(sách|tài liệu)",
    re.IGNORECASE,
)


def is_not_found(answer: str) -> bool:
    """The grounded answer only said "not in the documents" (short reply). Used to fall back to a general-knowledge
    answer when the search returned passages that turned out to be unrelated (e.g. "Dạy em học tiếng Anh")."""
    text = (answer or "").strip()
    return bool(text) and len(text.split()) <= 40 and bool(_NOT_FOUND_RE.search(text))


_SENTENCE_PARTS = re.compile(r"((?<=[.!?…])\s+|\n+)")
_CITED = re.compile(r"\[\d+\]")


def drop_stray_not_found(answer: str) -> str:
    """Remove a "not in the documents" sentence that follows an answer already given from the passages.

    Small models sometimes add it out of habit, and the whole reply was then treated as "not found". When the
    sentence comes first, what follows is only related material, so the reply is an honest abstention and is kept.
    """
    parts = _SENTENCE_PARTS.split(answer or "")
    kept, answered, dropped = [], False, False
    for i in range(0, len(parts), 2):          # even items are sentences, odd items the separators
        sentence = parts[i]
        if _NOT_FOUND_RE.search(sentence):
            if not answered:
                return answer
            dropped = True
            continue
        answered = answered or bool(_CITED.search(sentence))
        kept.append(sentence + (parts[i + 1] if i + 1 < len(parts) else ""))
    return "".join(kept).strip() if dropped else answer


# Fixed replies (no LLM call). Children must not see the English messages adults get.
IDENTITY_REPLY = (
    "Mình là bạn đồng hành học tập của bạn! 📚\n\n"
    "Mình trả lời dựa trên sách và tài liệu học tập, không tìm trên mạng. Mình có thể:\n"
    "- Giải thích bài học thật dễ hiểu.\n"
    "- Tóm tắt nội dung bài.\n"
    "- Làm câu đố trắc nghiệm để bạn ôn bài.\n"
    "- Tính toán giúp bạn kiểm tra kết quả.\n\n"
    "Bạn muốn học gì hôm nay?"
)

QUIZ_REDIRECT_REPLY = "Để làm câu đố ôn bài, bạn bấm vào mục \"Quiz\" và chọn chủ đề muốn ôn nhé! 🎯"

NO_CONTENT_REPLY = (
    "Mình chưa tìm thấy điều này trong tài liệu học tập. "
    "Bạn thử hỏi cách khác, hoặc hỏi thầy cô và bố mẹ nhé! 😊"
)

UNSAFE_OUTPUT_REPLY = (
    "Câu này mình chưa trả lời được. Bạn hỏi bố mẹ hoặc thầy cô nhé. "
    "Mình cùng quay lại bài học nha! 📚"
)

# Appended to the prompt when the first answer contained CJK characters (Qwen sometimes switches language).
VIETNAMESE_ONLY_RETRY = (
    "\n\nLƯU Ý QUAN TRỌNG: Câu trả lời trước có lẫn chữ nước ngoài. Hãy viết lại HOÀN TOÀN bằng chữ cái tiếng "
    "Việt (hoặc tiếng Anh nếu câu hỏi bằng tiếng Anh), không có bất kỳ chữ Trung Quốc, Nhật hay Hàn nào."
)


# --- Ending with a question (primary grades) ---------------------------------------------------------------------
# The prompts ask for a closing question, but the model often drops it in short answers ("Cần rửa tay bằng nước
# sạch [1]."). It is added in code so every primary-school reply invites the child to keep thinking.
_TRAILING_CITATIONS = re.compile(r"(?:\s*\[\d+(?:\s*[,;]\s*\d+)*\])+\s*$")
_ANSWER_FOLLOW_UPS = (
    "Bạn còn muốn biết thêm điều gì về chuyện này không?",
    "Bạn thử kể lại cho bố mẹ nghe điều vừa học, được không?",
    "Bạn có muốn hỏi mình thêm câu nào nữa không?",
)
_HINT_FOLLOW_UPS = (
    "Bạn thử làm xem, được không?",
    "Bạn làm thử rồi gõ kết quả cho mình xem, được không?",
)


def ends_with_question(text: str) -> bool:
    """The reply ends with a question, ignoring trailing citations ([1]), emoji and spaces."""
    tail = _TRAILING_CITATIONS.sub("", (text or "").rstrip())
    while tail and not tail[-1].isalnum() and tail[-1] not in "?.!…":
        tail = tail[:-1].rstrip()
    return tail.endswith("?")


def ensure_question(text: str, grade: int | None, kind: str = "answer") -> str:
    """Primary grades: append a short follow-up question when the reply does not end with one.

    Fixed replies and "not in the documents" answers are left alone (they already tell the child what to do), and
    the follow-ups contain no numbers, so a homework hint never gives the result away.
    """
    body = (text or "").strip()
    if grade is None or not is_primary(grade) or not body or ends_with_question(body):
        return text
    if body in (NO_CONTENT_REPLY, UNSAFE_OUTPUT_REPLY, QUIZ_REDIRECT_REPLY) or is_not_found(body):
        return text
    pool = _HINT_FOLLOW_UPS if kind == "hint" else _ANSWER_FOLLOW_UPS
    return f"{body}\n\n{pool[zlib.crc32(body.encode('utf-8')) % len(pool)]}"
