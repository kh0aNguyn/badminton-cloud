# Use case — Tài khoản và đánh giá sân

## Tác nhân

- **Khách vãng lai:** xem danh sách sân, chi tiết sân, điểm trung bình và nhận xét.
- **Khách (`khach`):** đăng ký/đăng nhập/đăng xuất, sửa hồ sơ, đổi mật khẩu, tạo hoặc cập nhật đánh giá.
- **Quản trị viên (`admin`):** quản lý sân, xem người dùng; không được đánh giá sân.

## Bảng use case

| Mã | Use case | Tác nhân | Tiền điều kiện | Kết quả |
|---|---|---|---|---|
| UC-01 | Xem danh sách sân | Khách vãng lai, khách, admin | Không | Hiển thị sân, giá và điểm trung bình |
| UC-02 | Xem chi tiết sân và đánh giá | Khách vãng lai, khách, admin | Sân tồn tại | Hiển thị điểm trung bình, số lượt và đánh giá mới nhất |
| UC-03 | Đăng ký tài khoản | Khách vãng lai | Username chưa được dùng | Tạo tài khoản vai trò `khach`, mật khẩu được băm |
| UC-04 | Đăng nhập / đăng xuất | Tất cả vai trò | Có tài khoản hợp lệ | Tạo hoặc kết thúc phiên; đăng xuất chỉ qua POST |
| UC-05 | Xem / sửa hồ sơ | Khách, admin | Đã đăng nhập | Cập nhật họ tên, email, số điện thoại |
| UC-06 | Đổi mật khẩu | Khách, admin | Đã đăng nhập và biết mật khẩu cũ | Lưu mật khẩu mới dạng hash |
| UC-07 | Tạo / cập nhật đánh giá | Khách | Đã đăng nhập, sân tồn tại | Lưu 1–5 sao; đánh giá lại cập nhật bản cũ |
| UC-08 | Thêm / sửa / xóa sân | Admin | Đã đăng nhập với vai trò admin | Cập nhật danh mục sân; xóa sân xóa đánh giá liên quan |
| UC-09 | Xem người dùng | Admin | Đã đăng nhập với vai trò admin | Xem tài khoản và vai trò, không lộ password hash |

## Sơ đồ PlantUML

```plantuml
@startuml
left to right direction
actor "Khách vãng lai" as Visitor
actor "Khách (khach)" as Customer
actor "Quản trị viên (admin)" as Admin

rectangle "Quản lý đặt sân cầu lông" {
  usecase "Xem danh sách sân" as UC1
  usecase "Xem chi tiết và\nđánh giá sân" as UC2
  usecase "Đăng ký tài khoản" as UC3
  usecase "Đăng nhập / đăng xuất" as UC4
  usecase "Xem / sửa hồ sơ" as UC5
  usecase "Đổi mật khẩu" as UC6
  usecase "Tạo / sửa đánh giá" as UC7
  usecase "Thêm / sửa / xóa sân" as UC8
  usecase "Xem danh sách người dùng" as UC9
}

Visitor --> UC1
Visitor --> UC2
Visitor --> UC3
Customer --> UC1
Customer --> UC2
Customer --> UC4
Customer --> UC5
Customer --> UC6
Customer --> UC7
Admin --> UC1
Admin --> UC2
Admin --> UC4
Admin --> UC5
Admin --> UC6
Admin --> UC8
Admin --> UC9
@enduml
```

## Use case đặt sân và vận hành

| Mã | Use case | Tác nhân | Quy tắc chính |
|---|---|---|---|
| UC-10 | Xem lịch trống theo ngày | Khách | Chỉ hiển thị slot trong giờ mở cửa, loại slot đã có đơn chưa hủy |
| UC-11 | Đặt sân và dịch vụ | Khách | Chỉ nhận ngày hiện tại/tương lai; `BEGIN IMMEDIATE` và kiểm tra giao nhau chống trùng |
| UC-12 | Hủy và xem lịch sử đơn | Khách | Chỉ chủ đơn được hủy; đơn hoàn tất không thể hủy |
| UC-13 | Xác nhận/hủy/hoàn tất đơn | Admin | Cập nhật trạng thái trong danh sách quản trị |
| UC-14 | Đặt hộ tại quầy | Admin | Đơn xác nhận ngay, lưu tên/số điện thoại khách và dịch vụ snapshot |
| UC-15 | Quản lý giá, giờ, bảo trì, dịch vụ | Admin | Chặn giá âm, giờ đóng trước giờ mở và cấu hình slot không hợp lệ |
| UC-16 | Dashboard và xuất báo cáo | Admin | Doanh thu chỉ tính đơn confirmed; occupancy = slot đã đặt / tổng slot hoạt động |

## Quy tắc

- Tài khoản mặc định: `admin` / `admin123`; phải đổi mật khẩu trước khi triển khai thực tế.
- Tài khoản đăng ký mới luôn có vai trò `khach`; không nhận role từ form.
- Một tài khoản chỉ có một đánh giá trên cùng một sân. Điểm trung bình được làm tròn 1 chữ số thập phân.
- Người chưa đăng nhập được chuyển đến trang đăng nhập khi gửi đánh giá; admin nhận HTTP 403.
- Tất cả form thay đổi dữ liệu dùng POST có CSRF token. `next` chỉ nhận đường dẫn nội bộ để ngăn open redirect.
