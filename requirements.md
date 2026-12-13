# English 52-Week Tracker — Đặc tả yêu cầu hệ thống

## 1. Bối cảnh & mục tiêu

- **Người dùng:** kỹ sư phần mềm trình độ tiếng Anh trung cấp (≈ B1–B2).
- **Mục tiêu sau 52 tuần:** phỏng vấn tiếng Anh thành thạo (behavioral + technical/system design) và làm việc trực tiếp với khách hàng/đối tác Mỹ.
- **5 trụ cột phát triển đều:** Từ vựng chủ động (Active Vocabulary), Đọc hiểu (Reading), Viết thực chiến (Writing), Nghe hiểu (Listening), Nói & Phản xạ (Speaking).
- **Nhịp học:** 2 ca/ngày — **Sáng** = khối *nạp* (reading, vocab, listening), **Tối** = khối *xuất* (writing, speaking); **Chủ Nhật** = bài test + tự chấm điểm + điều chỉnh nhánh cho tuần sau.

## 2. Định hướng kỹ thuật

- **Web app render phía server** (Flask + Jinja2, chạy bằng gunicorn) deploy lên **Render**; giao diện responsive cho điện thoại & desktop, dark mode, không cần JavaScript để dùng được.
- **CLI** (`tracker.py`) dùng chung tầng dữ liệu, chỉ cần thư viện chuẩn Python.
- **SQLite** (WAL), file DB tự tạo khi chạy lần đầu, không commit vào git. Trên Render Free: đồng bộ lên Backblaze B2 (`dbsync.py`); trên gói trả phí có thể dùng Persistent Disk `/var/data`.
- Dữ liệu nội dung: `data/syllabus_52_weeks.json` — giáo trình, cấu trúc 2 ca học, nguồn học cố định, thang chấm điểm, mẫu prompt AI.

### 2.1 Giao diện web

| Trang | Chức năng |
|---|---|
| Hôm nay | Bài tập ca Sáng/Tối của tuần hiện tại, ghi nhận ca học 1 chạm, cụm từ cần dùng hôm nay (+1 dùng), nhánh điều chỉnh đang áp dụng, streak, biểu đồ 14 ngày, nhắc sao lưu, nhắc chấm điểm vào Chủ Nhật |
| Lộ trình | Lưới 52 tuần theo 4 giai đoạn, trạng thái, điểm TB, đánh dấu test tháng/quý |
| Tuần N | Bài tập, bài test & mốc đạt, từ vựng (tiến độ X/20), form chấm 5 trụ cột kèm rubric, prompt chấm điểm AI (copy), log gần nhất, đổi trạng thái |
| Từ vựng | Tìm kiếm, lọc theo tuần/trạng thái, thêm cụm tự nhặt, +1 dùng, xoá |
| Ôn tập | Quiz flashcard theo khoảng tuần (Nghĩa → Cụm hoặc ngược lại), tự chấm %, mốc 85% |
| Nhật ký | Ghi bù ngày đã qua, xem/xoá log |
| Hướng dẫn | Nhịp 2 ca, quy trình Chủ Nhật, mốc benchmark, rubric, nhánh điều chỉnh, kỹ thuật (dictation, shadowing, 4/3/2, PREP, STAR, BLUF) |
| Sao lưu | Tải `.db`/JSON, danh sách snapshot, chụp ngay, khôi phục (xác nhận bằng chữ KHÔI PHỤC) |

### 2.2 Bảo mật

- Đăng nhập bằng `APP_PASSWORD` (so sánh hằng thời gian), cookie phiên ký bằng `SECRET_KEY`, `HttpOnly`, `SameSite=Lax`, `Secure` trên Render.
- Chạy trên Render mà chưa đặt `APP_PASSWORD` → app từ chối phục vụ (503) thay vì để lộ dữ liệu.
- Mọi request POST kiểm tra CSRF token; tham số `next` chỉ chấp nhận đường dẫn nội bộ.

