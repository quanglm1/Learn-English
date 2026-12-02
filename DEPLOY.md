# Hướng dẫn deploy lên Render — miễn phí, không mất dữ liệu

Làm một lần, mất khoảng 20–30 phút. Sau đó mỗi lần push code lên GitHub, Render tự deploy lại.

## Cách app giữ dữ liệu khi chạy gói Free

Gói Free của Render **xoá ổ đĩa** mỗi lần deploy, restart hoặc khi service ngủ (sau 15 phút không ai truy cập). Vì vậy app coi **Backblaze B2 là nơi lưu chính**:

```
                ┌───────── khởi động: tải db/study_tracker.db về ─────────┐
Điện thoại ──► Render Free (Flask + SQLite trên ổ đĩa tạm)                 Backblaze B2 (bucket private)
                └─── sau MỖI lần lưu: đẩy bản sao DB lên ────────────────► ├── db/study_tracker.db   (bản chính)
                                                                           ├── db/daily/…-YYYY-MM-DD.db (1 bản/ngày)
                                                                           ├── db/conflicts/…        (nếu có xung đột)
                                                                           └── recordings/wNN/…      (file ghi âm)
```

- **Không ghi đè dữ liệu cũ:** lần chạy đầu tiên, khi B2 chưa có DB, app tạo DB mới rồi đẩy lên. Từ đó về sau, mọi lần khởi động đều **tải DB từ B2 về**.
- **An toàn khi mất kết nối:** nếu lúc khởi động không kết nối được B2, app **dừng hẳn** thay vì tạo DB rỗng (để Render tự thử lại), nên không bao giờ có DB trắng đè lên dữ liệu thật.
- **Đồng bộ ngay:** mỗi thao tác lưu (log ca học, +1 từ, chấm điểm, ghi chú nghe…) đều đẩy DB lên B2 trước khi trang hiện lại. Nếu B2 tạm lỗi, app cảnh báo và tự thử lại ở lần truy cập sau.
- **Chống ghi đè khi deploy:** trong vài giây deploy có thể có 2 instance cùng chạy. App so sánh ETag trước khi ghi; nếu bản trên B2 đã bị instance khác thay đổi, bản của bạn được lưu riêng vào `db/conflicts/` và app cảnh báo trên màn hình.
- **Lịch sử phiên bản:** bucket B2 mặc định giữ mọi phiên bản cũ của file, cộng thêm 1 bản mỗi ngày ở `db/daily/`.

**Chi phí:** Render Free 0đ. B2 miễn phí 10 GB đầu tiên; DB chỉ vài trăm KB, file ghi âm m4a khoảng 1 MB/phút.
**Hạn chế của gói Free:** sau 15 phút không dùng, service ngủ; lần mở tiếp theo mất khoảng 30–60 giây để khởi động. Dữ liệu không bị ảnh hưởng.

---

## Bước 0 — Code trên GitHub

Code ở repo `quanglm1/learn-english`, nhánh `ccr-2bff8d8f-df507v`. Merge vào `main` (*Pull requests → New → base `main` ← compare `ccr-2bff8d8f-df507v` → Merge*), hoặc chọn thẳng nhánh này ở Bước 2.

## Bước 1 — Tạo bucket Backblaze B2 (bắt buộc)

1. Đăng ký tại <https://www.backblaze.com/sign-up/cloud-storage>.
2. **B2 Cloud Storage → Buckets → Create a Bucket**:
   - *Bucket Unique Name*: ví dụ `quang-english-tracker` (phải duy nhất trên toàn B2).
   - *Files in Bucket are*: **Private**.
   - Các mục khác để mặc định → **Create a Bucket**.
3. *(Không bắt buộc)* Dòng **Endpoint** trên thẻ bucket, ví dụ `s3.us-west-004.backblazeb2.com`. App **tự tìm endpoint đúng** từ key nên bạn có thể bỏ trống `B2_ENDPOINT`.
4. **Application Keys → Add a New Application Key**:
   - *Name*: `english-tracker`.
   - *Allow access to Bucket(s)*: chọn bucket vừa tạo.
   - *Type of Access*: **Read and Write**.
   - **Create New Key** → copy ngay **keyID** và **applicationKey**. `applicationKey` chỉ hiện một lần.
5. *(Khuyên làm)* Trong bucket → **Lifecycle Settings** → chọn *Keep prior versions for this number of days* = `30`, để phiên bản cũ của DB không tích luỹ mãi.

