# English 52-Week Tracker

Công cụ dòng lệnh theo dõi lộ trình 52 tuần từ tiếng Anh trung cấp đến **phỏng vấn thành thạo** và làm việc với khách hàng Mỹ, phát triển đều 5 kỹ năng: **Từ vựng · Đọc · Viết · Nghe · Nói**.

Python 3.8+ và SQLite, không cần cài thêm thư viện nào. Đặc tả đầy đủ: [`requirements.md`](requirements.md).

## Cấu trúc thư mục

```
english-52-week-tracker/
├── tracker.py                  # CLI (argparse, 8 lệnh con)
├── db.py                       # Tầng SQLite + logic nghiệp vụ
├── requirements.md             # Đặc tả yêu cầu
├── README.md
├── tests/test_tracker.py       # Unit tests (unittest)
└── data/
    ├── syllabus_52_weeks.json  # Giáo trình 52 tuần
    └── study_tracker.db        # Tự sinh khi chạy lần đầu (không commit)
```

## Bắt đầu nhanh

```bash
python3 tracker.py week                      # xem tuần hiện tại (lần đầu sẽ tự tạo DB)
python3 tracker.py week -w 27                # xem trước tuần 27
```

## Một ngày học điển hình

```bash
# Ca sáng — khối nạp
python3 tracker.py log --session morning --minutes 45 --skills reading,vocab,listening \
  --notes "BBC 6 Minute English + dictation 3 phút"

# Dùng được một cụm từ trong công việc thật → +1 lần dùng (3 lần = mastered ★)
python3 tracker.py vocab-use "I'm responsible for"
python3 tracker.py vocab-use 12              # hoặc theo ID

# Thêm cụm từ tự nhặt được
python3 tracker.py vocab-add "circle back" --meaning "quay lại bàn sau" \
  --example "Let's circle back on this after the demo." --used

# Ca tối — khối xuất
python3 tracker.py log --session evening --minutes 40 --skills writing,speaking
```

## Chủ Nhật

Làm bài test của tuần (xem bằng `week`), tự chấm 1.0–5.0 cho từng kỹ năng:

```bash
python3 tracker.py review --vocab 3.5 --reading 3.2 --writing 2.8 --listening 2.6 --speaking 3.0 \
  --notes "Shadowing còn chậm"
```

Hệ thống sẽ đánh dấu tuần xong, mở tuần kế tiếp và đưa ra nhánh điều chỉnh:

| Nhánh | Khi nào |
|---|---|
| **D - Scale Up** | Mọi kỹ năng ≥ 3.5 |
| **A - Audio/Speech Fix** | Nghe hoặc Nói < 3.0 |
| **C-Write** | Viết < 3.0 |
| **R - Reading & Context** | Đọc < 3.0 |
| **B/C - Fluency & Structure** | Các trường hợp còn lại |

Gợi ý chấm điểm: 1 = chưa làm được · 2 = làm được với nhiều lỗi/ngập ngừng · 3 = đạt tiêu chí test nhưng chưa tự nhiên · 4 = đạt tốt, ít lỗi · 5 = tự nhiên như dùng trong công việc thật.

## Các lệnh khác

```bash
python3 tracker.py vocab-list -w 3           # từ vựng tuần 3
python3 tracker.py vocab-list --unmastered   # các cụm cần ôn
python3 tracker.py set-week 5 in_progress    # đặt trạng thái thủ công
python3 tracker.py stats                     # tổng giờ, streak, tiến độ, nhánh gần nhất
python3 tracker.py --help
```

## Kiểm thử

```bash
python3 -m unittest discover -s tests
```

## Ghi chú

- Sao lưu tiến độ: chỉ cần copy `data/study_tracker.db` (ví dụ lên Google Drive).
- Sửa/bổ sung giáo trình: chỉnh `data/syllabus_52_weeks.json`. Tuần đã có trong DB không bị ghi đè; từ vựng mới thêm vào JSON sẽ được nạp ở lần chạy sau.
- Đổi vị trí DB: đặt biến môi trường `ENGLISH_TRACKER_DB=/duong/dan/khac.db`.