### 2.3 Lưu trữ & sao lưu

**Triển khai mặc định: Render Free + SQLite đồng bộ Backblaze B2 (`DB_SYNC=b2`).**
- Khởi động: tải `db/study_tracker.db` từ B2 (kiểm tra `integrity_check` + đủ bảng). Không có (404) → tạo mới và đẩy lên. Lỗi khác → dừng khởi động (không bao giờ tạo DB rỗng đè dữ liệu).
- Sau mỗi request POST thành công (trừ login/logout): chụp bản sao nhất quán và đẩy lên B2; lỗi → cảnh báo, đánh dấu `dirty`, tự thử lại ở request sau. Mỗi ngày thêm 1 bản `db/daily/study_tracker-YYYY-MM-DD.db`.
- Chống ghi đè: so sánh ETag trước khi `put`; nếu khác bản đã biết → lưu bản cục bộ vào `db/conflicts/`, nhận bản trên B2, cảnh báo người dùng.
- `DB_SYNC=b2` mà thiếu biến B2 → mọi trang trả 503 với hướng dẫn cấu hình.

- DB chỉ được tạo khi chưa tồn tại; nạp giáo trình theo kiểu upsert **nội dung** tuần + `INSERT OR IGNORE` cụm từ → không bao giờ ghi đè trạng thái, log, điểm, từ của người dùng.
- Migration schema tự động (`ALTER TABLE ADD COLUMN`) cho DB cũ.
- Snapshot tự động mỗi 24h bằng SQLite backup API, giữ `SNAPSHOT_KEEP` bản; snapshot an toàn trước mỗi lần khôi phục; file khôi phục được kiểm tra `integrity_check` và đủ bảng.
- Phương án thay thế (trả phí): Render Starter + Persistent Disk `/var/data` (xem DEPLOY.md, “Phương án B”).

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

### FR-06b — Đọc & Flashcard (`reading_notes`, cột `card_*` của `vocabulary`)
- Bài đọc: tiêu đề, link (http/https), số phút, ghi chú; từ nhặt khi đọc gắn với bài qua `vocabulary.source_id` (xoá bài không xoá từ/thẻ).
- Nhặt từ: cụm từ + nghĩa + câu ngữ cảnh; trùng cụm (không phân biệt hoa/thường) thì cập nhật, không nhân đôi; tự vào bộ thẻ, đến hạn ngay hôm nay.
- Một dòng `vocabulary` thuộc bộ thẻ khi `card_due IS NOT NULL`; lịch ôn: `card_interval`, `card_ease` (≥ 1.3), `card_reps`, `card_lapses`, `card_reviewed_at`.
- Ôn thẻ: 4 mức Quên(0)/Khó(1)/Nhớ(2)/Dễ(3); Quên đặt lại về hôm nay, các mức còn lại tăng khoảng cách (tối đa 365 ngày). Ôn thẻ **không** tính vào `times_used`/mastered (chỉ việc dùng thật mới tính).
- DB cũ được migrate tự động (ALTER TABLE) khi mở.

### FR-06 — Nghe: ghi chú & đánh dấu (`listening_notes`)
- Mỗi mục: tuần, ngày, nguồn (bắt buộc), link `http(s)`, số phút, loại (nghe hiểu/chép chính tả/shadowing/podcast/video/họp thật), ghi chú ý chính & câu nghe chưa ra, cụm từ mới, trạng thái **đã nghe/chưa nghe** (có thời điểm đánh dấu).
- Thêm sẵn ở trạng thái “chưa nghe” để làm danh sách cần nghe; trang Hôm nay hiện tối đa 5 mục cần nghe, tick 1 chạm.

