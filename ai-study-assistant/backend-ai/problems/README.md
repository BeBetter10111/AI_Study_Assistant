# Ngân hàng bài viết tay

Mỗi file `*.json` là một đề. Nhập vào DB (đáp án được sinh bằng cách **chạy lời giải mẫu trong judge**):

```bash
docker compose exec practice-worker python -m scripts.seed_problems problems/ --publish
```

Chạy lại an toàn: đề trùng `slug` được cập nhật và sinh lại test.

## Định dạng

| Trường | Bắt buộc | Ghi chú |
|---|---|---|
| `slug` | ✓ | `chu-thuong-gach-noi`, duy nhất |
| `title`, `statement_md` | ✓ | Markdown; `$x$` được hiển thị nghiêng |
| `difficulty` | ✓ | `easy` · `medium` · `hard` (xu: 10 · 20 · 40) |
| `input_format`, `output_format`, `constraints_md` | | |
| `topics` | | danh sách tag, ví dụ `["mang", "quy-hoach-dong"]` |
| `time_limit_ms`, `memory_mb` | | mặc định 1000 ms / 256 MB |
| `checker` | | `tokens` (mặc định) · `exact` · `float:1e-6` |
| `reference_solution` | ✓ | Python 3, chỉ thư viện chuẩn, đọc stdin / in stdout |
| `generator` | | `def generate(rng, size) -> str` — sinh input ngẫu nhiên hợp lệ; dùng cho `random_tests` **và** để tìm phản ví dụ nhỏ nhất ở gợi ý bậc 3 |
| `tests` | ✓ | `[{"input", "tag", "is_sample", "expected"?}]`, ít nhất một `is_sample: true`. `expected` (nếu có) dùng để **kiểm tra** lời giải mẫu |
| `random_tests` | | `[{"size": 200000, "count": 2, "tag": "large"}]` — cần `generator` |

Tag test dùng cho chẩn đoán: `sample`, `basic`, `edge`, `min`, `max`, `single`, `zero`, `negative`, `special`
(nhóm "biên") và `large`, `random`. Nên có 8–15 test, trong đó ít nhất 2 test biên và 1 test lớn — test lớn là thứ
phân biệt thuật toán O(n²) với O(n).

Đề do AI soạn (`POST /api/practice/admin/generate`) đi qua cùng bước kiểm tra này và luôn được lưu ở trạng thái
`draft` cho Ban duyệt.
