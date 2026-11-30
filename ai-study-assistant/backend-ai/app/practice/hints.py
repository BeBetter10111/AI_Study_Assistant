"""Gợi ý bậc thang: chẩn đoán (tất định) -> LLM diễn đạt -> guard chặn lộ lời giải -> (nếu cần) template.

Bậc 1 "Hướng đi"   — loại vấn đề + khái niệm cần xem lại; không số dòng, không input cụ thể.
Bậc 2 "Vị trí"      — đoạn code đáng nghi + loại test sai + vì sao.
Bậc 3 "Phản ví dụ"  — input nhỏ nhất làm bài sai (tìm bằng cách so với lời giải mẫu) để tự chạy tay.
Bậc 1–2 còn trích dẫn tài liệu người học đã upload nếu có đoạn liên quan (``app.practice.materials``, RAG).

LLM KHÔNG được xem lời giải mẫu (giảm rủi ro lộ). Guard vẫn so gợi ý với lời giải mẫu phòng trường hợp LLM tự
viết ra đúng lời giải. Số bậc đã mở được tính vào reward RL khi đánh giá trình độ (``app.practice.level``).
"""
from __future__ import annotations

import io
import json
import logging
import re
import tokenize
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Set, Tuple

from app.practice.materials import citation_block, prompt_block

logger = logging.getLogger(__name__)

MAX_LEVEL = 3
LEVEL_NAMES = {1: "Hướng đi", 2: "Vị trí", 3: "Phản ví dụ"}
MAX_HINT_CHARS = 900
SHINGLE = 6
MAX_LEAKED_SHINGLES = 1


# ------------------------------------------------------------------------------------------------------------
# Deterministic templates (used when the LLM is disabled, fails, or its hint is rejected by the guard)
# ------------------------------------------------------------------------------------------------------------

_L1 = {
    "syntax": "Đọc kỹ thông báo lỗi cú pháp: thường là thiếu dấu `:`, ngoặc chưa đóng hoặc thụt lề không đều.",
    "index_out_of_range": "Xem lại các chỉ số khi truy cập danh sách/chuỗi: chỉ số hợp lệ là từ 0 đến len - 1. "
                          "Trường hợp danh sách rỗng hoặc chỉ có một phần tử có được xử lý không?",
    "division_by_zero": "Có phép chia hoặc lấy dư nào mà mẫu số có thể bằng 0 với một số đầu vào hợp lệ không?",
    "recursion_depth": "Đệ quy của bạn đi quá sâu. Hãy nghĩ cách chuyển sang vòng lặp, hoặc giảm số tầng gọi.",
    "input_parsing": "Đối chiếu từng dòng đầu vào trong đề với cách bạn đọc: mỗi dòng có bao nhiêu số, "
                     "có dòng nào chứa nhiều giá trị cách nhau bởi dấu cách không?",
    "reads_too_much_input": "Bạn đang gọi input() nhiều lần hơn số dòng thật sự có. Đếm lại số dòng đề bài cho.",
    "missing_key": "Trước khi đọc dict[key], khoá đó đã chắc chắn tồn tại chưa? Hãy nghĩ tới get() hoặc giá trị mặc định.",
    "type_or_name": "Kiểm tra kiểu dữ liệu (chuỗi hay số?) và tên biến/hàm có được định nghĩa trước khi dùng không.",
    "runtime_other": "Chương trình dừng giữa chừng vì một lỗi khi chạy. Hãy chạy thử với ví dụ mẫu trên máy để xem lỗi.",
    "complexity": "Ý tưởng có thể đúng nhưng số phép tính tăng quá nhanh theo kích thước đầu vào. "
                  "Hãy ước lượng độ phức tạp và tìm cách tránh tính lặp lại.",
    "slow_io": "Với đầu vào lớn, gọi input() từng dòng trong vòng lặp khá chậm. Hãy tìm hiểu cách đọc toàn bộ đầu vào một lần.",
    "infinite_loop": "Có vòng lặp nào mà điều kiện dừng có thể không bao giờ xảy ra không? Hoặc bạn đang chờ đọc "
                     "thêm dữ liệu không tồn tại?",
    "memory": "Bạn đang lưu nhiều dữ liệu hơn cần thiết. Có thể chỉ giữ lại phần thật sự dùng tới không?",
    "output_flood": "Chương trình in ra rất nhiều — có lệnh print nằm trong vòng lặp không dừng không?",
    "output_format": "Đáp án gần đúng rồi! Hãy so cách in của bạn với phần Định dạng đầu ra: hoa/thường, số chữ số "
                     "thập phân, số dòng in ra.",
    "logic_basic": "Thử tự tính tay kết quả của ví dụ mẫu theo đúng các bước code của bạn — chỗ nào khác đề yêu cầu?",
    "edge_case": "Bài đúng với trường hợp thông thường. Hãy liệt kê các trường hợp biên: giá trị nhỏ nhất, lớn nhất, "
                 "chỉ có một phần tử, các phần tử bằng nhau...",
    "large_input_logic": "Bài sai khi đầu vào lớn. Có giả định nào chỉ đúng với số nhỏ (ví dụ dùng số thực, "
                         "giới hạn cứng trong code) không?",
    "logic_hidden": "Bài đúng ví dụ mẫu nhưng chưa đúng mọi trường hợp. Hãy tự nghĩ thêm vài bộ test khác ví dụ mẫu.",
}

