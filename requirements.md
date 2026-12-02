# English 52-Week Tracker — Đặc tả yêu cầu hệ thống

## 1. Bối cảnh & mục tiêu

- **Người dùng:** kỹ sư phần mềm trình độ tiếng Anh trung cấp (≈ B1–B2).
- **Mục tiêu sau 52 tuần:** phỏng vấn tiếng Anh thành thạo (behavioral + technical/system design) và làm việc trực tiếp với khách hàng/đối tác Mỹ.
- **5 trụ cột phát triển đều:** Từ vựng chủ động (Active Vocabulary), Đọc hiểu (Reading), Viết thực chiến (Writing), Nghe hiểu (Listening), Nói & Phản xạ (Speaking).
- **Nhịp học:** 2 ca/ngày — **Sáng** = khối *nạp* (reading, vocab, listening), **Tối** = khối *xuất* (writing, speaking); **Chủ Nhật** = bài test + tự chấm điểm + điều chỉnh nhánh cho tuần sau.

## 2. Định hướng kỹ thuật

- Công cụ dòng lệnh (CLI) chạy local, **Python 3.8+** và **SQLite**.
- **Zero external dependencies:** chỉ dùng thư viện chuẩn (`sqlite3`, `argparse`, `json`, `datetime`, `pathlib`, `typing`, `os`, `sys`).
- Dữ liệu: `data/study_tracker.db` (tự sinh) và `data/syllabus_52_weeks.json` (giáo trình).

## 3. Yêu cầu chức năng

### FR-01 — Quản lý giáo trình 52 tuần & trạng thái
- Lần chạy đầu tiên tự tạo `data/study_tracker.db` và nạp `data/syllabus_52_weeks.json` bằng `INSERT OR IGNORE` (không ghi đè tiến độ cũ). Từ vựng mục tiêu của mỗi tuần cũng được nạp vào bảng `vocabulary`.
- Xem chi tiết tuần: phase, title, focus, sources, tasks, sunday_test, danh sách từ vựng, 10 phiên học gần nhất, kết quả đánh giá Chủ Nhật (nếu có).
- Trạng thái tuần: `pending → in_progress → completed` (có thể đặt thủ công).
- **Tuần hiện tại** = tuần `in_progress` nhỏ nhất; nếu không có thì tuần `pending` nhỏ nhất; nếu đã xong hết thì tuần 52.

### FR-02 — Ghi nhận ca học Sáng – Tối (`daily_logs`)
- Trường: ngày (`YYYY-MM-DD`), tuần (1..52), ca (`morning`/`evening`), thời lượng (`minutes > 0`), kỹ năng (tập con của `vocab,reading,writing,listening,speaking`), ghi chú.
- Ca Sáng khuyến nghị `reading,vocab,listening`; ca Tối khuyến nghị `writing,speaking` — CLI hiển thị gợi ý (không chặn) khi lệch khối.
- Ghi log vào một tuần `pending` sẽ tự chuyển tuần đó sang `in_progress`.

### FR-03 — Từ vựng chủ động (`vocabulary`)
- Trường: cụm từ, nghĩa tiếng Việt, câu ví dụ, tuần, `times_used`, `mastered`.
- Chống trùng không phân biệt hoa/thường (unique index trên `LOWER(phrase)`); thêm lại cụm đã có sẽ cập nhật nghĩa/ví dụ.
- Tra cứu theo ID hoặc cụm từ. Khi `times_used >= 3` → tự đặt `mastered = 1`.

### FR-04 — Chấm điểm Chủ Nhật & điều chỉnh nhánh (`weekly_reviews`)
- Điểm 5 kỹ năng thang **1.0 – 5.0**; tính điểm trung bình và `weakest_skill`.
- Lưu đánh giá (chấm lại cùng tuần sẽ ghi đè), đánh dấu tuần `completed`, mở khóa tuần kế tiếp sang `in_progress`.
- Sinh `adjustment_branch` theo thứ tự ưu tiên:

| Thứ tự | Điều kiện | Nhánh | Khuyến nghị |
|---|---|---|---|
| 1 | Mọi kỹ năng ≥ 3.5 | **D - Scale Up** | Phản xạ khi bị ngắt lời, drill-down nhiều tầng, mock interview 1-1 trên Pramp |
| 2 | Listening hoặc Speaking < 3.0 | **A - Audio/Speech Fix** | Tối đa 2 cụm mới/ngày; 70% ca sáng cho dictation & shadowing 0.85x; kiểm tra phát âm bằng transcript Otter.ai |
| 3 | Writing < 3.0 | **C-Write - Writing & Structure** | Kết luận ở câu đầu (BLUF/PREP); bản cập nhật 100–150 từ; rà ngữ pháp, độ súc tích |
| 4 | Reading < 3.0 | **R - Reading & Context** | 15 phút/sáng đọc specs, JDs, bài kỹ thuật; nhặt 4–5 collocations |
| 5 | Còn lại | **B/C - Fluency & Structure** | Bỏ đọc kịch bản; nói theo khung 4/3/2; dàn ý tối đa 3 từ khóa |

