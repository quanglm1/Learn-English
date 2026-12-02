# Hướng dẫn deploy lên Render (kèm Backblaze B2 cho file ghi âm)

Làm một lần, mất khoảng 20–30 phút. Sau đó mỗi lần push code lên GitHub, Render tự deploy lại.

```
Điện thoại / Laptop ──HTTPS──► Render Web Service (Flask + gunicorn)
                                   │
                                   ├── Persistent Disk /var/data
                                   │     ├── study_tracker.db   (SQLite, tự tạo lần đầu)
                                   │     └── backups/           (snapshot tự động mỗi 24h)
                                   │
                                   └── Backblaze B2 (S3 API)  ── file ghi âm bài nói
```

---

## Bước 0 — Chuẩn bị code trên GitHub

Code đang ở repo `quanglm1/learn-english`, nhánh `ccr-2bff8d8f-df507v`. Bạn có hai lựa chọn:

- **Merge vào nhánh chính (khuyên dùng):** trên GitHub mở *Pull requests → New pull request*, chọn base `main`, compare `ccr-2bff8d8f-df507v`, rồi *Create* và *Merge*.
- Hoặc giữ nguyên và chọn nhánh `ccr-2bff8d8f-df507v` ở bước tạo Blueprint.

## Bước 1 — Tạo bucket Backblaze B2 (lưu file ghi âm)

> Có thể bỏ qua bước này để deploy trước. Khi đó file ghi âm được lưu trên disk của Render (`/var/data/uploads`, tối đa 1 GB) và bạn bật B2 sau.

1. Đăng ký tại <https://www.backblaze.com/sign-up/cloud-storage> (gói B2 có 10 GB miễn phí).
2. Vào **B2 Cloud Storage → Buckets → Create a Bucket**:
   - *Bucket Unique Name*: ví dụ `quang-english-recordings` (tên phải duy nhất trên toàn B2).
   - *Files in Bucket are*: **Private**. Đây là giọng nói cá nhân, app sẽ tự tạo link nghe có hạn 1 giờ.
   - Các mục khác để mặc định, bấm **Create a Bucket**.
3. Trong thẻ bucket vừa tạo, ghi lại dòng **Endpoint**, ví dụ `s3.us-west-004.backblazeb2.com`.
4. Vào **Application Keys → Add a New Application Key**:
   - *Name of Key*: `english-tracker`.
   - *Allow access to Bucket(s)*: chọn đúng bucket vừa tạo.
   - *Type of Access*: **Read and Write**.
   - Bấm **Create New Key** và copy ngay 2 giá trị **keyID** và **applicationKey**. `applicationKey` chỉ hiện một lần.

Bạn sẽ có 4 giá trị cho Render:

| Biến | Lấy từ | Ví dụ |
|---|---|---|
| `B2_KEY_ID` | keyID | `004a1b2c3d4e5f60000000001` |
| `B2_APP_KEY` | applicationKey | `K004xxxxxxxxxxxxxxxxxxxxxxx` |
| `B2_BUCKET` | tên bucket | `quang-english-recordings` |
| `B2_ENDPOINT` | Endpoint | `s3.us-west-004.backblazeb2.com` |

**Tuỳ chọn – CDN:** nếu muốn phát file qua CDN (ví dụ Cloudflare trỏ vào bucket), đặt bucket ở chế độ *Public* và thêm biến `B2_CDN_URL` (ví dụ `https://f004.backblazeb2.com/file/quang-english-recordings` hoặc domain Cloudflare của bạn). App sẽ dùng `B2_CDN_URL/<key>` thay cho link có chữ ký. Lưu ý: khi đó ai có link cũng nghe được.

## Bước 2 — Tạo service trên Render bằng Blueprint

1. Đăng ký/đăng nhập <https://render.com> bằng tài khoản GitHub.
2. **Thêm thẻ thanh toán** (*Account Settings → Billing*). Gói **Starter** là bắt buộc, vì chỉ gói trả phí mới có Persistent Disk. Gói Free xoá ổ đĩa mỗi lần deploy hoặc ngủ, nên sẽ mất dữ liệu.
3. Ở Dashboard bấm **New + → Blueprint**.
4. **Connect GitHub**, cấp quyền cho repo `quanglm1/learn-english`, rồi chọn repo và **nhánh** (`main` nếu đã merge).
5. Render đọc file `render.yaml` và hiện ra:
   - Web service `english-52-week-tracker` (Python, gói Starter, region Singapore).
   - Disk `tracker-data` 1 GB gắn ở `/var/data`.