_L2_TAG_TEXT = {
    "edge": "test biên", "min": "test giá trị nhỏ nhất", "max": "test giá trị lớn nhất", "large": "test lớn",
    "single": "test một phần tử", "empty": "test rỗng", "zero": "test có số 0", "negative": "test có số âm",
    "random": "test ngẫu nhiên", "basic": "test cơ bản", "sample": "ví dụ mẫu", "special": "test đặc biệt",
}


def _tags_text(failed_tags: Dict[str, int]) -> str:
    parts = [f"{count} {_L2_TAG_TEXT.get(tag, 'test ' + tag)}" for tag, count in failed_tags.items()]
    return ", ".join(parts) if parts else "một số test"


def template_hint(diagnosis: Dict, level: int) -> str:
    category = diagnosis.get("category", "logic_hidden")
    if level <= 1:
        return _L1.get(category, _L1["logic_hidden"])
    if level == 2:
        pieces = [f"Bài đang sai ở {_tags_text(diagnosis.get('failed_tags') or {})}."]
        error = diagnosis.get("error")
        if error and error.get("type"):
            where = f" ở dòng {error['line']}" if error.get("line") else ""
            pieces.append(f"Lỗi `{error['type']}`{where}: {error.get('message') or ''}".rstrip(": "))
        lines = diagnosis.get("suspect_lines") or []
        if lines:
            pieces.append("Hãy xem kỹ dòng " + ", ".join(str(x) for x in lines[:3]) + " trong code của bạn.")
        signals = diagnosis.get("signals") or []
        if any(s.startswith("nested_loops") for s in signals):
            pieces.append("Các vòng lặp lồng nhau khiến số phép tính tăng theo bình phương kích thước đầu vào.")
        if "recursion_without_memo" in signals:
            pieces.append("Hàm đệ quy đang tính lại cùng một giá trị nhiều lần.")
        if "pop_front_in_loop" in signals:
            pieces.append("pop(0)/insert(0, ...) trên list tốn O(n) mỗi lần.")
        pieces.append("Điều gì xảy ra với đoạn code đó trong loại test trên?" if lines else
                      "Hãy tự tạo một input nhỏ thuộc loại test trên và chạy tay code của bạn: kết quả có đúng không?")
        return " ".join(pieces)
    ce = diagnosis.get("counterexample")
    if ce:
        return ("Hãy chạy tay code của bạn với phản ví dụ bên dưới và so từng bước với kết quả mong đợi. "
                "Bước nào cho giá trị khác đi?")
    return ("Chưa tìm được phản ví dụ nhỏ tự động cho bài này. Hãy tự tạo một input nhỏ thuộc loại "
            f"{_tags_text(diagnosis.get('failed_tags') or {})} và chạy thử.")


