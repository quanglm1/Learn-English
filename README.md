# English 52-Week Tracker

Web app (và CLI) theo dõi lộ trình 52 tuần từ tiếng Anh trung cấp đến **phỏng vấn thành thạo** và làm việc trực tiếp với khách hàng Mỹ, phát triển đều 5 trụ cột: **Từ vựng · Đọc · Viết · Nghe · Nói**.

- **Điều hướng 4 mục:** *Hôm nay* (việc tiếp theo + checklist, bấm là tới đúng chỗ) · *Luyện* (Đọc, Nghe, Nói, Kho từ, Ôn từ, Quiz) · *Lộ trình* (52 tuần) · *Xem lại* (tiến độ, nhật ký, sao lưu, hướng dẫn).
- Giao diện web render phía server (Flask), dùng tốt trên điện thoại và desktop, có dark mode.
- Dữ liệu lưu trong SQLite. File DB **tự tạo khi chạy lần đầu**, không commit vào git, không bao giờ bị ghi đè, tự sao lưu hằng ngày.
- Giáo trình dựa trên *Lộ trình toàn diện 52 tuần – 5 kỹ năng*: 2 ca Sáng (nạp) và Tối (xuất), test Chủ Nhật, test tháng, benchmark quý, **840 cụm từ** (đủ 20 cụm/tuần ở Q1–Q3 và 15 cụm/tuần ở Q4), cụm nào cũng có nghĩa và câu ví dụ.
- **Đọc:** danh sách *Cần đọc* (kèm sẵn 35 bài đọc gốc cho các tuần có nguồn đọc mới (1–3, 5–7, 9–11, 14–16, 18–20, 22–23, 27–29, 31–33, 35–37, 40–42, 44–46, 48–49, 51) trong `data/reading_library.json`, có thể tự dán thêm bài). Mở bài là vào chế độ đọc (chỉnh cỡ chữ, chữ serif); **bôi đen từ/cụm từ** → nhặt thẳng vào kho *Từ vựng* kèm câu chứa từ, không tải lại trang. Từ đã nhặt được tô xanh trong bài. Màn *Ôn từ đã nhặt* nhắc lại sau 1/3/7/14/30 ngày.
- **Nghe:** ghi chú nguồn đã nghe (link, phút, ý chính, cụm mới) và đánh dấu đã nghe/chưa nghe.
- **Nói:** upload file ghi âm lên **Backblaze B2** (S3 API, có thể đặt CDN phía trước), nghe lại ngay trên app, dán transcript Otter.ai, ghi % Otter đúng, tự chấm điểm, ghi nhận xét.
- Checklist đánh dấu từng bài tập trong tuần và bài test Chủ Nhật.

👉 **Hướng dẫn deploy từng bước: [`DEPLOY.md`](DEPLOY.md)**

Đặc tả đầy đủ: [`requirements.md`](requirements.md).

## Cấu trúc

```
├── app.py                     # Web app (Flask, server-side rendering)
├── db.py                      # Tầng SQLite + nghiệp vụ + backup/restore
├── storage.py                 # Lưu file ghi âm: Backblaze B2 (S3 API) hoặc ổ đĩa
├── dbsync.py                  # Đồng bộ file SQLite với B2 (cho Render Free)
├── tracker.py                 # CLI (dùng chung db.py)
├── templates/  static/        # Giao diện (reading*.html: nhặt từ khi đọc)
├── data/syllabus_52_weeks.json  # Giáo trình (nguồn nội dung duy nhất)
├── render.yaml                # Blueprint deploy lên Render
├── requirements.txt           # Flask + gunicorn
└── tests/
```

## Chạy trên máy

```bash
pip install -r requirements.txt
python3 app.py                 # http://localhost:5000 (không đặt APP_PASSWORD thì không cần đăng nhập)
```

Hoặc dùng CLI (chỉ cần Python, không cần cài gì):

```bash
python3 tracker.py week
python3 tracker.py log --session morning --minutes 45 --skills reading,vocab,listening
python3 tracker.py vocab-use "oversee"
python3 tracker.py review --vocab 3.5 --reading 3.2 --writing 2.8 --listening 2.6 --speaking 3
python3 tracker.py stats
```