| Biến trên Render | Giá trị |
|---|---|
| `B2_KEY_ID` | keyID |
| `B2_APP_KEY` | applicationKey |
| `B2_BUCKET` | tên bucket |
| `B2_ENDPOINT` | *(tuỳ chọn)* Endpoint, ví dụ `s3.us-west-004.backblazeb2.com` — bỏ trống để app tự tìm |

## Biến môi trường cần khai báo trên Render

Mọi cấu hình (kể cả B2) đều đọc từ **biến môi trường**, không có giá trị bí mật nào nằm trong code. Danh sách đầy đủ có trong [`.env.example`](.env.example). Khai báo ở **Render → service → Environment → Add Environment Variable**:

| Biến | Bắt buộc | Giá trị |
|---|---|---|
| `APP_PASSWORD` | ✔ | Mật khẩu đăng nhập app |
| `SECRET_KEY` | ✔ | Chuỗi ngẫu nhiên dài (Blueprint tự sinh) |
| `TZ` | ✔ | `Asia/Ho_Chi_Minh` |
| `DB_SYNC` | ✔ (gói Free) | `b2` |
| `B2_KEY_ID` | ✔ | keyID |
| `B2_APP_KEY` | ✔ | applicationKey |
| `B2_BUCKET` | ✔ | tên bucket |
| `B2_ENDPOINT` | | Bỏ trống = tự tìm. Nếu điền: `s3.<region>.backblazeb2.com` |
| `B2_CDN_URL` | | URL CDN/public nếu bucket public |
| `MAX_UPLOAD_MB` | | mặc định `100` |
| `PYTHON_VERSION` | | `3.12.8` |

Dùng Blueprint thì Render hỏi `APP_PASSWORD` và 4 biến `B2_*` ngay lúc tạo; các biến khác đã có sẵn trong `render.yaml`. Sửa biến sau này: Environment → sửa → **Save Changes** (Render tự khởi động lại).

## Đổi tên service thành `tom-learning-english`

`render.yaml` đã đặt tên service là `tom-learning-english`.

- **Service đã tạo trước đó (tên cũ `english-52-week-tracker`):**
  1. Render → service → **Settings → Name**, đổi thành `tom-learning-english` → Save. Làm bước này **trước khi** Blueprint đồng bộ, nếu không Render sẽ tạo thêm một service mới.
  2. URL `.onrender.com` được cố định lúc tạo service, nên đổi tên **không đổi URL**.
- **Muốn URL là `tom-learning-english.onrender.com`** (nếu tên này còn trống):
  1. Xoá service cũ (*Settings → Delete Web Service*) và Blueprint cũ.
  2. Tạo lại Blueprint từ nhánh `main`.

  Dữ liệu nằm trên B2 nên không mất: service mới tự tải DB về.

## Bước 2 — Tạo service trên Render (gói Free)

1. Đăng nhập <https://render.com> bằng GitHub.
2. Dashboard → **New + → Blueprint** → **Connect GitHub**, cấp quyền repo `quanglm1/learn-english` → chọn repo và nhánh.
3. Render đọc `render.yaml` và hiện web service `tom-learning-english` (**Free**, Singapore). Điền các biến:
   - `APP_PASSWORD`: mật khẩu đăng nhập app (≥ 12 ký tự).
   - `B2_KEY_ID`, `B2_APP_KEY`, `B2_BUCKET`: lấy từ Bước 1. `B2_ENDPOINT` có thể bỏ trống.
4. Bấm **Apply / Deploy Blueprint**. Theo dõi ở tab **Logs**: lần đầu sẽ có dòng `no remote database … starting fresh`; các lần sau là `pulled database from B2`.
5. Mở URL `https://tom-learning-english-xxxx.onrender.com` rồi đăng nhập.

<details><summary>Tạo thủ công (không dùng Blueprint)</summary>

**New + → Web Service** → chọn repo:

| Mục | Giá trị |
|---|---|
| Language | Python 3 |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `gunicorn app:app --workers 1 --threads 4 --timeout 180 --bind 0.0.0.0:$PORT` |
| Instance Type | Free |
| Health Check Path | `/healthz` |
| Environment | `PYTHON_VERSION=3.12.8`, `TZ=Asia/Ho_Chi_Minh`, `DB_SYNC=b2`, `SECRET_KEY=<chuỗi ngẫu nhiên dài>`, `APP_PASSWORD=…`, 4 biến `B2_*` |

</details>

## Bước 3 — Kiểm tra

