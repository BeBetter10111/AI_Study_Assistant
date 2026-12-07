"""Luyện từ và câu: kinds of words, kinds of sentences, punctuation, and words of the same / opposite meaning.

Topics follow the CT GDPT 2018 programme (lớp 1 has no luyện từ và câu of its own):
* lớp 2–3 — từ chỉ sự vật / hoạt động / đặc điểm; câu giới thiệu / câu nêu hoạt động / câu nêu đặc điểm;
* lớp 2+  — dấu chấm, dấu chấm hỏi, dấu chấm than; từ trái nghĩa;
* lớp 3+  — câu kể / câu hỏi / câu cảm / câu khiến; dấu phẩy; từ đồng nghĩa (gần nghĩa);
* lớp 4+  — danh từ / động từ / tính từ (instead of sự vật / hoạt động / đặc điểm, on the same kind of sentences).

Every item is a short sentence with the word in question marked (``*mèo*``) or a gap for the punctuation mark, so
the word is judged in its sentence, as at school. Items are written by hand, never by the LLM; **only append to the
lists** (ids are ``<topic>:<index>``). Sessions, marking and storage: app/kids/tv_practice.py.
"""
from __future__ import annotations

from typing import Dict

from app.kids.tv_practice import Bank, Item, Topic, fixed, pick

_KIND = ("sự vật", "hoạt động", "đặc điểm")
_POS = {"sự vật": "danh từ", "hoạt động": "động từ", "đặc điểm": "tính từ"}

# Sentences for the kinds of words: lớp 2–3 name the kind, lớp 4–5 the part of speech (same word, same sentence).
_WORD_ROWS = (
    ("Chú *mèo* nằm sưởi nắng.", "sự vật"),
    ("Bé *quét* nhà giúp mẹ.", "hoạt động"),
    ("Bông hoa hồng rất *thơm*.", "đặc điểm"),
    ("Em *đọc* truyện cho bà nghe.", "hoạt động"),
    ("Quả bóng của em màu *đỏ*.", "đặc điểm"),
    ("Mẹ mua cho em một chiếc *cặp* mới.", "sự vật"),
    ("Đàn chim *bay* qua cánh đồng.", "hoạt động"),
    ("Con đường đến trường rất *dài*.", "đặc điểm"),
    ("*Cô giáo* đang giảng bài.", "sự vật"),
    ("Các bạn *chạy* nhảy trên sân trường.", "hoạt động"),
    ("Bạn Lan rất *chăm chỉ*.", "đặc điểm"),
    ("Cây *bàng* trước cổng trường xanh tốt.", "sự vật"),
    ("Nước biển *mặn*.", "đặc điểm"),
    ("Bố *tưới* cây mỗi sáng.", "hoạt động"),
    ("Trên bàn có một quyển *vở*.", "sự vật"),
    ("Chú gà trống *gáy* vang.", "hoạt động"),
)
_POS_EXTRA = (
    ("Em rất yêu *quê hương*.", "danh từ"),
    ("Bạn ấy luôn *trung thực*.", "tính từ"),
    ("Chúng em *ôn tập* trước kì thi.", "động từ"),
    ("*Mùa xuân* đã về trên khắp bản làng.", "danh từ"),
    ("Em *yêu* bố mẹ.", "động từ"),
    ("Những ngôi sao lấp lánh trên bầu trời *rộng*.", "tính từ"),
)

