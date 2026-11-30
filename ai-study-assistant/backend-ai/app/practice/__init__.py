"""Luyện code — một chế độ học của trợ lý, dùng chung lõi AI: ngân hàng bài, chấm bài trong sandbox, chẩn đoán lỗi
+ gợi ý bậc thang bám tài liệu của người học (RAG, ``materials``), trình độ do RL điều chỉnh (``level``),
streak / huy hiệu, và pipeline multi-agent sinh đề (``app.practice.authoring``).

Nguyên tắc: mọi thứ mang tính đánh giá (verdict, streak, huy hiệu, trình độ) là code tất định, kiểm chứng được.
LLM chỉ dùng để DIỄN ĐẠT gợi ý và SOẠN NHÁP đề — đầu ra của nó luôn đi qua kiểm tra (sandbox, guard) trước khi dùng.
"""
