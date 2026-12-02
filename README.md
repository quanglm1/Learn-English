# English 52-Week Tracker

Web app (và CLI) theo dõi lộ trình 52 tuần từ tiếng Anh trung cấp đến **phỏng vấn thành thạo** và làm việc trực tiếp với khách hàng Mỹ, phát triển đều 5 trụ cột: **Từ vựng · Đọc · Viết · Nghe · Nói**.

- Giao diện web render phía server (Flask), dùng tốt trên điện thoại và desktop, có dark mode.
- Dữ liệu lưu trong SQLite. File DB **tự tạo khi chạy lần đầu**, không commit vào git, không bao giờ bị ghi đè, tự sao lưu hằng ngày.
- Giáo trình dựa trên *Lộ trình toàn diện 52 tuần – 5 kỹ năng*: 2 ca Sáng (nạp) và Tối (xuất), test Chủ Nhật, test tháng, benchmark quý, **840 cụm từ** (đủ 20 cụm/tuần ở Q1–Q3 và 15 cụm/tuần ở Q4), cụm nào cũng có nghĩa và câu ví dụ.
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
├── tracker.py                 # CLI (dùng chung db.py)
├── templates/  static/        # Giao diện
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

## Deploy lên Render

Chi tiết từng bước (kể cả tạo bucket Backblaze B2): [`DEPLOY.md`](DEPLOY.md). Tóm tắt:

1. Push repo lên GitHub.
2. Render Dashboard → **New → Blueprint** → chọn repo. Render đọc `render.yaml` và tạo web service kèm **Persistent Disk 1 GB** gắn ở `/var/data`.
3. Nhập `APP_PASSWORD` khi được hỏi (mật khẩu đăng nhập app). `SECRET_KEY` được tự sinh.
4. Mở URL Render cấp, đăng nhập. DB `/var/data/study_tracker.db` được tạo ở lần chạy đầu tiên.

> ⚠️ **Phải dùng gói Starter trở lên.** Gói Free của Render không có Persistent Disk: ổ đĩa bị xoá mỗi lần deploy, restart hoặc khi service ngủ, nên SQLite sẽ mất dữ liệu.

### Vì sao chọn SQLite + Persistent Disk?

| Phương án | Ưu | Nhược |
|---|---|---|
| **SQLite trên Render Disk** (đang dùng) | Đơn giản, không cần dịch vụ ngoài, dữ liệu sống qua mọi lần deploy; Render tự snapshot disk hằng ngày | Cần gói trả phí; chỉ chạy được 1 instance (đủ cho 1 người dùng) |
| SQLite trên gói Free | Miễn phí | **Mất dữ liệu** mỗi lần deploy/restart — không dùng được |
| Postgres Free của Render | Miễn phí | DB free hết hạn sau 30 ngày |
| Postgres/libSQL bên ngoài (Neon, Turso…) | Có gói free | Thêm phụ thuộc, phải viết lại tầng DB |

### Ba lớp bảo vệ dữ liệu

1. **Không ghi đè:** DB chỉ được tạo khi chưa tồn tại. Khi giáo trình thay đổi, app chỉ cập nhật *nội dung* tuần (tiêu đề, bài tập…) và thêm cụm từ mới, không động vào trạng thái tuần, nhật ký, điểm số hay từ bạn tự thêm. Schema mới được migrate tự động bằng `ALTER TABLE`.
2. **Snapshot tự động:** mỗi 24 giờ app chụp một bản sao vào `/var/data/backups` bằng SQLite backup API (an toàn khi app đang chạy), giữ 14 bản gần nhất.
3. **Bản sao ngoài server:** trang **Sao lưu** cho tải file `.db` hoặc JSON về máy hoặc Google Drive; trang Hôm nay nhắc nếu quá 7 ngày chưa tải. Có thể khôi phục từ snapshot hoặc từ file tải lên, và app tự chụp dữ liệu hiện tại trước khi khôi phục.

## Biến môi trường

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `DATABASE_PATH` | `data/study_tracker.db` | File SQLite |
| `BACKUP_DIR` | `<thư mục DB>/backups` | Thư mục snapshot |
| `SNAPSHOT_KEEP` | `14` | Số snapshot giữ lại |
| `APP_PASSWORD` | (trống) | Mật khẩu đăng nhập. Bắt buộc khi chạy trên Render |
| `SECRET_KEY` | ngẫu nhiên | Khoá ký cookie phiên đăng nhập |
| `TZ` | hệ thống | Múi giờ tính "hôm nay", ví dụ `Asia/Ho_Chi_Minh` |
| `B2_KEY_ID`, `B2_APP_KEY`, `B2_BUCKET`, `B2_ENDPOINT` | (trống) | Backblaze B2 cho file ghi âm. Trống → lưu ở `UPLOAD_DIR` |
| `B2_CDN_URL` | (trống) | URL công khai/CDN của bucket public. Trống → dùng link có chữ ký hạn 1 giờ |
| `UPLOAD_DIR` | `<thư mục DB>/uploads` | Nơi lưu file ghi âm khi chưa cấu hình B2 |
| `MAX_UPLOAD_MB` | `100` | Dung lượng upload tối đa |

## Chỉnh nội dung giáo trình

Sửa `data/syllabus_52_weeks.json` rồi deploy lại. Nội dung tuần được cập nhật, cụm từ mới được thêm, câu ví dụ trống được bổ sung; tiến độ của bạn giữ nguyên.

## Kiểm thử

```bash
python3 -m unittest discover -s tests
```
