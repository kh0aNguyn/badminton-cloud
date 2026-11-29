# Badminton KDT — tài khoản, sân và đánh giá

Ứng dụng Flask + SQLite, giao diện tiếng Việt. Tương thích Python 3.10+, không dùng ORM.

## Chức năng

- Đăng ký bằng username, mật khẩu/xác nhận, họ tên, email và số điện thoại.
- Đăng nhập, đăng xuất bằng POST; `next` giới hạn vào URL nội bộ.
- Vai trò `khach` và `admin`; tự tạo tài khoản mặc định `admin` / `admin123`.
- Xem/sửa hồ sơ và đổi mật khẩu có kiểm tra mật khẩu hiện tại.
- Khách xem sân/đánh giá; mỗi khách có một đánh giá cho mỗi sân và có thể cập nhật.
- Trang quản trị thêm, sửa, xóa sân; xem danh sách người dùng.
- Điểm trung bình làm tròn 1 chữ số và tổng số đánh giá xuất hiện ở trang chủ, chi tiết sân.
- Bảo vệ CSRF cho các form POST, truy vấn SQLite tham số hóa, output Jinja autoescape.
- Quản trị sân, bật/tắt bảo trì, cấu hình giờ mở cửa, khung giờ và giá thường/cuối tuần.
- Khách tìm sân theo tên/địa điểm, xem lịch trống theo ngày và đặt khoảng giờ tùy ý trong giờ hoạt động; giá được tính theo phút, giao dịch dùng `BEGIN IMMEDIATE` để chống trùng.
- Hủy/lịch sử đơn đặt, quản trị xác nhận/hủy/hoàn tất đơn và đặt sân tại quầy.
- Dashboard doanh thu, lượt đặt, tỷ lệ lấp đầy, sân phổ biến và xuất báo cáo Excel `.xls`.

## Cài đặt và chạy trong VS Code (PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install Flask
$env:PYTHONUTF8 = "1"
py -m flask --app app run --debug
```

Mở http://127.0.0.1:5000. Tài khoản admin ban đầu: **admin / admin123**. Hãy đổi mật khẩu ngay và đặt biến `SECRET_KEY` riêng trước khi triển khai. Ứng dụng mặc định sử dụng `instance/badminton_accounts.sqlite`, độc lập với database cũ `instance/badminton.sqlite`.

```powershell
$env:SECRET_KEY = "tao-mot-chuoi-bi-mat-ngau-nhien"
```

Có thể đặt biến môi trường `DATABASE` trước khi chạy để chọn vị trí khác cho SQLite.

## Kiểm thử

```powershell
py -m unittest -v
```

Test dùng database SQLite tạm và bao phủ xác thực, hồ sơ, phân quyền, CRUD sân, đánh giá, đặt sân, dịch vụ, chống trùng giao dịch, ngày quá khứ, dashboard, export, CSRF, foreign key cascade và chống open redirect. Ma trận kiểm thử: [`docs/testcases.md`](docs/testcases.md).

## Cấu trúc

```text
app.py
schema.sql
test_app.py
docs/
  usecase.md
  erd.md
  testcases.md
templates/
  base.html
  index.html
  court_detail.html
  register.html
  login.html
  profile.html
  admin_courts.html
  court_form.html
  admin_users.html
```

Không dùng Flask debug server cho triển khai production. Tài khoản admin mặc định và SECRET_KEY mặc định chỉ phục vụ phát triển/thử nghiệm.