def counterexample_block(diagnosis: Dict) -> str:
    ce = diagnosis.get("counterexample")
    if not ce:
        return ""
    actual = ce.get("actual") or "(không in gì)"
    if ce.get("verdict") == "RE" and ce.get("error"):
        actual = f"(lỗi {ce['error'].get('type')}: {ce['error'].get('message', '')})"
    elif ce.get("verdict") not in (None, "WA"):
        actual = f"({ce['verdict']})"
    return (
        "\n\n**Phản ví dụ nhỏ nhất**\n\nĐầu vào:\n```\n" + ce["input"].rstrip() + "\n```\n"
        "Kết quả đúng:\n```\n" + ce["expected"].rstrip() + "\n```\n"
        "Code của bạn in:\n```\n" + actual.rstrip() + "\n```"
    )


# ------------------------------------------------------------------------------------------------------------
# Guard: reject hints that hand out (part of) the solution
# ------------------------------------------------------------------------------------------------------------

_CODE_LINE = re.compile(r"^\s*(def |class |for |while |if |elif |else:|return |import |from \S+ import|print\()")
_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
_FORBIDDEN = re.compile(r"lời giải mẫu|reference solution|đáp án đầy đủ|code hoàn chỉnh như sau", re.IGNORECASE)


def _code_tokens(text: str) -> List[str]:
    try:
        return [t.string for t in tokenize.generate_tokens(io.StringIO(text).readline)
                if t.type in (tokenize.NAME, tokenize.OP, tokenize.NUMBER, tokenize.STRING)]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return re.findall(r"\w+|[^\w\s]", text)


def _shingles(tokens: List[str], n: int = SHINGLE) -> Set[Tuple[str, ...]]:
    return {tuple(tokens[i:i + n]) for i in range(max(0, len(tokens) - n + 1))}


@dataclass
class GuardResult:
    ok: bool
    reason: str = ""


def guard_hint(hint: str, reference_solution: str, student_code: str) -> GuardResult:
    if not hint.strip():
        return GuardResult(False, "empty")
    if len(hint) > MAX_HINT_CHARS:
        return GuardResult(False, "too_long")
    if _FORBIDDEN.search(hint):
        return GuardResult(False, "mentions_solution")
    for block in _FENCE.findall(hint):
        if len([line for line in block.splitlines() if line.strip()]) > 2:
            return GuardResult(False, "code_block")
    code_like = [line for line in hint.splitlines() if _CODE_LINE.match(line)]
    if len(code_like) > 2:
        return GuardResult(False, "code_lines")
    leaked = _shingles(_code_tokens(hint)) & _shingles(_code_tokens(reference_solution))
    leaked -= _shingles(_code_tokens(student_code))  # quoting the student's own code is fine
    if len(leaked) > MAX_LEAKED_SHINGLES:
        return GuardResult(False, "overlaps_reference")
    return GuardResult(True)


# ------------------------------------------------------------------------------------------------------------
# LLM phrasing
# ------------------------------------------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "Bạn là trợ giảng lập trình Python của một câu lạc bộ sinh viên. Nhiệm vụ: viết MỘT gợi ý giúp học viên TỰ "
    "sửa bài. Quy tắc bắt buộc:\n"
    "- Viết tiếng Việt, tối đa 4 câu, giọng thân thiện.\n"
    "- KHÔNG viết lời giải, KHÔNG viết hàm hay đoạn code hoàn chỉnh. Nếu cần chỉ đúng chỗ, chỉ trích tối đa "
    "một dòng code ngắn trong dấu backtick.\n"
    "- Chỉ dựa trên BẰNG CHỨNG được cung cấp, không bịa thêm test hay lỗi.\n"
    "- Kết thúc bằng một câu hỏi gợi mở để học viên tự suy nghĩ."
)

LEVEL_INSTRUCTIONS = {
    1: "Bậc 1 - Hướng đi: nêu loại vấn đề và khái niệm cần xem lại. KHÔNG nêu số dòng, KHÔNG nêu input cụ thể.",
    2: "Bậc 2 - Vị trí: chỉ ra dòng/đoạn code đáng nghi và loại test đang sai, giải thích vì sao đoạn đó có thể sai.",
    3: "Bậc 3 - Phản ví dụ: hướng dẫn học viên tự chạy tay code của mình trên phản ví dụ đã cho để thấy chỗ sai. "
       "Không cần chép lại phản ví dụ (hệ thống sẽ hiển thị bên dưới).",
}


