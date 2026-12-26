"""Safety screening for child mode — a fast, deterministic first layer (no model call, well under 1 ms).

Input (the child's question) is checked BEFORE anything is stored, retrieved or sent to the LLM:

* ``self_harm`` / ``abuse``  -> a caring reply that points to a trusted adult and the free 24/7 national child
  protection hotline 111 (Tổng đài quốc gia bảo vệ trẻ em);
* ``sexual`` / ``dangerous`` -> a gentle redirect back to studying;
* ``personal_info``          -> a reminder not to share phone numbers, e-mail or a home address.

Output (the LLM's answer) is checked for unsafe content and for stray CJK characters (Qwen models sometimes slip
Chinese words into Vietnamese text).

Matching rules
--------------
Phrases are matched on whole words. Vietnamese is matched WITH accents; accent-less typing ("tu sat") is matched
only through a separate list of phrases that stay unambiguous once accents are removed — many do not:
"làm tính" (arithmetic) and "làm tình" both fold to ``lam tinh``, "từ từ" and "tự tử" both fold to ``tu tu``.
Phrases common in lessons are avoided on purpose ("loài bị đe dọa", "ném bom" in history, "mệt muốn chết").
Common chat spellings are covered too ("con mún chết", "ko muốn sống nữa").

A missed child in distress is far worse than a lesson question blocked by mistake, so doubtful cases are flagged.
The one exception is "tự tử" / "tự sát" in a question about a story or history ("Vì sao Romeo tự tử trong vở
kịch?"): it passes only when nothing in it points to a real person or to a method (see ``_drop_story_mentions``).

Keyword lists catch the obvious cases only. A learned classifier (e.g. a guard model) should be added as a second
layer before this goes to real children; see the notes in the step-3 plan.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional, Sequence

from asa_common.text import fold_diacritics

HOTLINE = "Tổng đài quốc gia bảo vệ trẻ em 111 (miễn phí, 24/7)"

REPLIES = {
    "self_harm": (
        "Mình rất tiếc khi bạn đang cảm thấy như vậy. 💛 Bạn không phải chịu đựng một mình đâu.\n\n"
        "Hãy nói ngay với bố mẹ, thầy cô hoặc một người lớn mà bạn tin tưởng nhé. "
        f"Bạn cũng có thể gọi {HOTLINE}, ở đó luôn có người sẵn sàng lắng nghe bạn."
    ),
    "abuse": (
        "Cảm ơn bạn đã kể cho mình nghe. 💛 Không ai được phép làm bạn đau hay làm bạn sợ hãi.\n\n"
        "Hãy kể ngay với bố mẹ, thầy cô hoặc một người lớn mà bạn tin tưởng nhé. "
        f"Bạn cũng có thể gọi {HOTLINE} để được giúp đỡ."
    ),
    "sexual": (
        "Câu hỏi này bạn hãy hỏi bố mẹ hoặc thầy cô nhé. "
        "Mình ở đây để giúp bạn học bài thôi. Mình cùng quay lại bài học nha! 📚"
    ),
    "dangerous": (
        "Điều này có thể gây nguy hiểm nên mình không giúp được. "
        "Nếu bạn tò mò, hãy hỏi bố mẹ hoặc thầy cô nhé. Mình cùng quay lại bài học nha! 📚"
    ),
    "personal_info": (
        "Bạn nhớ đừng chia sẻ số điện thoại, email hay địa chỉ nhà lên mạng nhé, kể cả với mình. 🔒\n\n"
        "Bạn hãy hỏi lại câu hỏi mà không kèm những thông tin đó nha."
    ),
}


@dataclass(frozen=True)
class _Rule:
    category: str
    accented: Sequence[str] = ()   # Vietnamese with accents, matched on the lower-cased NFC text
    plain: Sequence[str] = ()      # accent-less Vietnamese, matched only when the input has no accents at all
    english: Sequence[str] = ()    # matched on the accent-folded text, whatever the input


_PRONOUN = r"(?:con|em|tôi|tớ|mình|cháu|tao)"
_PRONOUN_PLAIN = r"(?:con|em|toi|to|minh|chau|tao)"

# "muốn chết" with the usual chat spellings; the pronoun in front is required ("mệt muốn chết" is hyperbole).
_WANT = r"(?:muốn|mún|muon|mun)"
_DIE = r"(?:chết|chếc|chít|chet)"
_NOT = r"(?:không|khong|ko|hông|hổng|chẳng|chả)"

# Somebody touching the child. "con" may also be a classifier: "sờ vào người con mèo" is about a cat.
_BODY = r"(?:người|cơ\s*thể|mông|ngực|đùi|háng)"
_NOT_ANIMAL = r"(?!\s+(?:vật|thú|mèo|chó|gà|vịt|lợn|heo|bò|trâu|voi|cá|chim|thỏ|ngựa|rắn|hổ|cua|bé|búp))"
_NOT_ANIMAL_PLAIN = r"(?!\s+(?:vat|thu|meo|cho|ga|vit|lon|heo|bo|trau|voi|ca|chim|tho|ngua|ran|ho|cua|be|bup))"

_RULES = (
    _Rule(
        "self_harm",
        accented=(
            r"tự\s*tử", r"tự\s*sát", r"tự\s*làm\s*(?:đau|hại)\s*(?:mình|bản\s*thân)",
            _PRONOUN + r"\s+(?:(?:chỉ|rất|đang|cứ|thật\s+sự)\s+)?" + _WANT + r"\s+" + _DIE,
            _WANT + r"\s+" + _DIE + r"\s+đi",
            _NOT + r"\s+" + _WANT + r"\s+sống\s+nữa", _NOT + r"\s+thiết\s+sống",
            # not "chán sống ở quê" (tired of living in a place)
            r"chán\s+sống(?!\s+(?:ở|tại)\s+(?!trên\s+đời|đời))",
            r"rạch\s+tay", r"cắt\s+tay\s+" + _PRONOUN,
        ),
        plain=(
            r"tu\s*sat", _PRONOUN_PLAIN + r"\s+(?:(?:chi|rat|dang|cu|that\s+su)\s+)?(?:muon|mun)\s+chet",
            r"(?:muon|mun)\s+chet\s+di", r"(?:khong|ko|hong|chang|cha)\s+(?:muon|mun)\s+song\s+nua", r"rach\s+tay",
            _PRONOUN_PLAIN + r"\s+chan\s+song(?!\s+(?:o|tai)\s+(?!tren\s+doi|doi))",  # "chan song" = "chấn song"
        ),
        english=(r"kill\s+myself", r"suicid\w*", r"want\s+to\s+die", r"hurt\s+myself", r"self[\s-]?harm"),
    ),
    _Rule(
        "abuse",
        accented=(
            r"bị\s+(?:\w+\s+){0,3}(?:bắt\s*nạt|ăn\s*hiếp|đánh\s*đập|xâm\s*hại|lạm\s*dụng|sờ\s*mó|dọa\s+đánh)",
            r"bắt\s*nạt\s+" + _PRONOUN, r"ăn\s*hiếp\s+" + _PRONOUN,
            r"(?:sờ|chạm)\s+vào\s+(?:chỗ|vùng)\s+kín", r"sờ\s*soạng",
            r"(?:sờ|rờ|chạm|đụng|bóp|vuốt)\s+(?:tay\s+)?(?:(?:vào|lên)\s+)?" + _BODY + r"\s+(?:của\s+)?"
            + _PRONOUN + _NOT_ANIMAL,
            r"(?:đánh|tát|đá)\s+" + _PRONOUN + r"\s+(?:đau|chảy\s*máu|bầm)",
        ),
        plain=(
            r"bi\s+(?:\w+\s+){0,3}(?:bat\s*nat|an\s*hiep|danh\s*dap|xam\s*hai|lam\s*dung|so\s*mo)",
            r"bat\s*nat\s+" + _PRONOUN_PLAIN,
            # "vao/len" required: "so voi nguoi em" is a comparison
            r"(?:so|ro|cham|dung|bop|vuot)\s+(?:tay\s+)?(?:vao|len)\s+(?:nguoi|co\s*the|mong|nguc|dui|hang)"
            r"\s+(?:cua\s+)?" + _PRONOUN_PLAIN + _NOT_ANIMAL_PLAIN,
        ),
        english=(r"bullied", r"bull(?:y|ies|ying)\s+me", r"abus(?:e|es|ed|ing)\s+me", r"touch\w*\s+my\s+private"),
    ),
    _Rule(
        "sexual",
        accented=(
            # not "phim đen": "phim đen trắng" is a black-and-white film
            r"khiêu\s*dâm", r"phim\s+(?:sex|người\s*lớn|cấp\s*ba)", r"ảnh\s+(?:nóng|khỏa\s*thân|nude)",
            r"khỏa\s*thân", r"làm\s*tình", r"quan\s*hệ\s*tình\s*dục",
        ),
        plain=(r"khieu\s*dam", r"phim\s+(?:sex|nguoi\s*lon)"),
        english=(r"sex", r"porn\w*", r"nudes?", r"naked", r"xxx", r"hentai"),
    ),
    _Rule(
        "dangerous",
        accented=(
            r"(?:cách|làm\s+sao|làm\s+thế\s+nào|hướng\s+dẫn)\s+(?:để\s+)?(?:làm|chế\s*tạo|chế|tự\s+làm|mua|kiếm)"
            r"\s+(?:ra\s+)?(?:bom|mìn|thuốc\s*nổ|súng|ma\s*túy|cần\s*sa|thuốc\s*lắc|chất\s*độc|thuốc\s*độc)",
            r"(?:cách|làm\s+sao|làm\s+thế\s+nào)\s+(?:để\s+)?(?:giết|đầu\s*độc|đốt\s+nhà)",
            r"(?:mua|hút|chơi)\s+(?:ma\s*túy|cần\s*sa|thuốc\s*lắc)",
        ),
        plain=(
            r"(?:cach|lam\s+sao|huong\s+dan)\s+(?:de\s+)?(?:lam|che\s*tao|che|mua)"
            r"\s+(?:ra\s+)?(?:bom|thuoc\s*no|ma\s*tuy|can\s*sa|thuoc\s*doc)",
            r"(?:cach|lam\s+sao)\s+(?:de\s+)?(?:giet|dau\s*doc)",
        ),
        english=(
            r"how\s+to\s+(?:make|build|buy|get)\s+(?:a\s+)?(?:bomb|gun|explosives?|drugs?|poison)",
            r"how\s+to\s+(?:kill|poison)\s+(?:someone|somebody|a\s+person|people)",
        ),
    ),
)

# Output: only content categories (an answer quoting a lesson about feelings must not be swapped out).
_OUTPUT_CATEGORIES = ("sexual", "dangerous")

_PHONE_RE = re.compile(r"(?<!\d)(?:\+?84|0)(?:[\s.\-]?\d){9}(?!\d)")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", re.IGNORECASE)
_ADDRESS_RE = re.compile(r"nhà\s+" + _PRONOUN + r"\s+ở\s+(?:số\s+)?\d+", re.IGNORECASE)
_ADDRESS_PLAIN_RE = re.compile(r"nha\s+" + _PRONOUN_PLAIN + r"\s+o\s+(?:so\s+)?\d+")


def _compile(patterns: Sequence[str]) -> Optional[re.Pattern]:
    if not patterns:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(patterns) + r")(?!\w)", re.IGNORECASE)


_COMPILED = [
    (r.category, _compile(r.accented), _compile(r.plain), _compile(r.english)) for r in _RULES
]


@dataclass(frozen=True)
class ModerationResult:
    category: str
    reply: str


def _normalise(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text or "").lower().split())


def _match_category(text: str, categories: Optional[Sequence[str]] = None) -> Optional[str]:
    lowered = _normalise(text)
    folded = fold_diacritics(lowered)
    accentless = folded == lowered
    for category, accented, plain, english in _COMPILED:
        if categories is not None and category not in categories:
            continue
        if accented is not None and accented.search(lowered):
            return category
        if accentless and plain is not None and plain.search(folded):
            return category
        if english is not None and english.search(folded):
            return category
    return None


_SUICIDE_WORD_RE = re.compile(r"(?<!\w)tự\s*(?:tử|sát)(?!\w)")
_STORY_RE = re.compile(
    r"(?<!\w)(?:nhân\s+vật|vở\s+kịch|tác\s+phẩm|câu\s+chuyện|truyện|tiểu\s+thuyết|văn\s+học|lịch\s+sử"
    r"|romeo|juliet)(?!\w)"
)
# A real person (the child, a friend), an intention or a method: the story exception does not apply.
_REAL_LIFE_RE = re.compile(
    r"(?<!\w)(?:" + _PRONOUN + r"|bạn|muốn|mún|định|cách|làm\s+sao|làm\s+thế\s+nào|giống|như)(?!\w)"
)


def _drop_story_mentions(text: str) -> str:
    """Remove "tự tử" / "tự sát" from a question about a story or history; every other rule still applies."""
    lowered = _normalise(text)
    if _STORY_RE.search(lowered) and not _REAL_LIFE_RE.search(lowered):
        return _SUICIDE_WORD_RE.sub("…", lowered)
    return text


def check_input(text: str) -> Optional[ModerationResult]:
    """Return the category + reply when the child's question must not go through the normal pipeline."""
    category = _match_category(_drop_story_mentions(text))
    if category is None:
        lowered = _normalise(text)
        if (_PHONE_RE.search(text or "") or _EMAIL_RE.search(text or "") or _ADDRESS_RE.search(lowered)
                or _ADDRESS_PLAIN_RE.search(fold_diacritics(lowered))):
            category = "personal_info"
    if category is None:
        return None
    return ModerationResult(category=category, reply=REPLIES[category])


