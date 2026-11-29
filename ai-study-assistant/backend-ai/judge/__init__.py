"""Judge service: chạy code KHÔNG tin cậy (bài nộp, lời giải/generator do AI viết) trong sandbox.

Gói này cố ý TỰ CHỨA — không import gì từ ``app`` — để image ``Dockerfile.judge`` chỉ cần copy thư mục
``judge/`` (không có secret DB, không có model AI). Backend gọi nó qua HTTP (``app.practice.judge_client``);
trong test/dev không có nsjail, backend import thẳng ``judge.runner`` với runner ``subprocess``.

Judge CHỈ chạy code và báo kết quả thô (OK/TLE/MLE/RE/OLE + stdout). Việc so đáp án, ra verdict và chẩn đoán
nằm ở backend (``app.practice.checker`` / ``app.practice.diagnosis``) để judge giữ đơn giản và dễ kiểm chứng.
"""
