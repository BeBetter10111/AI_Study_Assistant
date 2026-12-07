"""Chính tả: short practice sessions on the spellings Vietnamese pupils mix up, with the rule (or mẹo) for each.

Spelling is where primary pupils lose the most marks in Tiếng Việt, and it is learnt by rule and by repetition, not
by explanation, so it is practised here like the arithmetic facts: a short session, instant marking, the rule right
after a mistake, and the words a learner got wrong coming back next time until they are right.

Topics (CT GDPT 2018, the grade a topic is first taught):
* lớp 1 — c / k, g / gh, ng / ngh: a rule (k, gh, ngh before i, e, ê);
* lớp 2 — ch / tr, s / x, l / n, r / d / gi (dialect pairs: learnt word by word, with mẹo), dấu hỏi / dấu ngã;
* lớp 3 — vần an / ang, at / ac.

Each item is a short phrase with one gap (``_``) and the choices for it: a letter (``con _âu``: ch / tr) or, for
tones and rhymes, the whole word (``Bé uống _ mỗi sáng.``: sữa / sửa). Choosing beats typing at this age: the point
is telling the two spellings apart, and a tablet keyboard with Telex would test typing instead. Items are written by
hand, never by the LLM; an item's id is ``<skill>:<index>`` in its list, so **only append to the lists**: stored
answers refer to the ids.

A session (``SESSION_SIZE`` items) mixes in first the items the learner missed lately and has not got right since
(``MAX_AGAIN``), then items of their weak topics, then the rest; the order is shuffled (interleaving). Answers are
stored in ``skill_attempts`` with the topic as the skill (``tv_*``) and the item id as the question, so the parent's
skill report covers chính tả next to the arithmetic skills.

Everything here is pure (no database), so it is tested directly.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

SESSION_SIZE = 10
MAX_AGAIN = 4            # missed lately, asked again first
WEAK_SHARE = 0.4         # of the rest, at most this share from weak topics
WINDOW, WEAK_MIN, WEAK_ACC = 10, 3, 70
STAR_SHARE = 0.8         # a star for at least this share right
ERROR_CODE = "spelling"
GAP = "_"


@dataclass(frozen=True)
class Item:
    id: str
    skill: str
    text: str                    # with one GAP
    options: Tuple[str, ...]
    answer: str

    @property
    def full(self) -> str:
        return self.text.replace(GAP, self.answer)

    def index_of(self, choice: Optional[str]) -> Optional[int]:
        try:
            return self.options.index((choice or "").strip())
        except ValueError:
            return None


@dataclass(frozen=True)
class Topic:
    code: str
    title: str                   # for the child: "ch hay tr?"
    label: str                   # for the parent's report
    grade: int
    rule: str                    # shown to the child after a mistake
    parent_tip: str
    items: Tuple[Item, ...]


def _items(code: str, options: Sequence[str], rows: Sequence[Tuple[str, str]]) -> Tuple[Item, ...]:
    out = []
    for i, (text, answer) in enumerate(rows):
        assert text.count(GAP) == 1 and answer in options, (code, text)
        out.append(Item(f"{code}:{i}", code, text, tuple(options), answer))
    return tuple(out)


def _words(code: str, rows: Sequence[Tuple[str, str, str]]) -> Tuple[Item, ...]:
    """Rows of (text, right word, wrong word): the choices are the two words."""
    out = []
    for i, (text, right, wrong) in enumerate(rows):
        assert text.count(GAP) == 1 and right != wrong, (code, text)
        out.append(Item(f"{code}:{i}", code, text, (right, wrong), right))
    return tuple(out)


_FRONT_VOWELS_RULE = "đứng trước i, e, ê"

_TOPICS: Tuple[Topic, ...] = (
    Topic(
        "tv_c_k", "c hay k?", "Chính tả: c / k", 1,
        f"Viết k khi {_FRONT_VOWELS_RULE} (kẻ, kéo, kiến). Viết c trước các âm còn lại (cá, cô, cua).",
        "Ôn với con quy tắc: k đi với i, e, ê; c đi với các âm còn lại. Cho con tự tìm thêm từ có k.",
        _items("tv_c_k", ("c", "k"), (
            ("thước _ẻ", "k"), ("_on cá", "c"), ("cái _éo", "k"), ("con _iến", "k"), ("quả _am", "c"),
            ("_ể chuyện", "k"), ("_ô giáo", "c"), ("_ính mắt", "k"), ("con _ua", "c"), ("que _em", "k"),
            ("bánh _ẹo", "k"), ("_ây bàng", "c"), ("_ỉ niệm", "k"), ("_ủ khoai", "c"),
        )),
    ),
    Topic(
        "tv_g_gh", "g hay gh?", "Chính tả: g / gh", 1,
        f"Viết gh khi {_FRONT_VOWELS_RULE} (ghế, ghi, ghé). Viết g trước các âm còn lại (gà, gạo, gỗ).",
        "Ôn với con quy tắc: gh đi với i, e, ê; g đi với các âm còn lại.",
        _items("tv_g_gh", ("g", "gh"), (
            ("con _à", "g"), ("cái _ế", "gh"), ("_i nhớ", "gh"), ("hạt _ạo", "g"), ("con _ẹ", "gh"),
            ("_ói quà", "g"), ("nhà _a", "g"), ("_é thăm", "gh"), ("soi _ương", "g"), ("thác _ềnh", "gh"),
            ("_õ cửa", "g"), ("_i chép", "gh"),
        )),
    ),
    Topic(
        "tv_ng_ngh", "ng hay ngh?", "Chính tả: ng / ngh", 1,
        f"Viết ngh khi {_FRONT_VOWELS_RULE} (nghe, nghỉ, nghệ). Viết ng trước các âm còn lại (ngô, ngủ, ngà).",
        "Ôn với con quy tắc: ngh đi với i, e, ê; ng đi với các âm còn lại.",
        _items("tv_ng_ngh", ("ng", "ngh"), (
            ("_ỉ hè", "ngh"), ("củ _ệ", "ngh"), ("_ôi nhà", "ng"), ("bắp _ô", "ng"), ("_e nhạc", "ngh"),
            ("_ủ trưa", "ng"), ("con _é", "ngh"), ("cá _ừ", "ng"), ("_ọn núi", "ng"), ("_ày mai", "ng"),
            ("_ề nông", "ngh"), ("_à voi", "ng"),
        )),
    ),
    Topic(
        "tv_ch_tr", "ch hay tr?", "Chính tả: ch / tr", 2,
        "Mẹo: tên đồ dùng trong nhà và người trong gia đình thường viết ch (chăn, chiếu, chổi, cha, chú, cháu). "
        "Còn lại em nhớ từng từ, đọc chậm và nghĩ nghĩa của từ nhé.",
        "Đọc chậm cho con viết (nghe – viết) vài câu có ch / tr. Mẹo: đồ dùng trong nhà, người trong gia đình "
        "thường viết ch.",
        _items("tv_ch_tr", ("ch", "tr"), (
            ("con _âu", "tr"), ("cái _ổi", "ch"), ("ánh _ăng", "tr"), ("quả _uối", "ch"), ("bầu _ời", "tr"),
            ("ông _áu", "ch"), ("_ống trường", "tr"), ("vui _ơi", "ch"), ("cái _ăn", "ch"), ("mái _ường", "tr"),
            ("_ồng cây", "tr"), ("con _ó", "ch"), ("quả _ứng", "tr"), ("_ú bộ đội", "ch"), ("nước _ong veo", "tr"),
            ("_ạy nhảy", "ch"),
        )),
    ),
    Topic(
        "tv_s_x", "s hay x?", "Chính tả: s / x", 2,
        "Mẹo: từ láy thường lặp lại cùng một âm đầu: sạch sẽ, sung sướng, xinh xắn, xa xôi. "
        "Còn lại em nhớ từng từ và nghĩ nghĩa của từ nhé.",
        "Đọc chậm cho con viết vài câu có s / x. Mẹo từ láy: sạch sẽ, sung sướng, xinh xắn, xa xôi.",
        _items("tv_s_x", ("s", "x"), (
            ("_e đạp", "x"), ("ngôi _ao", "s"), ("dòng _ông", "s"), ("màu _anh", "x"), ("_ân trường", "s"),
            ("quả _oài", "x"), ("chim _áo", "s"), ("quyển _ách", "s"), ("_inh đẹp", "x"), ("_ữa tươi", "s"),
            ("_ôi gà", "x"), ("_ếp hàng", "x"), ("_âu kim", "x"), ("hoa _en", "s"), ("sạch _ẽ", "s"),
            ("xinh _ắn", "x"),
        )),
    ),
    Topic(
        "tv_l_n", "l hay n?", "Chính tả: l / n", 2,
        "Mẹo: l đứng được trước oa, oe, uâ, uy (loa, loè, luật, luỹ), n thì gần như không. Từ láy thường lặp "
        "lại cùng âm đầu: long lanh, lấp lánh, no nê, nết na.",
        "Đọc chậm cho con viết vài câu có l / n và nhắc con đặt đầu lưỡi đúng chỗ khi đọc. Mẹo từ láy: long lanh, "
        "no nê.",
        _items("tv_l_n", ("l", "n"), (
            ("_ồi cơm", "n"), ("chiếc _á", "l"), ("_ước mát", "n"), ("ngọn _ửa", "l"), ("cái _ón", "n"),
            ("_ớp học", "l"), ("ngọn _úi", "n"), ("_ấu cơm", "n"), ("_àng xóm", "l"), ("con _ợn", "l"),
            ("_ắng vàng", "n"), ("_ụ cười", "n"), ("trời _ạnh", "l"), ("long _anh", "l"), ("no _ê", "n"),
        )),
    ),
    Topic(
        "tv_r_d_gi", "r, d hay gi?", "Chính tả: r / d / gi", 2,
        "Mẹo: từ láy thường lặp lại cùng âm đầu: rì rào, rung rinh, dịu dàng, dễ dàng, giòn giã. "
        "Còn lại em nhớ từng từ và nghĩ nghĩa của từ nhé.",
        "Đọc chậm cho con viết vài câu có r / d / gi và cùng con tìm từ láy (rì rào, dịu dàng, giòn giã).",
        _items("tv_r_d_gi", ("r", "d", "gi"), (
            ("khu _ừng", "r"), ("cơn _ó", "gi"), ("_a đình", "gi"), ("_òng sông", "d"), ("mớ _au", "r"),
            ("quả _ứa", "d"), ("tờ _ấy", "gi"), ("_ậy sớm", "d"), ("_ọn dẹp", "d"), ("_ữ gìn", "gi"),
            ("con _ắn", "r"), ("cá _ô", "r"), ("cái _ỏ", "gi"), ("_ường ngủ", "gi"), ("_ạy học", "d"),
            ("_eo hạt", "gi"), ("trời _ét", "r"), ("cái _ổ", "r"),
        )),
    ),
    Topic(
        "tv_hoi_nga", "Dấu hỏi hay dấu ngã?", "Chính tả: dấu hỏi / dấu ngã", 2,
        "Nghĩ nghĩa của từ trong câu. Mẹo từ láy: tiếng kia có dấu huyền, dấu nặng thì đi với dấu ngã (mạnh mẽ, "
        "vội vã, rõ ràng); không dấu, dấu sắc thì đi với dấu hỏi (vui vẻ, nhỏ nhắn).",
        "Nhắc con mẹo từ láy “huyền – ngã – nặng, hỏi – không – sắc”: mạnh mẽ, vội vã; vui vẻ, nhỏ nhắn.",
        _words("tv_hoi_nga", (
            ("Bé uống _ mỗi sáng.", "sữa", "sửa"), ("Bố _ chiếc xe đạp.", "sửa", "sữa"),
            ("Em _ gìn sách vở.", "giữ", "giử"), ("Mẹ _ chuyện cổ tích.", "kể", "kễ"),
            ("Chú mèo con rất _ thương.", "dễ", "dể"), ("Em _ tay trước khi ăn.", "rửa", "rữa"),
            ("Chú mèo _ say.", "ngủ", "ngũ"), ("Hôm nay em được _ học.", "nghỉ", "nghĩ"),
            ("Em _ ra một cách giải hay.", "nghĩ", "nghỉ"), ("Đàn bò ăn _ non.", "cỏ", "cõ"),
            ("Bé _ một bông hoa.", "vẽ", "vẻ"), ("Trông bạn có _ mệt.", "vẻ", "vẽ"),
            ("Em _ tóc gọn gàng.", "chải", "chãi"), ("Đôi giày này đã _.", "cũ", "củ"),
            ("Mẹ luộc _ khoai.", "củ", "cũ"), ("Bạn Lan cười rất vui _.", "vẻ", "vẽ"),
            ("Em đọc đề bài thật _.", "kĩ", "kỉ"),
        )),
    ),
    Topic(
        "tv_an_ang", "an hay ang?", "Chính tả: vần an / ang", 3,
        "Đọc chậm, nghe cuối tiếng: an kết thúc bằng n (bàn, làn), ang kết thúc bằng ng (bàng, làng). "
        "Nghĩ nghĩa của từ để chọn đúng nhé.",
        "Cùng con đọc chậm từng cặp bàn – bàng, làn – làng và đặt câu với mỗi từ.",
        _words("tv_an_ang", (
            ("Cây _ trước sân trường đã ra lá.", "bàng", "bàn"), ("Em ngồi vào _ học.", "bàn", "bàng"),
            ("Lá cờ đỏ sao _.", "vàng", "vàn"), ("Ngôi _ có cây đa cổ thụ.", "làng", "làn"),
            ("Mẹ xách _ đi chợ.", "làn", "làng"), ("Đêm trăng rất _.", "sáng", "sán"),
            ("Chị _ cá cho bữa trưa.", "rán", "ráng"), ("Bé vẽ con thuyền trên _ nước.", "làn", "làng"),
        )),
    ),
    Topic(
        "tv_at_ac", "at hay ac?", "Chính tả: vần at / ac", 3,
        "Đọc chậm, nghe cuối tiếng: at kết thúc bằng t (hát, bát), ac kết thúc bằng c (bác, các). "
        "Nghĩ nghĩa của từ để chọn đúng nhé.",
        "Cùng con đọc chậm từng cặp bát – bác, nhạt – nhạc và đặt câu với mỗi từ.",
        _words("tv_at_ac", (
            ("Em thích _ bài Quê hương.", "hát", "hác"), ("Em rửa _ sau bữa ăn.", "bát", "bác"),
            ("_ em là anh của bố.", "Bác", "Bát"), ("Gió thổi rất _.", "mát", "mác"),
            ("Bãi _ ven biển trắng phau.", "cát", "các"), ("_ bạn ngồi ngay ngắn.", "Các", "Cát"),
            ("Tiếng _ vang lên rộn ràng.", "nhạc", "nhạt"), ("Canh này hơi _.", "nhạt", "nhạc"),
            ("Cánh đồng lúa _ ngát.", "bát", "bác"),
        )),
    ),
)

TOPICS: Dict[str, Topic] = {t.code: t for t in _TOPICS}
ITEMS: Dict[str, Item] = {it.id: it for t in _TOPICS for it in t.items}


def is_skill(skill: str) -> bool:
    return skill in TOPICS


def topics_for_grade(grade: int) -> List[Topic]:
    """Topics a learner of ``grade`` has been taught (cấp 2+ learners see every topic)."""
    return [t for t in _TOPICS if t.grade <= grade]


def item(item_id: str) -> Optional[Item]:
    return ITEMS.get(item_id)


def rule_for(skill: str) -> str:
    return TOPICS[skill].rule


# --- what the history says ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class TopicState:
    answered: int
    correct: int

    @property
    def accuracy(self) -> int:
        return round(100 * self.correct / self.answered) if self.answered else 0

    @property
    def weak(self) -> bool:
        return self.answered >= WEAK_MIN and self.accuracy < WEAK_ACC


def topic_states(rows: Iterable[Tuple[str, str, bool]]) -> Dict[str, TopicState]:
    """``rows``: (skill, item id, is_correct), newest first; the last ``WINDOW`` answers of each topic count."""
    seen: Dict[str, List[bool]] = {}
    for skill, _, ok in rows:
        answers = seen.setdefault(skill, [])
        if len(answers) < WINDOW:
            answers.append(bool(ok))
    return {s: TopicState(len(a), sum(a)) for s, a in seen.items()}


def missed_lately(rows: Iterable[Tuple[str, str, bool]]) -> List[str]:
    """Item ids whose latest answer is wrong (not put right since), most recent first."""
    latest: Dict[str, bool] = {}
    for _, item_id, ok in rows:
        latest.setdefault(item_id, bool(ok))
    return [i for i, ok in latest.items() if not ok]


# --- a session ------------------------------------------------------------------------------------------------------
def build_session(grade: int, topic: Optional[str], history: Sequence[Tuple[str, str, bool]] = (),
                  rng: Optional[random.Random] = None, size: int = SESSION_SIZE) -> List[Item]:
    """``size`` items for the grade (or one topic): missed items again first, then weak topics, then the rest.

    ``history``: (skill, item id, is_correct) of the learner's recent answers, newest first. Raises KeyError for a
    topic the grade has not been taught.
    """
    rng = rng or random.Random()
    topics = topics_for_grade(grade)
    if topic is not None:
        topics = [t for t in topics if t.code == topic]
        if not topics:
            raise KeyError(topic)
    pool = [it for t in topics for it in t.items]
    in_pool = {it.id for it in pool}
    size = min(size, len(pool))

    chosen: List[Item] = [ITEMS[i] for i in missed_lately(history) if i in in_pool][:MAX_AGAIN]
    taken = {it.id for it in chosen}

    states = topic_states(history)
    weak = {t.code for t in topics if states.get(t.code) and states[t.code].weak}
    right_before = {i for _, i, ok in history if ok}

    def fresh(items: Iterable[Item]) -> List[Item]:
        # Never-yet-right items first, in random order.
        items = [it for it in items if it.id not in taken]
        rng.shuffle(items)
        return sorted(items, key=lambda it: it.id in right_before)

    if weak and len(topics) > 1:
        quota = max(1, round(WEAK_SHARE * (size - len(chosen))))
        for it in fresh(it for it in pool if it.skill in weak)[:quota]:
            chosen.append(it)
            taken.add(it.id)
    rest = fresh(pool)
    if len(topics) > 1:
        rest = _spread(rest)
    chosen += rest[:size - len(chosen)]
    rng.shuffle(chosen)
    return chosen


def _spread(items: List[Item]) -> List[Item]:
    """Round-robin over the topics (keeping each topic's order), so a mixed session mixes topics."""
    by_topic: Dict[str, List[Item]] = {}
    for it in items:
        by_topic.setdefault(it.skill, []).append(it)
    out: List[Item] = []
    queues = list(by_topic.values())
    while any(queues):
        for q in queues:
            if q:
                out.append(q.pop(0))
    return out


def shuffled_options(it: Item, rng: random.Random) -> List[str]:
    options = list(it.options)
    rng.shuffle(options)
    return options


# --- marking --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Marked:
    item: Item
    given: Optional[str]
    correct: bool


def mark(answers: Iterable[Tuple[str, Optional[str]]]) -> List[Marked]:
    """(item id, chosen option) pairs → marked answers; ValueError for an unknown item."""
    out = []
    for item_id, given in answers:
        it = ITEMS.get(item_id)
        if it is None:
            raise ValueError(f"Unknown spelling item {item_id!r}")
        given = (given or "").strip() or None
        out.append(Marked(it, given, given == it.answer))
    return out


def message(correct: int, total: int) -> str:
    if total == 0:
        return "Em chưa làm câu nào. Mình làm lại nhé! 💪"
    if correct == total:
        return f"Tuyệt vời! Em viết đúng cả {total} từ! 🌟"
    if correct >= STAR_SHARE * total:
        return f"Giỏi lắm! Em đúng {correct}/{total} từ. Nhớ lại các từ còn sai nhé! ✨"
    return f"Em đúng {correct}/{total} từ. Đọc lại mẹo rồi luyện thêm một lượt nữa nhé, em sẽ nhớ nhanh thôi! 💪"


def earns_star(correct: int, total: int) -> bool:
    return total >= 5 and correct >= STAR_SHARE * total