_TOPICS = (
    Topic(
        "tv_word_kind", "Từ chỉ sự vật, hoạt động, đặc điểm", "Từ và câu: từ chỉ sự vật, hoạt động, đặc điểm", 2,
        "Từ chỉ sự vật: người, con vật, đồ vật, cây cối (cô giáo, mèo, cặp, cây bàng). Từ chỉ hoạt động: việc làm "
        "(quét, đọc, bay). Từ chỉ đặc điểm: màu sắc, hình dáng, mùi vị, tính nết (đỏ, dài, thơm, chăm chỉ).",
        "Chơi cùng con: bố mẹ nói một từ, con nói đó là từ chỉ sự vật, hoạt động hay đặc điểm. Gợi ý: hỏi “là "
        "ai, cái gì?”, “làm gì?”, “thế nào?”.",
        fixed("tv_word_kind", _KIND, _WORD_ROWS),
        mistake="nhầm từ chỉ sự vật, hoạt động, đặc điểm",
        ask="Từ in đậm là từ chỉ gì?", last_grade=3,
    ),
    Topic(
        "tv_sentence_23", "Câu giới thiệu, nêu hoạt động, nêu đặc điểm", "Từ và câu: kiểu câu (lớp 2–3)", 2,
        "Câu giới thiệu: Ai (cái gì) là gì? (Bố em là bác sĩ.) Câu nêu hoạt động: Ai làm gì? (Mẹ nấu cơm.) "
        "Câu nêu đặc điểm: Ai (cái gì) thế nào? (Bầu trời xanh ngắt.)",
        "Đọc một câu và hỏi con: câu này trả lời câu hỏi “là gì?”, “làm gì?” hay “thế nào?”.",
        fixed("tv_sentence_23", ("câu giới thiệu", "câu nêu hoạt động", "câu nêu đặc điểm"), (
            ("Bố em là bác sĩ.", "câu giới thiệu"),
            ("Mẹ đang nấu cơm.", "câu nêu hoạt động"),
            ("Bầu trời xanh ngắt.", "câu nêu đặc điểm"),
            ("Đây là bạn Minh, bạn thân của em.", "câu giới thiệu"),
            ("Các bạn nhỏ chơi kéo co.", "câu nêu hoạt động"),
            ("Chú cún nhà em rất ngoan.", "câu nêu đặc điểm"),
            ("Em là học sinh lớp Hai.", "câu giới thiệu"),
            ("Ông nội đọc báo.", "câu nêu hoạt động"),
            ("Hoa cúc vàng tươi.", "câu nêu đặc điểm"),
            ("Trường em là Trường Tiểu học Hoà Bình.", "câu giới thiệu"),
            ("Đàn vịt bơi trên ao.", "câu nêu hoạt động"),
            ("Bạn Hoa rất hiền.", "câu nêu đặc điểm"),
        )),
        mistake="nhầm kiểu câu (giới thiệu, nêu hoạt động, nêu đặc điểm)",
        ask="Đây là câu gì?", last_grade=3,
    ),
    Topic(
        "tv_punct_end", "Dấu chấm, chấm hỏi, chấm than", "Từ và câu: dấu chấm, chấm hỏi, chấm than", 2,
        "Câu kể kết thúc bằng dấu chấm (.). Câu hỏi kết thúc bằng dấu chấm hỏi (?). Câu bộc lộ cảm xúc (ôi, chà, "
        "quá) kết thúc bằng dấu chấm than (!).",
        "Khi con đọc, nhắc con lên giọng ở câu hỏi và đọc thật vui ở câu có dấu chấm than, để con nghe ra dấu câu.",
        fixed("tv_punct_end", (".", "?", "!"), (
            ("Bạn tên là gì_", "?"),
            ("Em học lớp Hai_", "."),
            ("Ôi, con diều to quá_", "!"),
            ("Nhà bạn ở đâu_", "?"),
            ("Sáng nay em dậy sớm_", "."),
            ("Chà, bông hoa đẹp quá_", "!"),
            ("Bạn có thích đọc truyện không_", "?"),
            ("Mẹ em là giáo viên_", "."),
            ("Vui quá, mai được đi chơi rồi_", "!"),
            ("Vì sao lá cây màu xanh_", "?"),
            ("Con mèo đang ngủ_", "."),
            ("Bao giờ lớp mình đi tham quan_", "?"),
        )),
        mistake="dùng sai dấu chấm, chấm hỏi, chấm than",
        ask="Chọn dấu câu đúng cho cuối câu.",
    ),
    Topic(
        "tv_antonym", "Từ trái nghĩa", "Từ và câu: từ trái nghĩa", 2,
        "Từ trái nghĩa là từ có nghĩa ngược nhau: cao – thấp, to – nhỏ, nóng – lạnh, vui – buồn.",
        "Chơi “nói ngược” cùng con: bố mẹ nói “cao”, con nói “thấp”; “sạch” – “bẩn”…",
        pick("tv_antonym", (
            ("ngọn núi *cao*", "thấp", "to", "xa"),
            ("chú voi *to*", "nhỏ", "khoẻ", "cao"),
            ("trời *nóng*", "lạnh", "nắng", "khô"),
            ("sợi dây *dài*", "ngắn", "mảnh", "to"),
            ("bạn ấy *chăm chỉ*", "lười biếng", "ngoan ngoãn", "thông minh"),
            ("nước *sạch*", "bẩn", "trong", "mát"),
            ("con đường *rộng*", "hẹp", "dài", "đẹp"),
            ("bạn nhỏ *vui*", "buồn", "cười", "khoẻ"),
            ("chiếc cặp *mới*", "cũ", "đẹp", "to"),
            ("đi *nhanh*", "chậm", "xa", "vội"),
            ("trời *sáng*", "tối", "nắng", "trong"),
            ("chú chó *hiền*", "dữ", "ngoan", "tốt"),
        )),
        mistake="chưa tìm đúng từ trái nghĩa",
        ask="Từ nào trái nghĩa với từ in đậm?",
    ),
    Topic(
        "tv_sentence_kind", "Câu kể, câu hỏi, câu cảm, câu khiến", "Từ và câu: câu kể, hỏi, cảm, khiến", 3,
        "Câu kể: kể, tả, giới thiệu, cuối câu có dấu chấm. Câu hỏi: để hỏi, cuối câu có dấu chấm hỏi. Câu cảm: "
        "bộc lộ cảm xúc (ôi, chà, quá, thật), cuối câu có dấu chấm than. Câu khiến: yêu cầu, đề nghị (hãy, đừng, "
        "chớ, nào).",
        "Cùng con đặt câu theo từng kiểu về một việc trong nhà: kể (Mẹ nấu cơm.), hỏi (Mẹ nấu món gì?), "
        "cảm (Ôi, thơm quá!), khiến (Con hãy dọn bàn nhé.).",
        fixed("tv_sentence_kind", ("câu kể", "câu hỏi", "câu cảm", "câu khiến"), (
            ("Hôm nay lớp em đi tham quan.", "câu kể"),
            ("Bạn đã làm bài tập chưa?", "câu hỏi"),
            ("Ôi, bông hoa đẹp quá!", "câu cảm"),
            ("Em hãy đóng cửa sổ lại.", "câu khiến"),
            ("Mấy giờ chúng ta đi học?", "câu hỏi"),
            ("Chà, chiếc diều bay cao thật!", "câu cảm"),
            ("Các em hãy giữ trật tự!", "câu khiến"),
            ("Mẹ em làm việc ở bệnh viện.", "câu kể"),
            ("Đừng chạy ngoài hành lang!", "câu khiến"),
            ("Sao hôm nay trời nhiều mây thế?", "câu hỏi"),
            ("Ồ, bạn vẽ đẹp quá!", "câu cảm"),
            ("Con mèo đang ngủ trên mái nhà.", "câu kể"),
        )),
        mistake="nhầm câu kể, câu hỏi, câu cảm, câu khiến",
        ask="Đây là câu gì?",
    ),
    Topic(
        "tv_comma", "Dấu phẩy hay dấu chấm?", "Từ và câu: dấu phẩy", 3,
        "Dấu phẩy ngăn cách các từ cùng loại (cam, quýt và bưởi) và ngăn phần chỉ thời gian, nơi chốn, nguyên nhân "
        "với phần chính của câu (Sáng nay, em…). Hết một câu thì dùng dấu chấm, chữ sau viết hoa.",
        "Khi con đọc, nhắc con ngắt hơi ở dấu phẩy và nghỉ lâu hơn ở dấu chấm.",
        fixed("tv_comma", (",", "."), (
            ("Vườn nhà em có cam_ quýt và bưởi.", ","),
            ("Sáng nay_ em dậy rất sớm.", ","),
            ("Trời đã tối_ Đèn đường bật sáng.", "."),
            ("Lan_ Hoa và Mai là bạn thân.", ","),
            ("Vì trời mưa_ em mang theo áo mưa.", ","),
            ("Mùa xuân đến_ Cây cối đâm chồi nảy lộc.", "."),
            ("Mẹ mua táo_ cam và nho.", ","),
            ("Trong lớp_ các bạn chăm chú nghe giảng.", ","),
            ("Em ăn sáng xong_ Em đi học.", "."),
            ("Bút chì_ thước kẻ và tẩy nằm gọn trong hộp.", ","),
        )),
        mistake="đặt sai dấu phẩy",
        ask="Chọn dấu đúng cho chỗ trống.",
    ),
    Topic(
        "tv_synonym", "Từ đồng nghĩa", "Từ và câu: từ đồng nghĩa", 3,
        "Từ đồng nghĩa là từ có nghĩa giống hoặc gần giống nhau: chăm chỉ – siêng năng, to – lớn, mẹ – má.",
        "Chơi “tìm bạn cho từ”: bố mẹ nói một từ, con tìm từ cùng nghĩa (to – lớn, nhỏ – bé, chăm chỉ – siêng "
        "năng).",
        pick("tv_synonym", (
            ("Bạn Nam rất *chăm chỉ*.", "siêng năng", "thông minh", "vui vẻ"),
            ("Con voi rất *to*.", "lớn", "cao", "nặng"),
            ("Em *nhìn* lên bầu trời.", "trông", "nghe", "nói"),
            ("Bạn Hoa rất *xinh*.", "đẹp", "cao", "ngoan"),
            ("Chú bộ đội rất *dũng cảm*.", "gan dạ", "hiền lành", "chăm chỉ"),
            ("Em giúp *mẹ* nấu cơm.", "má", "bà", "chị"),
            ("Ngôi nhà rất *nhỏ*.", "bé", "thấp", "cũ"),
            ("Cô bé rất *thông minh*.", "sáng dạ", "chăm chỉ", "hiền lành"),
            ("Em yêu *Tổ quốc* Việt Nam.", "đất nước", "làng xóm", "thành phố"),
        )),
        mistake="chưa tìm đúng từ đồng nghĩa",
        ask="Từ nào cùng nghĩa với từ in đậm?",
    ),
    Topic(
        "tv_pos", "Danh từ, động từ, tính từ", "Từ và câu: danh từ, động từ, tính từ", 4,
        "Danh từ chỉ người, vật, hiện tượng, khái niệm (mèo, cô giáo, mùa xuân, quê hương). Động từ chỉ hoạt động, "
        "trạng thái (chạy, đọc, yêu). Tính từ chỉ đặc điểm, tính chất (đỏ, dài, chăm chỉ, trung thực).",
        "Đọc cùng con một đoạn ngắn, cùng gạch chân danh từ, động từ, tính từ bằng ba màu bút khác nhau.",
        fixed("tv_pos", tuple(_POS.values()),
              tuple((text, _POS[kind]) for text, kind in _WORD_ROWS) + _POS_EXTRA),
        mistake="nhầm danh từ, động từ, tính từ",
        ask="Từ in đậm là danh từ, động từ hay tính từ?",
    ),
)

BANK = Bank("words", _TOPICS, unit="câu", error_code="word_sentence")
TOPICS: Dict[str, Topic] = BANK.topics
ITEMS: Dict[str, Item] = BANK.items