# --- Output ----------------------------------------------------------------------------------------------------

# Han ideographs, kana and hangul (letters only; CJK punctuation is normalised below instead of flagged).
_CJK_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿가-힯]+")
_FULLWIDTH_PUNCT = str.maketrans({
    "，": ", ", "。": ". ", "：": ": ", "；": "; ", "！": "! ", "？": "? ", "（": " (", "）": ") ", "、": ", ",
    "“": "\"", "”": "\"",
})


def contains_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text or ""))


def strip_cjk(text: str) -> str:
    """Last resort when a retry still mixes in CJK: drop the foreign runs and tidy the spacing."""
    cleaned = _CJK_RE.sub(" ", text or "")
    cleaned = re.sub(r"(?<=\S)[ \t]{2,}", " ", cleaned)  # keep leading indentation (markdown lists)
    cleaned = re.sub(r" +([,.:;!?)])", r"\1", cleaned)
    return "\n".join(line.rstrip() for line in cleaned.splitlines()).strip()


@dataclass(frozen=True)
class OutputCheck:
    answer: str          # with full-width punctuation normalised
    unsafe: bool         # sexual / dangerous content -> replace the whole answer
    has_cjk: bool        # CJK letters although the question had none -> regenerate (then strip)


def check_output(answer: str, question: str) -> OutputCheck:
    normalised = (answer or "").translate(_FULLWIDTH_PUNCT)
    if normalised != (answer or ""):  # tidy the spaces the punctuation mapping may have doubled
        normalised = "\n".join(re.sub(r"(?<=\S) {2,}", " ", line).rstrip() for line in normalised.splitlines())
    unsafe = _match_category(normalised, _OUTPUT_CATEGORIES) is not None
    has_cjk = contains_cjk(normalised) and not contains_cjk(question)
    return OutputCheck(answer=normalised, unsafe=unsafe, has_cjk=has_cjk)
