"""Đọc hiểu: short passages for each grade, each with questions that train one reading skill each.

Reading questions at primary school (CT GDPT 2018) ask the child to
* find a detail the text states (``tv_read_detail``),
* understand a word or an image in context (``tv_read_word``),
* grasp what the text is about (``tv_read_main``),
* infer what the text does not say outright — why, what it shows (``tv_read_infer``).
These are the four "topics" here, so the parent's report says which skill is weak ("con hay bỏ sót chi tiết"),
not only that reading is.

Passages are original (not copied from textbooks), written for the grade's reading length: a few sentences in lớp 1,
a short story or description in lớp 2–3, a story or an informative text in lớp 4–5. Questions are multiple choice,
in reading order. A question about a stated detail carries its ``evidence``: the sentence of the passage that
answers it, highlighted after a wrong answer so the child learns to look back in the text instead of guessing.

A session is one passage with all its questions (app/api/endpoints/kids_vietnamese.py): unread passages of the
learner's grade first, then of lower grades, then passages with questions missed and not put right, then the one read
longest ago. Answers are marked and stored like the other Tiếng Việt practice (app/kids/tv_practice.py); an item id
is ``<passage id>:<question index>``, so **only append** passages and questions.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from app.kids.tv_practice import Bank, Item, Topic, missed_lately

KINDS = {
    "tv_read_detail": ("Tìm chi tiết trong bài", "Đọc hiểu: tìm chi tiết", "bỏ sót chi tiết trong bài",
                       "Tìm lại câu trong bài có chứa câu trả lời rồi mới chọn nhé.",
                       "Khi con đọc truyện, hỏi con “ai, ở đâu, làm gì, khi nào?” và nhờ con chỉ vào câu trong bài "
                       "có câu trả lời."),
    "tv_read_word": ("Hiểu nghĩa từ ngữ", "Đọc hiểu: hiểu nghĩa từ ngữ", "chưa hiểu nghĩa từ ngữ trong bài",
                     "Đọc lại câu có từ đó, thử thay từ ấy bằng từng đáp án xem câu nào vẫn đúng nghĩa.",
                     "Khi gặp từ mới, cùng con đoán nghĩa từ câu văn trước, rồi tra từ điển để kiểm tra."),
    "tv_read_main": ("Hiểu ý chính", "Đọc hiểu: nắm ý chính", "chưa nắm được ý chính của bài",
                     "Hỏi mình: cả bài nói về ai hoặc cái gì là chính? Đáp án đúng phải nói được cả bài, không chỉ "
                     "một câu.",
                     "Đọc xong, nhờ con kể lại bài bằng một câu và đặt tên khác cho bài."),
    "tv_read_infer": ("Suy luận", "Đọc hiểu: suy luận", "chưa suy luận được điều bài muốn nói",
                      "Bài không nói thẳng ra, em dựa vào những gì nhân vật làm và nói để đoán nhé.",
                      "Hỏi con “vì sao?”, “điều đó cho thấy gì?” về việc làm của nhân vật, và để con giải thích "
                      "bằng lời của mình."),
}


@dataclass(frozen=True)
class Passage:
    id: str
    grade: int
    title: str
    text: str
    questions: Tuple[Item, ...]
    evidence: Tuple[Optional[str], ...]     # per question: the sentence that answers it (detail questions)


def _passage(pid: str, grade: int, title: str, text: str,
             questions: Sequence[Tuple[str, str, Sequence[str], Optional[str]]]) -> Passage:
    """questions: (kind, question, (right, wrong, ...), evidence or None)."""
    items, evidence = [], []
    for i, (kind, ask, options, ev) in enumerate(questions):
        assert kind in KINDS and len(set(options)) == len(options) >= 3, (pid, ask)
        assert ev is None or ev in text, (pid, ask)
        items.append(Item(f"{pid}:{i}", kind, ask, tuple(options), options[0]))
        evidence.append(ev)
    return Passage(pid, grade, title, text, tuple(items), tuple(evidence))


D, W, M, I = "tv_read_detail", "tv_read_word", "tv_read_main", "tv_read_infer"

_PASSAGES = (
    # --- lớp 1 ------------------------------------------------------------------------------------------------------
    _passage("rd_meo_tam_the", 1, "Chú mèo tam thể", (
        "Bé Na có một chú mèo tam thể. Mèo có bộ lông mượt và đôi mắt tròn xoe. Mỗi sáng, mèo ngồi bên cửa tiễn Na "
        "đi học. Chiều về, mèo chạy ra đón Na, kêu meo meo."), (
        (D, "Chú mèo của bé Na có bộ lông thế nào?", ("mượt", "xù", "ướt"),
         "Mèo có bộ lông mượt và đôi mắt tròn xoe."),
        (D, "Mỗi sáng, mèo làm gì?", ("ngồi bên cửa tiễn Na đi học", "đi bắt chuột", "ngủ trên ghế"),
         "Mỗi sáng, mèo ngồi bên cửa tiễn Na đi học."),
        (M, "Bài đọc kể về ai?", ("chú mèo của bé Na", "chú chó của bé Na", "cô giáo của bé Na"), None),
    )),
    _passage("rd_vuon_rau", 1, "Vườn rau của bà", (
        "Bà em có một vườn rau nhỏ. Trong vườn có rau cải, rau muống và mấy luống hành. Sáng nào bà cũng tưới rau. "
        "Em thích giúp bà nhổ cỏ cho vườn rau xanh tốt."), (
        (D, "Trong vườn của bà có những gì?", ("rau cải, rau muống và hành", "bắp cải và cà rốt",
                                                "su hào và cà chua"),
         "Trong vườn có rau cải, rau muống và mấy luống hành."),
        (D, "Sáng nào bà cũng làm gì?", ("tưới rau", "đi chợ", "nấu cơm"), "Sáng nào bà cũng tưới rau."),
        (D, "Em thích giúp bà việc gì?", ("nhổ cỏ", "tưới rau", "hái quả"),
         "Em thích giúp bà nhổ cỏ cho vườn rau xanh tốt."),
        (M, "Bài đọc nói về gì?", ("vườn rau của bà", "vườn hoa của mẹ", "cánh đồng lúa"), None),
    )),
    # --- lớp 2 ------------------------------------------------------------------------------------------------------
    _passage("rd_cay_bang", 2, "Cây bàng sân trường", (
        "Giữa sân trường em có một cây bàng rất to. Mùa xuân, cây bàng nảy những chồi non xanh biếc. Mùa hè, tán lá "
        "xoè rộng như chiếc ô khổng lồ che mát cả góc sân. Giờ ra chơi, chúng em thường ngồi dưới gốc bàng đọc "
        "truyện và chơi trò chơi. Sang thu, lá bàng chuyển sang màu đỏ rồi rụng dần. Em rất yêu cây bàng, người bạn "
        "thân thiết của chúng em."), (
        (D, "Mùa hè, tán lá bàng được so sánh với gì?", ("chiếc ô khổng lồ", "mái nhà", "đám mây"),
         "Mùa hè, tán lá xoè rộng như chiếc ô khổng lồ che mát cả góc sân."),
        (D, "Giờ ra chơi, các bạn làm gì dưới gốc bàng?", ("đọc truyện và chơi trò chơi", "ăn trưa", "ngủ trưa"),
         "Giờ ra chơi, chúng em thường ngồi dưới gốc bàng đọc truyện và chơi trò chơi."),
        (W, "Chồi non “xanh biếc” là chồi non có màu xanh thế nào?",
         ("xanh tươi và trong, rất đẹp", "xanh nhạt, héo úa", "xanh đen, tối màu"), None),
        (M, "Bài đọc nói về điều gì?", ("cây bàng ở sân trường qua các mùa", "một buổi học trong lớp",
                                       "chuyến đi chơi xa của lớp em"), None),
    )),
    _passage("rd_ga_me", 2, "Gà mẹ và đàn con", (
        "Gà mẹ dẫn đàn con ra vườn kiếm ăn. Đàn gà con lông vàng như tơ, chạy lon ton theo mẹ. Gà mẹ bới đất tìm "
        "giun rồi cục cục gọi con đến ăn. Bỗng một con diều hâu bay lượn trên trời. Gà mẹ xù lông, dang rộng đôi "
        "cánh. Đàn con chạy ngay vào nấp dưới cánh mẹ. Diều hâu bay đi, cả đàn lại vui vẻ kiếm ăn."), (
        (D, "Lông của đàn gà con thế nào?", ("vàng như tơ", "đen nhánh", "trắng như bông"),
         "Đàn gà con lông vàng như tơ, chạy lon ton theo mẹ."),
        (D, "Khi thấy diều hâu, gà mẹ làm gì?", ("xù lông, dang rộng đôi cánh", "bay lên đuổi diều hâu",
                                                 "chạy trốn một mình"),
         "Gà mẹ xù lông, dang rộng đôi cánh."),
        (W, "Từ “lon ton” tả dáng chạy thế nào?", ("bước ngắn, nhanh, trông nhỏ nhắn", "chậm chạp, nặng nề",
                                                    "bay vút lên cao"), None),
        (M, "Bài đọc cho em thấy gà mẹ thế nào?", ("rất thương và bảo vệ đàn con", "rất lười biếng",
                                                    "không quan tâm đến đàn con"), None),
    )),
    # --- lớp 3 ------------------------------------------------------------------------------------------------------
    _passage("rd_chiec_but", 3, "Chiếc bút của Minh", (
        "Hôm ấy lớp em kiểm tra viết. Đến giờ làm bài, Hùng lục cặp mãi mà không thấy bút. Mặt Hùng đỏ bừng, bạn "
        "sắp khóc. Ngồi bên cạnh, Minh lặng lẽ lấy trong hộp ra chiếc bút còn lại của mình, đưa cho Hùng: “Cậu "
        "dùng đi, tớ có hai chiếc.” Hùng cảm ơn Minh rồi cặm cụi làm bài. Cuối buổi, cô giáo khen cả hai bạn: một "
        "bạn làm bài cẩn thận, một bạn biết giúp đỡ bạn bè."), (
        (D, "Vì sao Hùng sắp khóc?", ("vì không tìm thấy bút", "vì bị điểm kém", "vì bị bạn trêu"),
         "Đến giờ làm bài, Hùng lục cặp mãi mà không thấy bút."),
        (D, "Minh đã làm gì để giúp Hùng?", ("đưa cho Hùng chiếc bút còn lại của mình", "làm bài giúp Hùng",
                                             "báo cho cô giáo"),
         "Minh lặng lẽ lấy trong hộp ra chiếc bút còn lại của mình, đưa cho Hùng"),
        (W, "Từ “lặng lẽ” trong bài có nghĩa là gì?", ("không nói gì, không làm ồn", "rất vội vàng",
                                                       "ồn ào, vui vẻ"), None),
        (I, "Vì sao cô giáo khen Minh?", ("vì Minh biết giúp đỡ bạn", "vì Minh viết chữ đẹp nhất lớp",
                                          "vì Minh đến lớp sớm nhất"),
         "một bạn biết giúp đỡ bạn bè"),
        (M, "Câu chuyện muốn nói với em điều gì?", ("cần giúp đỡ bạn bè khi bạn gặp khó khăn",
                                                    "đi học phải mang thật nhiều bút",
                                                    "không nên nói chuyện trong giờ học"), None),
    )),
    _passage("rd_canh_dong", 3, "Cánh đồng quê em", (
        "Quê em có một cánh đồng lúa rộng mênh mông. Đầu mùa, lúa non xanh mướt như tấm thảm trải dài tới chân đê. "
        "Gió thổi, những làn sóng lúa nhấp nhô đuổi nhau. Đến mùa gặt, cả cánh đồng vàng óng. Bà con nô nức ra "
        "đồng, tiếng cười nói rộn ràng khắp nơi. Những chú cò trắng chao liệng trên ruộng như đang chung vui. Em yêu "
        "cánh đồng quê em, nơi đã nuôi lớn bao người."), (
        (D, "Lúa non được so sánh với gì?", ("tấm thảm", "dòng sông", "bầu trời"),
         "Đầu mùa, lúa non xanh mướt như tấm thảm trải dài tới chân đê."),
        (D, "Đến mùa gặt, cánh đồng có màu gì?", ("vàng óng", "xanh mướt", "nâu sẫm"),
         "Đến mùa gặt, cả cánh đồng vàng óng."),
        (W, "“Mênh mông” nghĩa là gì?", ("rộng lớn, nhìn không thấy hết", "nhỏ hẹp", "cao vút"), None),
        (I, "Hình ảnh cò trắng “như đang chung vui” cho thấy không khí mùa gặt thế nào?",
         ("vui tươi, nhộn nhịp", "buồn bã, vắng vẻ", "lạnh lẽo, im lặng"), None),
    )),
    # --- lớp 4 ------------------------------------------------------------------------------------------------------
    _passage("rd_cau_be_ve", 4, "Cậu bé thích vẽ", (
        "Tí rất thích vẽ nhưng nhà nghèo, không có giấy bút. Cậu nhặt những mẩu than trong bếp, vẽ lên nền gạch "
        "ngoài sân. Hôm thì cậu vẽ con trâu đang gặm cỏ, hôm thì vẽ đàn vịt bơi trên ao. Mỗi lần mưa xuống, tranh "
        "bị trôi sạch, Tí lại kiên nhẫn vẽ lại từ đầu. Một hôm, thầy giáo đi ngang qua, dừng lại ngắm rất lâu bức "
        "tranh con trâu. Thầy mỉm cười, tặng Tí một hộp bút màu và hẹn cậu đến học vẽ vào mỗi chiều chủ nhật. "
        "Nhiều năm sau, Tí trở thành một hoạ sĩ. Trong phòng tranh của anh, bức tranh được treo ở nơi trang trọng "
        "nhất là con trâu vẽ bằng than."), (
        (D, "Vì sao Tí vẽ bằng than lên nền gạch?", ("vì nhà nghèo, không có giấy bút",
                                                     "vì than vẽ đẹp hơn bút màu",
                                                     "vì thầy giáo bảo Tí làm thế"),
         "Tí rất thích vẽ nhưng nhà nghèo, không có giấy bút."),
        (W, "Từ “kiên nhẫn” trong bài có nghĩa là gì?", ("bền bỉ làm tiếp, không nản lòng", "nhanh nhẹn, khéo léo",
                                                         "buồn bã, chán nản"), None),
        (I, "Vì sao bức tranh con trâu vẽ bằng than được treo ở nơi trang trọng nhất?",
         ("vì nó nhắc anh nhớ những ngày đầu say mê vẽ và người thầy đã giúp mình",
          "vì đó là bức tranh to nhất", "vì tranh vẽ bằng than bán được nhiều tiền nhất"), None),
        (M, "Câu chuyện muốn nói điều gì?", ("say mê và kiên trì sẽ giúp ta thành công",
                                             "vẽ bằng than đẹp hơn vẽ bằng màu",
                                             "trẻ em không nên vẽ lên sân"), None),
    )),
    _passage("rd_ong_mat", 4, "Những chú ong mật", (
        "Ong mật sống thành đàn trong tổ. Mỗi đàn có một ong chúa, một ít ong đực và rất nhiều ong thợ. Ong thợ làm "
        "hầu hết mọi việc: bay đi hút mật hoa, xây tổ, chăm sóc ong non và canh giữ tổ. Khi tìm được một vườn hoa "
        "nhiều mật, ong thợ bay về tổ và “nhảy múa” theo những vòng đặc biệt để báo cho cả đàn biết đường bay tới. "
        "Nhờ ong bay từ hoa này sang hoa khác, phấn hoa được đưa đi khắp nơi, giúp cây kết quả. Vì vậy, ong mật "
        "không chỉ cho ta mật ngọt mà còn giúp cho mùa màng bội thu."), (
        (D, "Trong một đàn ong, loại ong nào nhiều nhất?", ("ong thợ", "ong chúa", "ong đực"),
         "Mỗi đàn có một ong chúa, một ít ong đực và rất nhiều ong thợ."),
        (D, "Ong thợ “nhảy múa” để làm gì?", ("để báo cho cả đàn biết đường tới vườn hoa", "để vui chơi",
                                               "để đuổi kẻ thù"),
         "ong thợ bay về tổ và “nhảy múa” theo những vòng đặc biệt để báo cho cả đàn biết đường bay tới."),
        (W, "“Bội thu” nghĩa là gì?", ("thu hoạch được nhiều hơn hẳn", "bị mất mùa", "gieo trồng muộn"), None),
        (M, "Đoạn cuối của bài nói về điều gì?", ("ong mật giúp cây kết quả, có ích cho mùa màng",
                                                  "ong mật rất nguy hiểm", "cách ong chúa đẻ trứng"), None),
    )),
    # --- lớp 5 ------------------------------------------------------------------------------------------------------
    _passage("rd_doi_xanh", 5, "Quả đồi xanh của bác Tư", (
        "Ngày bác Tư về nhận quả đồi trọc sau làng, ai cũng lắc đầu. Đất đồi bạc màu, mùa nắng thì nứt nẻ, mùa mưa "
        "thì xói lở thành từng rãnh sâu. Bác lặng lẽ đào hố, gánh từng gánh đất bùn dưới khe lên, trồng những cây "
        "keo, cây thông đầu tiên. Năm đầu, nắng hạn làm chết quá nửa số cây. Bác không nản, mùa mưa năm sau lại "
        "trồng dặm. Mười năm trôi qua, quả đồi trọc đã khoác tấm áo xanh. Chim chóc kéo nhau về làm tổ, con suối "
        "dưới chân đồi có nước quanh năm, mùa mưa làng không còn bị lũ cuốn đất như trước. Giờ đây, mỗi lần dẫn "
        "các cháu lên đồi, bác lại bảo: “Cây không tự mọc thành rừng. Rừng là mồ hôi và lòng kiên trì của con "
        "người.”"), (
        (D, "Vì sao lúc đầu ai cũng lắc đầu khi bác Tư nhận quả đồi?", ("vì đất đồi bạc màu, rất khó trồng cây",
                                                                       "vì quả đồi ở quá xa làng",
                                                                       "vì bác Tư không biết trồng cây"),
         "Đất đồi bạc màu, mùa nắng thì nứt nẻ, mùa mưa thì xói lở thành từng rãnh sâu."),
        (W, "“Quả đồi trọc đã khoác tấm áo xanh” nghĩa là gì?", ("quả đồi đã được cây xanh phủ kín",
                                                                 "người ta sơn quả đồi màu xanh",
                                                                 "quả đồi bị ngập nước"), None),
        (D, "Rừng trên đồi đã mang lại điều gì cho làng?", ("suối có nước quanh năm, làng hết bị lũ cuốn đất",
                                                           "làng có thêm nhiều nhà máy",
                                                           "đồi bị xói lở nhiều hơn"),
         "con suối dưới chân đồi có nước quanh năm, mùa mưa làng không còn bị lũ cuốn đất như trước."),
        (I, "Lời bác Tư ở cuối bài muốn nhắn nhủ điều gì?", ("muốn có rừng phải bền bỉ trồng và giữ gìn",
                                                            "cây tự mọc thành rừng", "trồng rừng rất dễ"), None),
        (M, "Nội dung chính của bài là gì?", ("nhờ kiên trì, bác Tư đã biến đồi trọc thành rừng xanh",
                                              "bác Tư đi tìm nguồn nước cho làng",
                                              "làng em hay bị lũ lụt"), None),
    )),
    _passage("rd_giot_nuoc", 5, "Hành trình của giọt nước", (
        "Mỗi khi trời nắng, nước ở sông, hồ, biển nóng lên và bốc hơi bay lên cao. Lên cao gặp không khí lạnh, hơi "
        "nước ngưng tụ lại thành những hạt nước rất nhỏ, tụ lại thành mây. Khi các hạt nước trong mây lớn dần và "
        "nặng lên, chúng rơi xuống thành mưa. Nước mưa chảy xuống suối, ra sông, rồi lại đổ ra biển. Cứ như thế, "
        "nước đi một vòng tuần hoàn không bao giờ dừng. Tuy vậy, nước ngọt mà con người dùng được chỉ chiếm một "
        "phần rất nhỏ trên Trái Đất. Vì thế, mỗi chúng ta cần tiết kiệm nước và giữ cho nguồn nước luôn sạch."), (
        (D, "Hơi nước gặp không khí lạnh trên cao thì thế nào?", ("ngưng tụ thành hạt nước nhỏ, tạo thành mây",
                                                                 "biến mất hoàn toàn",
                                                                 "rơi ngay xuống thành tuyết"),
         "Lên cao gặp không khí lạnh, hơi nước ngưng tụ lại thành những hạt nước rất nhỏ, tụ lại thành mây."),
        (W, "“Vòng tuần hoàn” trong bài có nghĩa là gì?", ("đi hết một vòng rồi lặp lại mãi", "chỉ xảy ra một lần",
                                                          "đi theo một đường thẳng"), None),
        (I, "Vì sao chúng ta cần tiết kiệm nước?", ("vì nước ngọt dùng được chỉ chiếm một phần rất nhỏ",
                                                    "vì trời sẽ không bao giờ mưa nữa", "vì biển sắp cạn"),
         "nước ngọt mà con người dùng được chỉ chiếm một phần rất nhỏ trên Trái Đất."),
        (M, "Bài đọc giúp em hiểu điều gì?", ("nước đi một vòng tuần hoàn, và cần giữ gìn nguồn nước",
                                              "cách làm mưa nhân tạo", "biển nào lớn nhất thế giới"), None),
    )),
)

PASSAGES: Dict[str, Passage] = {p.id: p for p in _PASSAGES}
assert len(PASSAGES) == len(_PASSAGES)

_TOPICS = tuple(
    Topic(code, title, label, min(p.grade for p in _PASSAGES if any(q.skill == code for q in p.questions)),
          rule, tip, tuple(q for p in _PASSAGES for q in p.questions if q.skill == code), mistake=mistake)
    for code, (title, label, mistake, rule, tip) in KINDS.items()
)
BANK = Bank("reading", _TOPICS, unit="câu", error_code="reading")
TOPICS: Dict[str, Topic] = BANK.topics
ITEMS: Dict[str, Item] = BANK.items


def passage_of(item_id: str) -> Optional[Passage]:
    return PASSAGES.get(item_id.split(":", 1)[0])


def evidence_for(item_id: str) -> Optional[str]:
    p = passage_of(item_id)
    if p is None:
        return None
    index = int(item_id.split(":", 1)[1])
    return p.evidence[index] if index < len(p.evidence) else None


def passages_for_grade(grade: int) -> List[Passage]:
    """Passages up to the learner's grade (cấp 2+: up to lớp 5), the grade's own first."""
    g = min(grade, 5)
    return sorted((p for p in _PASSAGES if p.grade <= g), key=lambda p: -p.grade)


def choose(grade: int, history: Sequence[Tuple[str, str, bool]] = (),
           rng: Optional[random.Random] = None) -> Passage:
    """Next passage: unread ones (own grade first), then ones with questions missed and not put right since, then
    the one read longest ago. ``history``: (skill, item id, is_correct), newest first."""
    rng = rng or random.Random()
    passages = passages_for_grade(grade)
    order = []                                   # passage ids, most recently read first
    for _, item_id, _ in history:
        pid = item_id.split(":", 1)[0]
        if pid not in order:
            order.append(pid)
    unread = [p for p in passages if p.id not in order]
    if unread:
        top = unread[0].grade
        return rng.choice([p for p in unread if p.grade == top])
    missed = {i.split(":", 1)[0] for i in missed_lately(history)}
    with_missed = [p for p in passages if p.id in missed and p.id != order[0]]
    if with_missed:
        return rng.choice(with_missed)
    by_age = sorted(passages, key=lambda p: -order.index(p.id))
    return by_age[0]
