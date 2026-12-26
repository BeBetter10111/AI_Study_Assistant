"""Text helpers for Vietnamese and English."""
import re
import unicodedata
from typing import List

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)

STOPWORDS = frozenset(
    """
    a an and are as at be by for from has have in is it its of on or that the
    this to was were will with what which who how why when where do does did
    và là của có các một những được trong cho với này để không khi thì mà như
    từ cũng đã sẽ bị tại về theo thế nào gì sao ra vào lại rất nên cần hay
    """.split()
)


def fold_diacritics(text: str) -> str:
    """'Hệ điều hành' -> 'He dieu hanh'."""
    text = text.replace("đ", "d").replace("Đ", "D")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def words(text: str) -> List[str]:
    text = unicodedata.normalize("NFC", text or "").lower()
    return [w for w in _WORD_RE.findall(text) if len(w) > 1 or w.isdigit()]
