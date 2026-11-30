"""Pipeline multi-agent soạn đề (chạy nền, không bị ràng buộc độ trễ).

Các agent LLM chuyên biệt + một "công cụ" khách quan là SANDBOX:

    Author ──► Reference solver ──► Test designer ──► [sandbox: chạy lời giải mẫu trên mọi test]
                                                          │
    Independent solver (chỉ đọc đề) ──► [sandbox] ──► so với lời giải mẫu ──► khác nhau? ──► Arbiter ──► sửa
                                                          │
                                                     Reviewer ──► lưu NHÁP chờ quản trị viên duyệt

Bộ điều phối là máy trạng thái tất định (``pipeline.ProblemPipeline``), không phải một LLM: agent không tự gọi
nhau, mọi kết luận "đúng/sai" đến từ việc chạy code thật. Đề sinh ra luôn ở trạng thái ``draft``.
"""