1. **Sao lưu** → mục *Đồng bộ Backblaze B2* phải ghi **✅ Đang bật**.
2. Ghi thử 1 ca học ở trang Hôm nay, rồi vào Backblaze → *Browse Files* xem có `db/study_tracker.db` mới cập nhật không.
3. **Nói:** upload thử 1 file ghi âm ngắn, bấm play, rồi kiểm tra thư mục `recordings/` trên B2.
4. Thử tính bền: Render → service → **Manual Deploy → Deploy latest commit**. Sau khi deploy xong, dữ liệu vừa ghi vẫn còn.
5. Trên điện thoại: mở URL → **Share → Add to Home Screen** để dùng như một app.

## Vận hành

- **Cập nhật code/giáo trình:** push lên GitHub → Render tự deploy → app tải DB từ B2 về. Nội dung giáo trình mới được áp dụng, tiến độ giữ nguyên.
- **Tránh xung đột:** đừng thao tác trong app đúng lúc đang deploy (khoảng 1–2 phút). Nếu thấy cảnh báo “⚠️ Dữ liệu trên B2 vừa được thay đổi…”, hãy làm lại thao tác vừa rồi. Bản đó vẫn nằm trong `db/conflicts/`.
- **Sao lưu thêm:** trang Sao lưu → **Tải file .db** về Google Drive mỗi tuần (app nhắc sau 7 ngày).
- **Khôi phục từ một bản cũ:** tải file từ B2 (`db/daily/…` hoặc một phiên bản cũ của `db/study_tracker.db`) → trang Sao lưu → *Khôi phục* → upload file. Bản khôi phục được đẩy lên B2 ngay.

## Phương án B — Render Starter + Persistent Disk (trả phí)

Nếu muốn không bị ngủ và không phụ thuộc B2 cho database, sửa `render.yaml`:

```yaml
    plan: starter
    envVars:
      # bỏ DB_SYNC, thêm:
      - key: DATABASE_PATH
        value: /var/data/study_tracker.db
      - key: BACKUP_DIR
        value: /var/data/backups
    disk:
      name: tracker-data
      mountPath: /var/data
      sizeGB: 1
```

Có thể giữ `DB_SYNC=b2` cùng với disk để có thêm bản sao trên B2.

## B2 endpoint là gì?

Endpoint là địa chỉ máy chủ S3 của **vùng (region)** chứa bucket, dạng `s3.<region>.backblazeb2.com`, ví dụ `s3.us-west-004.backblazeb2.com` hoặc `s3.eu-central-003.backblazeb2.com`. Xem ở *Buckets* → thẻ bucket → dòng **Endpoint**.

Không dùng các địa chỉ sau làm endpoint:
- `f004.backblazeb2.com` (Friendly URL, chỉ dùng để tải file)
- `api.backblazeb2.com` (API riêng của B2)
- endpoint của vùng khác

Dùng sai thì Backblaze trả `302 Found` (lỗi `ClientError (302) … PutObject: Found`). Bản hiện tại tự xử lý việc này:
- **Bỏ trống `B2_ENDPOINT`:** app gọi `b2_authorize_account` bằng key để lấy endpoint đúng.
- **Endpoint sai vùng hoặc không phải dạng `s3.…`:** app tự đổi sang endpoint đúng và ghi cảnh báo trong Logs.

## Xử lý sự cố

| Hiện tượng | Nguyên nhân / cách xử lý |
|---|---|
| Trang “🔒 Cần đặt mật khẩu” | Chưa đặt `APP_PASSWORD` |
| Trang “☁️ Cần cấu hình Backblaze B2” | `DB_SYNC=b2` nhưng thiếu một trong 4 biến `B2_*` |
| Trang “☁️ Cần cấu hình Backblaze B2” kèm lý do (sai key, không thấy bucket, key thiếu quyền…) | Sửa biến tương ứng trong Environment → Save. App chặn mọi thao tác ghi cho tới khi B2 hoạt động, nên không có DB rỗng đè dữ liệu |
| Log có `ClientError (302) … Found` | Endpoint sai vùng (bản cũ). Cập nhật code mới nhất hoặc xoá `B2_ENDPOINT` |
| Deploy báo health check thất bại | `/healthz` trả 503 khi cấu hình B2 lỗi; xem dòng `STARTUP BLOCKED:` trong Logs |
| Cảnh báo “Đã lưu nhưng chưa đồng bộ được lên B2” | B2 tạm lỗi; app tự thử lại ở lần truy cập sau. Có thể bấm **Đồng bộ ngay** ở trang Sao lưu |
| Mở app lâu (30–60 giây) | Service Free đang thức dậy sau khi ngủ — bình thường |
| Upload báo “File quá lớn” | Tăng `MAX_UPLOAD_MB` hoặc nén file |
