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

Sessions, marking and storage are shared with luyện từ và câu: app/kids/tv_practice.py.
"""
from __future__ import annotations

from typing import Dict, Tuple

from app.kids.tv_practice import (  # noqa: F401  (re-exported for callers and tests)
    GAP,
    SESSION_SIZE,
    Bank,
    Item,
    Topic,
    fixed,
    missed_lately,
    pick,
    shuffled_options,
    topic_states,
)


def _topic(code: str, title: str, label: str, grade: int, rule: str, parent_tip: str, items) -> Topic:
    return Topic(code, title, label, grade, rule, parent_tip, items, mistake=f"viết sai {label.split(': ', 1)[1]}")


_FRONT_VOWELS_RULE = "đứng trước i, e, ê"

_TOPICS: Tuple[Topic, ...] = (
    _topic(
        "tv_c_k", "c hay k?", "Chính tả: c / k", 1,
        f"Viết k khi {_FRONT_VOWELS_RULE} (kẻ, kéo, kiến). Viết c trước các âm còn lại (cá, cô, cua).",
        "Ôn với con quy tắc: k đi với i, e, ê; c đi với các âm còn lại. Cho con tự tìm thêm từ có k.",
        fixed("tv_c_k", ("c", "k"), (
            ("thước _ẻ", "k"), ("_on cá", "c"), ("cái _éo", "k"), ("con _iến", "k"), ("quả _am", "c"),
            ("_ể chuyện", "k"), ("_ô giáo", "c"), ("_ính mắt", "k"), ("con _ua", "c"), ("que _em", "k"),
            ("bánh _ẹo", "k"), ("_ây bàng", "c"), ("_ỉ niệm", "k"), ("_ủ khoai", "c"),
        )),
    ),
    _topic(
        "tv_g_gh", "g hay gh?", "Chính tả: g / gh", 1,
        f"Viết gh khi {_FRONT_VOWELS_RULE} (ghế, ghi, ghé). Viết g trước các âm còn lại (gà, gạo, gỗ).",
        "Ôn với con quy tắc: gh đi với i, e, ê; g đi với các âm còn lại.",
        fixed("tv_g_gh", ("g", "gh"), (
            ("con _à", "g"), ("cái _ế", "gh"), ("_i nhớ", "gh"), ("hạt _ạo", "g"), ("con _ẹ", "gh"),
            ("_ói quà", "g"), ("nhà _a", "g"), ("_é thăm", "gh"), ("soi _ương", "g"), ("thác _ềnh", "gh"),
            ("_õ cửa", "g"), ("_i chép", "gh"),
        )),
    ),
    _topic(
        "tv_ng_ngh", "ng hay ngh?", "Chính tả: ng / ngh", 1,
        f"Viết ngh khi {_FRONT_VOWELS_RULE} (nghe, nghỉ, nghệ). Viết ng trước các âm còn lại (ngô, ngủ, ngà).",
        "Ôn với con quy tắc: ngh đi với i, e, ê; ng đi với các âm còn lại.",
        fixed("tv_ng_ngh", ("ng", "ngh"), (
            ("_ỉ hè", "ngh"), ("củ _ệ", "ngh"), ("_ôi nhà", "ng"), ("bắp _ô", "ng"), ("_e nhạc", "ngh"),
            ("_ủ trưa", "ng"), ("con _é", "ngh"), ("cá _ừ", "ng"), ("_ọn núi", "ng"), ("_ày mai", "ng"),
            ("_ề nông", "ngh"), ("_à voi", "ng"),
        )),
    ),
    _topic(
        "tv_ch_tr", "ch hay tr?", "Chính tả: ch / tr", 2,
        "Mẹo: tên đồ dùng trong nhà và người trong gia đình thường viết ch (chăn, chiếu, chổi, cha, chú, cháu). "
        "Còn lại em nhớ từng từ, đọc chậm và nghĩ nghĩa của từ nhé.",
        "Đọc chậm cho con viết (nghe – viết) vài câu có ch / tr. Mẹo: đồ dùng trong nhà, người trong gia đình "
        "thường viết ch.",
        fixed("tv_ch_tr", ("ch", "tr"), (
            ("con _âu", "tr"), ("cái _ổi", "ch"), ("ánh _ăng", "tr"), ("quả _uối", "ch"), ("bầu _ời", "tr"),
            ("ông _áu", "ch"), ("_ống trường", "tr"), ("vui _ơi", "ch"), ("cái _ăn", "ch"), ("mái _ường", "tr"),
            ("_ồng cây", "tr"), ("con _ó", "ch"), ("quả _ứng", "tr"), ("_ú bộ đội", "ch"), ("nước _ong veo", "tr"),
            ("_ạy nhảy", "ch"),
        )),
    ),
    _topic(
        "tv_s_x", "s hay x?", "Chính tả: s / x", 2,
        "Mẹo: từ láy thường lặp lại cùng một âm đầu: sạch sẽ, sung sướng, xinh xắn, xa xôi. "
        "Còn lại em nhớ từng từ và nghĩ nghĩa của từ nhé.",
        "Đọc chậm cho con viết vài câu có s / x. Mẹo từ láy: sạch sẽ, sung sướng, xinh xắn, xa xôi.",
        fixed("tv_s_x", ("s", "x"), (
            ("_e đạp", "x"), ("ngôi _ao", "s"), ("dòng _ông", "s"), ("màu _anh", "x"), ("_ân trường", "s"),
            ("quả _oài", "x"), ("chim _áo", "s"), ("quyển _ách", "s"), ("_inh đẹp", "x"), ("_ữa tươi", "s"),
            ("_ôi gà", "x"), ("_ếp hàng", "x"), ("_âu kim", "x"), ("hoa _en", "s"), ("sạch _ẽ", "s"),
            ("xinh _ắn", "x"),
        )),
    ),
    _topic(
        "tv_l_n", "l hay n?", "Chính tả: l / n", 2,
        "Mẹo: l đứng được trước oa, oe, uâ, uy (loa, loè, luật, luỹ), n thì gần như không. Từ láy thường lặp "
        "lại cùng âm đầu: long lanh, lấp lánh, no nê, nết na.",
        "Đọc chậm cho con viết vài câu có l / n và nhắc con đặt đầu lưỡi đúng chỗ khi đọc. Mẹo từ láy: long lanh, "
        "no nê.",
        fixed("tv_l_n", ("l", "n"), (
            ("_ồi cơm", "n"), ("chiếc _á", "l"), ("_ước mát", "n"), ("ngọn _ửa", "l"), ("cái _ón", "n"),
            ("_ớp học", "l"), ("ngọn _úi", "n"), ("_ấu cơm", "n"), ("_àng xóm", "l"), ("con _ợn", "l"),
            ("_ắng vàng", "n"), ("_ụ cười", "n"), ("trời _ạnh", "l"), ("long _anh", "l"), ("no _ê", "n"),
        )),
    ),
    _topic(
        "tv_r_d_gi", "r, d hay gi?", "Chính tả: r / d / gi", 2,
        "Mẹo: từ láy thường lặp lại cùng âm đầu: rì rào, rung rinh, dịu dàng, dễ dàng, giòn giã. "
        "Còn lại em nhớ từng từ và nghĩ nghĩa của từ nhé.",
        "Đọc chậm cho con viết vài câu có r / d / gi và cùng con tìm từ láy (rì rào, dịu dàng, giòn giã).",
        fixed("tv_r_d_gi", ("r", "d", "gi"), (
            ("khu _ừng", "r"), ("cơn _ó", "gi"), ("_a đình", "gi"), ("_òng sông", "d"), ("mớ _au", "r"),
            ("quả _ứa", "d"), ("tờ _ấy", "gi"), ("_ậy sớm", "d"), ("_ọn dẹp", "d"), ("_ữ gìn", "gi"),
            ("con _ắn", "r"), ("cá _ô", "r"), ("cái _ỏ", "gi"), ("_ường ngủ", "gi"), ("_ạy học", "d"),
            ("_eo hạt", "gi"), ("trời _ét", "r"), ("cái _ổ", "r"),
        )),
    ),
    _topic(
        "tv_hoi_nga", "Dấu hỏi hay dấu ngã?", "Chính tả: dấu hỏi / dấu ngã", 2,
        "Nghĩ nghĩa của từ trong câu. Mẹo từ láy: tiếng kia có dấu huyền, dấu nặng thì đi với dấu ngã (mạnh mẽ, "
        "vội vã, rõ ràng); không dấu, dấu sắc thì đi với dấu hỏi (vui vẻ, nhỏ nhắn).",
        "Nhắc con mẹo từ láy “huyền – ngã – nặng, hỏi – không – sắc”: mạnh mẽ, vội vã; vui vẻ, nhỏ nhắn.",
        pick("tv_hoi_nga", (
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
    _topic(
        "tv_an_ang", "an hay ang?", "Chính tả: vần an / ang", 3,
        "Đọc chậm, nghe cuối tiếng: an kết thúc bằng n (bàn, làn), ang kết thúc bằng ng (bàng, làng). "
        "Nghĩ nghĩa của từ để chọn đúng nhé.",
        "Cùng con đọc chậm từng cặp bàn – bàng, làn – làng và đặt câu với mỗi từ.",
        pick("tv_an_ang", (
            ("Cây _ trước sân trường đã ra lá.", "bàng", "bàn"), ("Em ngồi vào _ học.", "bàn", "bàng"),
            ("Lá cờ đỏ sao _.", "vàng", "vàn"), ("Ngôi _ có cây đa cổ thụ.", "làng", "làn"),
            ("Mẹ xách _ đi chợ.", "làn", "làng"), ("Đêm trăng rất _.", "sáng", "sán"),
            ("Chị _ cá cho bữa trưa.", "rán", "ráng"), ("Bé vẽ con thuyền trên _ nước.", "làn", "làng"),
        )),
    ),
    _topic(
        "tv_at_ac", "at hay ac?", "Chính tả: vần at / ac", 3,
        "Đọc chậm, nghe cuối tiếng: at kết thúc bằng t (hát, bát), ac kết thúc bằng c (bác, các). "
        "Nghĩ nghĩa của từ để chọn đúng nhé.",
        "Cùng con đọc chậm từng cặp bát – bác, nhạt – nhạc và đặt câu với mỗi từ.",
        pick("tv_at_ac", (
            ("Em thích _ bài Quê hương.", "hát", "hác"), ("Em rửa _ sau bữa ăn.", "bát", "bác"),
            ("_ em là anh của bố.", "Bác", "Bát"), ("Gió thổi rất _.", "mát", "mác"),
            ("Bãi _ ven biển trắng phau.", "cát", "các"), ("_ bạn ngồi ngay ngắn.", "Các", "Cát"),
            ("Tiếng _ vang lên rộn ràng.", "nhạc", "nhạt"), ("Canh này hơi _.", "nhạt", "nhạc"),
            ("Cánh đồng lúa _ ngát.", "bát", "bác"),
        )),
    ),
)

BANK = Bank("spelling", _TOPICS, unit="từ", error_code="spelling")
TOPICS: Dict[str, Topic] = BANK.topics
ITEMS: Dict[str, Item] = BANK.items
ERROR_CODE = BANK.error_code
is_skill = BANK.is_skill
topics_for_grade = BANK.topics_for_grade
rule_for = BANK.rule_for
build_session = BANK.build_session
mark = BANK.mark
message = BANK.message
earns_star = BANK.earns_star