### FR-07 — Nói: bài ghi âm (`recordings`) lưu trên Backblaze B2
- Upload file âm thanh (`mp3, m4a, aac, wav, ogg, opus, webm, flac, mp4, amr, 3gp`; tối đa `MAX_UPLOAD_MB`), kèm tuần, ngày, chủ đề/câu hỏi, ghi chú.
- Lưu trữ qua S3 API của Backblaze B2 (key `recordings/wNN/<thời gian>-<id>-<tên>.ext`); phát lại bằng link có chữ ký hạn 1 giờ (bucket private) hoặc `B2_CDN_URL` (bucket public/CDN). Chưa cấu hình B2 → lưu ở ổ đĩa và app tự phục vụ (hỗ trợ tua/Range).
- Ghi nhận cho mỗi bài: transcript (Otter.ai/Whisper), % Otter nhận đúng (0–100), tự chấm 1.0–5.0, nhận xét. Xoá bài nói xoá luôn file trên B2.

### FR-08 — Checklist bài tập tuần (`task_checks`)
- Mỗi bài tập ca Sáng (`m0..m2`), ca Tối (`e0..e1`) và bài test Chủ Nhật (`t0`) có thể đánh dấu đã làm/bỏ đánh dấu, hiển thị ở trang Hôm nay và trang Tuần.

### FR-03b — Ôn tập (Quiz)
- Sinh ngẫu nhiên N cụm (5–100) trong khoảng tuần chọn, có thể chỉ lấy cụm chưa mastered; hai chiều hỏi; tự đánh dấu và hiển thị % (mốc đạt 85%).

### FR-04 — Chấm điểm Chủ Nhật & điều chỉnh nhánh (`weekly_reviews`)
- Điểm 5 kỹ năng thang **1.0 – 5.0**; tính điểm trung bình và `weakest_skill`.
- Lưu đánh giá (chấm lại cùng tuần sẽ ghi đè), đánh dấu tuần `completed`, mở khóa tuần kế tiếp sang `in_progress`.
- **Mốc benchmark:** mỗi tuần có `test_type` (`weekly`/`monthly`/`quarter`/`final`) và `pass_score` tuỳ chọn. Test tháng/quý: đạt khi điểm TB ≥ mốc; Tốt nghiệp (tuần 52): đạt khi **mọi** kỹ năng ≥ 4.0. Mốc: T4 2.5 · T13 3.0 · T26 3.2 · T30 3.3 · T34 3.4 · T39 3.5 · T43 3.6 · T47 3.8 · T50 4.0 · T52 4.0.
- Thang chấm (rubric) 3 mức cho từng trụ cột và mẫu prompt chấm điểm AI được lấy từ giáo trình và hiển thị ngay trên form.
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

- `weeks(week_number PK 1..52, phase, title, focus, sources JSON, tasks JSON, sunday_test, vocab_target, test_type CHECK, pass_score CHECK 1–5, status CHECK, started_at, completed_at)`
- `daily_logs(id, log_date CHECK định dạng, week_number FK, session CHECK, minutes CHECK > 0, skills, notes, created_at)`
- `vocabulary(id, phrase, meaning, example, week_number FK, times_used CHECK ≥ 0, mastered CHECK 0/1, created_at, last_used_at)` + unique index `LOWER(phrase)`
- `recordings(id, week_number FK, rec_date, topic, storage CHECK local/b2, storage_key UNIQUE, filename, content_type, size_bytes, duration_sec, transcript, notes, otter_accuracy CHECK 0–100, self_score CHECK 1–5, created_at)`
- `listening_notes(id, week_number FK, note_date, source, url, minutes CHECK > 0, activity CHECK, notes, new_phrases, done CHECK 0/1, done_at, created_at)`
- `task_checks(week_number FK, task_key, done_at, PK(week_number, task_key))`
- `weekly_reviews(id, week_number FK UNIQUE, review_date, 5 điểm CHECK 1.0–5.0, average_score, weakest_skill CHECK, adjustment_branch, recommendation, notes, created_at)`

## 6. Yêu cầu phi chức năng