## Deploy lên Render (miễn phí)

Chi tiết từng bước: [`DEPLOY.md`](DEPLOY.md). Tóm tắt:

1. Tạo bucket **private** trên Backblaze B2 và một Application Key có quyền Read and Write.
2. Render → **New → Blueprint** → chọn repo. `render.yaml` tạo web service gói **Free**.
3. Điền `APP_PASSWORD` và 4 biến `B2_*` → Apply.

### Lưu trạng thái học thế nào khi dùng gói Free?

Gói Free xoá ổ đĩa mỗi lần deploy hoặc ngủ, nên app bật `DB_SYNC=b2`:

- **Khởi động:** tải `db/study_tracker.db` từ B2 về. Chưa có thì tạo mới rồi đẩy lên. Không kết nối được B2 thì app **dừng**, nên không bao giờ có DB rỗng đè lên dữ liệu thật.
- **Sau mỗi lần lưu:** đẩy bản sao nhất quán (SQLite backup API) lên B2. Mỗi ngày giữ thêm 1 bản ở `db/daily/`. Bucket B2 tự giữ các phiên bản cũ.
- **Chống ghi đè khi deploy:** so sánh ETag trước khi ghi; bản bị xung đột được lưu vào `db/conflicts/`, không mất.
- Trong app vẫn có snapshot cục bộ, nút tải `.db`/JSON và khôi phục.

| Phương án | Chi phí | Dữ liệu |
|---|---|---|
| **Render Free + SQLite đồng bộ B2** (mặc định) | 0đ (B2 free 10 GB) | An toàn; service ngủ sau 15 phút, mở lại mất 30–60 giây |
| Render Starter + Persistent Disk | trả phí hằng tháng | An toàn, không ngủ (xem “Phương án B” trong DEPLOY.md) |
| SQLite trên gói Free, không đồng bộ | 0đ | ❌ Mất dữ liệu mỗi lần deploy hoặc ngủ |
| Postgres Free của Render | 0đ | ❌ DB free hết hạn sau 30 ngày |

## Biến môi trường

Khai báo trên Render → Environment. Mẫu đầy đủ: [`.env.example`](.env.example).

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `DATABASE_PATH` | `data/study_tracker.db` | File SQLite |
| `BACKUP_DIR` | `<thư mục DB>/backups` | Thư mục snapshot |
| `SNAPSHOT_KEEP` | `14` | Số snapshot giữ lại |
| `APP_PASSWORD` | (trống) | Mật khẩu đăng nhập. Bắt buộc khi chạy trên Render |
| `SECRET_KEY` | ngẫu nhiên | Khoá ký cookie phiên đăng nhập |
| `TZ` | hệ thống | Múi giờ tính "hôm nay", ví dụ `Asia/Ho_Chi_Minh` |
| `B2_KEY_ID`, `B2_APP_KEY`, `B2_BUCKET` | (trống) | Backblaze B2 cho DB và file ghi âm. Trống → lưu ở `UPLOAD_DIR` |
| `B2_ENDPOINT` | tự tìm | Endpoint S3 dạng `s3.<region>.backblazeb2.com`. Bỏ trống hoặc sai → app tự lấy đúng từ key |
| `DB_SYNC` | (trống) | `b2` = tải DB từ B2 khi khởi động, đẩy lên sau mỗi lần ghi |
| `B2_DB_KEY` | `db/study_tracker.db` | Tên object của DB trên B2 |
| `B2_CDN_URL` | (trống) | URL công khai/CDN của bucket public. Trống → dùng link có chữ ký hạn 1 giờ |
| `UPLOAD_DIR` | `<thư mục DB>/uploads` | Nơi lưu file ghi âm khi chưa cấu hình B2 |
| `MAX_UPLOAD_MB` | `100` | Dung lượng upload tối đa |

## Chỉnh nội dung giáo trình

Sửa `data/syllabus_52_weeks.json` rồi deploy lại. Nội dung tuần được cập nhật, cụm từ mới được thêm, câu ví dụ trống được bổ sung; tiến độ của bạn giữ nguyên.

## Kiểm thử

```bash
python3 -m unittest discover -s tests
```
