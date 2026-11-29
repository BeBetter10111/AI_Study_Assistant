"""Phòng luyện lập trình của CLB: ngân hàng bài, chấm bài trong sandbox, chẩn đoán lỗi + gợi ý bậc thang,
streak / xu / huy hiệu, và pipeline multi-agent sinh đề (``app.practice.authoring``).

Nguyên tắc: mọi thứ liên quan đến ĐIỂM (verdict, streak, xu, huy hiệu) là code tất định, kiểm chứng được.
LLM chỉ dùng để DIỄN ĐẠT gợi ý và SOẠN NHÁP đề — đầu ra của nó luôn đi qua kiểm tra (sandbox, guard) trước khi dùng.
"""