### FR-05 — Thống kê & chuỗi ngày học (`stats`)
- Tổng thời gian (phút, giờ), số phiên, số ngày có học, phút theo ca sáng/tối, số phiên theo kỹ năng.
- Số tuần hoàn thành (`completed/52`), tuần hiện tại.
- **Streak:** số ngày học liên tục kết thúc ở hôm nay, hoặc hôm qua nếu hôm nay chưa học.
- Số từ vựng: tổng, đã dùng, đã mastered; kế hoạch điều chỉnh gần nhất.

## 4. Giao diện dòng lệnh

| Lệnh | Mô tả |
|---|---|
| `week [-w N]` | Xem tuần hiện tại hoặc tuần N |
| `set-week <N> <pending\|in_progress\|completed>` | Đặt trạng thái tuần |
| `log --session <morning\|evening> --minutes M --skills S [-w N] [--date YYYY-MM-DD] [--notes "..."]` | Ghi phiên học |
| `vocab-add "<phrase>" [--meaning ..] [--example ..] [-w N] [--used]` | Thêm/cập nhật từ vựng |
| `vocab-use "<id hoặc cụm từ>"` | Tăng số lần dùng thêm 1 |
| `vocab-list [-w N] [--unmastered]` | Liệt kê từ vựng |
| `review [-w N] --vocab V --reading R --writing W --listening L --speaking S [--notes ..]` | Lưu điểm Chủ Nhật, nhận nhánh điều chỉnh |
| `stats` | Báo cáo tổng hợp |

Mã thoát: `0` thành công, `2` lỗi dữ liệu đầu vào (thông báo ra stderr).

## 5. Mô hình dữ liệu

- `weeks(week_number PK 1..52, phase, title, focus, sources JSON, tasks JSON, sunday_test, status CHECK, started_at, completed_at)`
- `daily_logs(id, log_date CHECK định dạng, week_number FK, session CHECK, minutes CHECK > 0, skills, notes, created_at)`
- `vocabulary(id, phrase, meaning, example, week_number FK, times_used CHECK ≥ 0, mastered CHECK 0/1, created_at, last_used_at)` + unique index `LOWER(phrase)`
- `weekly_reviews(id, week_number FK UNIQUE, review_date, 5 điểm CHECK 1.0–5.0, average_score, weakest_skill CHECK, adjustment_branch, recommendation, notes, created_at)`

## 6. Yêu cầu phi chức năng

- `PRAGMA foreign_keys = ON;` trên mọi kết nối.
- Mọi thao tác ghi bọc trong transaction (`with conn:`).
- Ràng buộc toàn vẹn bằng `CHECK` trực tiếp trong schema; kiểm tra thêm ở tầng ứng dụng để báo lỗi tiếng Việt dễ hiểu.
- Hiển thị UTF-8 (tự cấu hình stdout trên Windows).
- Có thể đổi đường dẫn DB/giáo trình qua biến môi trường `ENGLISH_TRACKER_DB`, `ENGLISH_TRACKER_SYLLABUS`.
- Kiểm thử bằng `unittest` (thư viện chuẩn): `python3 -m unittest discover -s tests`.

## 7. Giáo trình 52 tuần (tóm tắt)

| Giai đoạn | Tuần | Trọng tâm |
|---|---|---|
| Q1 - Foundation | 1–13 | Phát âm (ending sounds, TH/R/L, trọng âm, nối âm, ngữ điệu), giới thiệu bản thân, workflow, kiến trúc, stand-up, status update, bug report, postmortem |
| Q2 - Structure & Client | 14–26 | PREP, câu hỏi làm rõ, edge cases, báo rủi ro, ước lượng, STAR có số liệu, trade-offs/ADR, bảo vệ chất lượng kỹ thuật, code review, demo |
| Q3 - Deep Interview | 27–39 | Disagree & commit, nhận lỗi, câu giờ & cấu trúc ý, giả định/ràng buộc, ROI, system design, drill-down, xử lý ngắt lời, mock interview 45 phút |
| Q4 - Client & Negotiation | 40–52 | Scope creep, polite pushback, phased rollout, small talk, điều phối họp, action items, BLUF, CV, elevator pitch 60s, đàm phán offer, kế hoạch 30-60-90 |

Mỗi tuần gồm: 5 cụm từ mục tiêu (kèm nghĩa), 2 nguồn học liệu, 5 bài tập (3 ca sáng + 2 ca tối, phủ đủ 5 kỹ năng) và tiêu chí bài test Chủ Nhật đo được.