6. Điền các biến được hỏi:
   - `APP_PASSWORD`: mật khẩu đăng nhập app, nên đặt ≥ 12 ký tự.
   - `B2_KEY_ID`, `B2_APP_KEY`, `B2_BUCKET`, `B2_ENDPOINT`: lấy từ Bước 1. Để trống nếu chưa dùng B2.
7. Bấm **Apply / Deploy Blueprint**. Lần build đầu mất khoảng 3–5 phút. Theo dõi ở tab **Logs**, khi thấy dòng `Booting worker` và trạng thái **Live** là xong.
8. Mở URL dạng `https://english-52-week-tracker-xxxx.onrender.com` rồi đăng nhập bằng `APP_PASSWORD`. Database được tự tạo ở lần chạy đầu, nạp sẵn 52 tuần và 840 cụm từ.

### Cách thủ công (nếu không dùng Blueprint)

**New + → Web Service** → chọn repo, rồi điền:

| Mục | Giá trị |
|---|---|
| Runtime / Language | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `gunicorn app:app --workers 1 --threads 4 --timeout 180 --bind 0.0.0.0:$PORT` |
| Instance Type | Starter |
| Health Check Path | `/healthz` |
| Disk (Advanced → Add Disk) | Mount Path `/var/data`, Size 1 GB |
| Environment | `PYTHON_VERSION=3.12.8`, `TZ=Asia/Ho_Chi_Minh`, `DATABASE_PATH=/var/data/study_tracker.db`, `BACKUP_DIR=/var/data/backups`, `SECRET_KEY=<chuỗi ngẫu nhiên dài>`, `APP_PASSWORD=...`, các biến `B2_*` |

## Bước 3 — Kiểm tra sau khi deploy

1. **Hôm nay:** thấy Tuần 1 và các bài tập ca Sáng/Tối.
2. **Nói:** upload thử một file ghi âm ngắn từ điện thoại rồi bấm play. Nếu không còn dòng vàng “Chưa cấu hình Backblaze B2” thì file đã lên B2. Bạn có thể kiểm tra trong *Backblaze → Browse Files*, thư mục `recordings/w01/`.
3. **Sao lưu:** bấm **Tải file .db** để chắc chắn tải được bản sao.
4. Trên điện thoại: mở URL bằng Safari/Chrome → **Share → Add to Home Screen** để dùng như một app.

## Cập nhật & vận hành

- **Cập nhật code / giáo trình:** push lên nhánh đã chọn, Render tự deploy (autoDeploy). Dữ liệu trong `/var/data` giữ nguyên. Có disk thì không deploy kiểu zero-downtime được, nên app sẽ gián đoạn vài giây khi deploy.
- **Đổi mật khẩu / B2:** Render → service → **Environment** → sửa → **Save Changes**. Service tự khởi động lại.
- **Sao lưu:** app tự chụp DB mỗi 24h (giữ 14 bản), Render cũng snapshot disk hằng ngày. Vẫn nên tải file `.db` về Google Drive mỗi tuần; app sẽ nhắc nếu quá 7 ngày chưa tải. File ghi âm nằm trên B2 nên không nằm trong file `.db`.
- **Chuyển từ disk sang B2 sau này:** chỉ cần thêm các biến `B2_*`. Bài nói upload sau đó lên B2; bài cũ vẫn phát được từ disk.

## Xử lý sự cố

| Hiện tượng | Nguyên nhân / cách xử lý |
|---|---|
| Trang “🔒 Cần đặt mật khẩu” | Chưa đặt `APP_PASSWORD` trong Environment |
| Deploy lỗi ở bước build | Xem tab Logs; kiểm tra `PYTHON_VERSION` và `requirements.txt` |
| Upload báo “Upload thất bại … Kiểm tra cấu hình B2” | Sai `B2_ENDPOINT`/key, hoặc key không có quyền *Read and Write* trên bucket |
| Upload báo “File quá lớn” | Tăng `MAX_UPLOAD_MB`, hoặc nén file (m4a 1 phút ≈ 1 MB) |
| Không phát được audio | Định dạng lạ với trình duyệt; ghi âm bằng app mặc định (m4a/mp3) là chắc chắn phát được |
| Dữ liệu biến mất sau deploy | Service đang ở gói Free hoặc chưa có Disk mount `/var/data` |