def evidence_for_level(diagnosis: Dict, level: int) -> Dict:
    evidence = {
        "loai_van_de": diagnosis.get("category"),
        "tom_tat": diagnosis.get("headline"),
        "tin_hieu": diagnosis.get("signals"),
        "so_test_sai_theo_loai": diagnosis.get("failed_tags"),
    }
    if level >= 2:
        evidence["loi_khi_chay"] = diagnosis.get("error")
        evidence["dong_dang_nghi"] = diagnosis.get("suspect_lines")
        evidence["test_sai_dau_tien"] = diagnosis.get("first_failure")
    if level >= 3 and diagnosis.get("counterexample"):
        ce = diagnosis["counterexample"]
        evidence["phan_vi_du"] = {"dau_vao": ce["input"][:400], "ket_qua_dung": ce["expected"][:200],
                                  "code_in_ra": (ce.get("actual") or "")[:200], "verdict": ce.get("verdict")}
    return evidence


def numbered(code: str, max_lines: int = 120) -> str:
    lines = code.splitlines()[:max_lines]
    return "\n".join(f"{i + 1:>3}| {line}" for i, line in enumerate(lines))


def build_prompt(problem_title: str, statement: str, code: str, diagnosis: Dict, level: int,
                 previous_hints: List[str], material: str = "") -> str:
    previous = "\n".join(f"- {h[:300]}" for h in previous_hints) or "(chưa có)"
    material_part = (
        "TÀI LIỆU HỌC CỦA CHÍNH HỌC VIÊN (chỉ dùng nếu thật sự liên quan; khi dùng, gợi ý họ xem lại đoạn [số] "
        f"tương ứng, KHÔNG chép nguyên văn):\n{material}\n\n" if material else ""
    )
    return (
        f"{LEVEL_INSTRUCTIONS[level]}\n\n"
        f"ĐỀ BÀI: {problem_title}\n{statement[:1500]}\n\n"
        f"CODE CỦA HỌC VIÊN (có số dòng):\n{numbered(code)}\n\n"
        f"BẰNG CHỨNG TỪ HỆ THỐNG CHẤM:\n{json.dumps(evidence_for_level(diagnosis, level), ensure_ascii=False)}\n\n"
        f"{material_part}"
        f"CÁC GỢI Ý ĐÃ ĐƯA TRƯỚC ĐÓ (đừng lặp lại):\n{previous}\n\n"
        "Viết gợi ý:"
    )


LLMCall = Callable[[str, str], str]  # (prompt, system_prompt) -> text


@dataclass
class HintResult:
    content: str
    source: str           # "llm" | "template"
    guard_reason: str = ""


def produce_hint(
    *,
    problem_title: str,
    statement: str,
    reference_solution: str,
    code: str,
    diagnosis: Dict,
    level: int,
    previous_hints: List[str],
    llm: Optional[LLMCall],
    materials: Optional[List[Dict]] = None,
) -> HintResult:
    """LLM viết -> guard; bị từ chối thì thử lại MỘT lần với lý do, rồi rơi về template.

    ``materials``: đoạn tài liệu của chính người học (đã lọc độ liên quan) — đưa vào prompt và trích dẫn ở cuối.
    """
    level = max(1, min(MAX_LEVEL, level))
    materials = materials if level <= 2 else []
    tail = counterexample_block(diagnosis) if level == 3 else citation_block(materials or [])
    reason = ""
    if llm is not None:
        prompt = build_prompt(problem_title, statement, code, diagnosis, level, previous_hints,
                              prompt_block(materials) if materials else "")
        for attempt in range(2):
            try:
                text = (llm(prompt, SYSTEM_PROMPT) or "").strip()
            except Exception as exc:  # noqa: BLE001 - fall back to the template
                logger.warning("Hint LLM failed: %s", exc)
                reason = "llm_error"
                break
            verdict = guard_hint(text, reference_solution, code)
            if verdict.ok:
                return HintResult(text + tail, "llm")
            reason = verdict.reason
            logger.info("Hint rejected by guard (%s), attempt %d", reason, attempt + 1)
            prompt += (f"\n\nGợi ý trước bị từ chối vì: {reason}. Viết lại NGẮN HƠN, tuyệt đối không có code, "
                       "không tiết lộ cách giải.")
    return HintResult(template_hint(diagnosis, level) + tail, "template", reason)
