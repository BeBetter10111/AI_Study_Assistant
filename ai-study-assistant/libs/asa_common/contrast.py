"""Do two similar questions ask for different things? Embeddings place "đèn đỏ" / "đèn xanh", or a question and its
negation, close together; the answer cache (study) and the retrieval evaluation (document index) check the words."""
import re
import unicodedata

from asa_common.text import fold_diacritics

_DIGITS = re.compile(r"\d+")


def numbers(text: str) -> frozenset:
    return frozenset(_DIGITS.findall(text))


# Negation words (longest first so "không phải" is one token). Cosine similarity can match a question with its negation.
_NEGATION = re.compile(
    r"(?<!\w)(not|no|never|cannot|without|except|không phải|không|chưa|chẳng|đừng)(?!\w)|(?<=\w)(n't)(?!\w)"
)


def negations(text: str) -> frozenset:
    norm = unicodedata.normalize("NFC", text).lower().replace("\u2019", "'")
    return frozenset(m.group(1) or m.group(2) for m in _NEGATION.finditer(norm))


# Words whose opposite changes the answer. Embeddings place opposites close together ("đèn đỏ" / "đèn xanh"), so two
# questions may only share an answer when they use the same ones. An extra miss only costs a normal RAG run.
_CONTRAST_VI = (
    "đỏ", "xanh", "vàng", "trắng", "đen", "tím", "nâu", "hồng", "cam",
    "trên", "dưới", "trước", "sau", "trong", "ngoài", "trái", "phải",
    "nóng", "lạnh", "to", "nhỏ", "lớn", "bé", "cao", "thấp", "dài", "ngắn", "nhanh", "chậm", "nặng", "nhẹ",
    "nhiều", "ít", "ngày", "đêm", "sáng", "tối", "đầu tiên", "cuối cùng",
    "cộng", "trừ", "nhân", "chia", "tăng", "giảm", "chẵn", "lẻ", "thêm", "bớt", "lớn nhất", "nhỏ nhất", "bé nhất",
)
_CONTRAST_EN = (
    "red", "green", "blue", "yellow", "white", "black", "hot", "cold", "big", "small", "large", "high", "low",
    "long", "short", "fast", "slow", "heavy", "light", "before", "after", "above", "below", "inside", "outside",
    "left", "right", "day", "night", "first", "last", "more", "less", "most", "least", "even", "odd", "add",
    "subtract", "multiply", "divide", "increase", "decrease", "max", "min", "maximum", "minimum",
)
# Without diacritics these read as another common word ("đèn", "tôi").
_AMBIGUOUS_FOLDED = {"den", "toi"}
# An unaccented sentence with one of these is English, where "to", "do", "be" and "it" are not Vietnamese words.
_ENGLISH = re.compile(r"(?<!\w)(the|is|are|was|were|does|did|what|which|why|how|when|where|who|of|and|an)(?!\w)")


def _term_regex(terms) -> re.Pattern:
    longest_first = sorted(terms, key=len, reverse=True)
    return re.compile(r"(?<!\w)(" + "|".join(map(re.escape, longest_first)) + r")(?!\w)")


_CONTRAST_ACCENTED = _term_regex({*_CONTRAST_VI, *_CONTRAST_EN})
_CONTRAST_UNACCENTED = _term_regex({*map(fold_diacritics, _CONTRAST_VI), *_CONTRAST_EN} - _AMBIGUOUS_FOLDED)
_CONTRAST_ENGLISH = _term_regex(_CONTRAST_EN)


def contrasts(text: str) -> frozenset:
    """Contrast words of a question, without diacritics so "den do" and "đèn đỏ" compare equal."""
    norm = unicodedata.normalize("NFC", text).lower()
    if fold_diacritics(norm) != norm:
        pattern = _CONTRAST_ACCENTED
    else:
        pattern = _CONTRAST_ENGLISH if _ENGLISH.search(norm) else _CONTRAST_UNACCENTED
    return frozenset(fold_diacritics(term) for term in pattern.findall(norm))


def same_request(a: str, b: str) -> bool:
    """False when numbers, negations or opposites tell the two questions apart."""
    return all(sign(a) == sign(b) for sign in (numbers, negations, contrasts))