- `PRAGMA foreign_keys = ON;`, `journal_mode = WAL`, `busy_timeout` trên mọi kết nối; gunicorn 1 worker × 4 threads.
- Tầng dữ liệu (`db.py`) và CLI chỉ dùng thư viện chuẩn; web cần thêm Flask + gunicorn (`requirements.txt`).
- Mọi thao tác ghi bọc trong transaction (`with conn:`).
- Ràng buộc toàn vẹn bằng `CHECK` trực tiếp trong schema; kiểm tra thêm ở tầng ứng dụng để báo lỗi tiếng Việt dễ hiểu.
- Hiển thị UTF-8 (tự cấu hình stdout trên Windows).
- Có thể đổi đường dẫn DB/giáo trình qua biến môi trường `DATABASE_PATH` (hoặc `ENGLISH_TRACKER_DB`), `ENGLISH_TRACKER_SYLLABUS`; múi giờ qua `TZ`.
- Kiểm thử bằng `unittest`: `python3 -m unittest discover -s tests` (test web tự bỏ qua nếu chưa cài Flask).
- Endpoint `/healthz` cho health check của Render.

## 7. Giáo trình 52 tuần (tóm tắt)

Nguồn: *Lộ trình toàn diện 52 tuần: Từ vựng – Nghe – Nói – Đọc – Viết*. Mỗi ngày 2 ca 30–45 phút: **Sáng = Đọc (10–15') + Từ vựng (10') + Nghe (15–20')**, **Tối = Viết (15') + Nói (20–25') + Tự soi lỗi (5')**. Cụm từ học buổi sáng phải được dùng lại trong bài viết/nói buổi tối.

| Giai đoạn | Tuần | Trọng tâm | Test/Benchmark |
|---|---|---|---|
| Q1 – Nền tảng | 1–13 | Giới thiệu vai trò, phối hợp, quy trình, dự án, kiến trúc, tiến độ, sự cố & postmortem, hiệu năng; ngữ âm Mỹ (âm cuối, /θ/ /ð/ /r/ /l/, trọng âm, nối âm, giảm âm, ngữ điệu) | Tháng: T4 (≥2.5), T8 · Quý: T13 (≥3.0) |
| Q2 – Tư duy cấu trúc | 14–26 | PREP, làm rõ yêu cầu, edge cases & Given-When-Then, meeting recap, báo rủi ro, báo trễ hạn, STAR có số liệu, ADR/trade-off, bảo vệ chất lượng, phối hợp đa nhóm | Tháng: T17, T21 · Quý: T26 (≥3.2) |
| Q3 – Phỏng vấn chuyên sâu | 27–39 | Xung đột, nhận trách nhiệm, câu giờ, áp lực cao, giả định/ràng buộc (RFP), giá trị kinh doanh, system design, chuyển tầng Biz/Tech, drill-down 3 tầng, câu hỏi ngược, mock 45' | Tháng: T30 (≥3.3), T34 (≥3.4) · Quý: T39 (≥3.5) |
| Q4 – Đàm phán & Thực chiến | 40–52 | Scope creep, pushback, phased delivery, đồng thuận, small talk, điều phối họp, BLUF, CV/LinkedIn/Elevator pitch, offer, 30-60-90, phỏng vấn thật | Tháng: T43 (≥3.6), T47 (≥3.8) · T50 mock 60' (≥4.0) · Tốt nghiệp T52 (≥4.0 mọi trụ cột) |

Mục tiêu từ vựng: 20 cụm/tuần ở Q1–Q3 (tuần ôn 15 cụm), 15 cụm/tuần ở Q4. Mỗi tuần nạp **đủ chỉ tiêu** (tổng 840 cụm), đa dạng loại: collocation, phrasal verb, idiom, từ khoá chuyên môn, mẫu câu phỏng vấn/họp; cụm nào cũng có nghĩa tiếng Việt và câu ví dụ trong ngữ cảnh công việc kỹ sư. Người học vẫn có thể thêm cụm tự nhặt.
