# Test case

Chạy kiểm thử bằng `py -m unittest -v` trên Windows. Kết quả thực tế: **12 bài kiểm thử tự động đạt**.

| STT | Chức năng | Dữ liệu vào | Kết quả mong đợi | Kết quả thực tế |
|---:|---|---|---|---|
| 1 | Tạo admin mặc định | Khởi tạo database mới | Có `admin`, role `admin`, password được băm | Đạt |
| 2 | Đăng ký thành công | Username mới, mật khẩu hợp lệ và xác nhận khớp | Tạo tài khoản `khach`, tự đăng nhập, không lưu mật khẩu thô | Đạt |
| 3 | Username trùng | Đăng ký lại username hiện có, không phân biệt hoa thường | Báo username đã được sử dụng; không tạo bản ghi mới | Đạt |
| 4 | Mật khẩu quá ngắn | Mật khẩu dưới 6 ký tự | Báo lỗi validation; không tạo tài khoản | Đạt |
| 5 | Dữ liệu đăng ký sai | Email sai, username ngắn hoặc xác nhận mật khẩu không khớp | Báo lỗi rõ ràng; không tạo tài khoản | Đạt |
| 6 | Đăng nhập sai | Mật khẩu không đúng | Không tạo phiên đăng nhập, hiển thị lỗi | Đạt |
| 7 | Đăng nhập/đăng xuất | Username và mật khẩu đúng; POST logout | Đăng nhập thành công; logout xóa phiên | Đạt |
| 8 | Chống open redirect | `next=https://attacker.example` hoặc `//attacker.example` | Chuyển về trang chủ thay vì URL bên ngoài | Đạt |
| 9 | Trang hồ sơ cần đăng nhập | GET `/profile` khi chưa đăng nhập | Redirect đến trang đăng nhập | Đạt |
| 10 | Sửa hồ sơ | Họ tên, email, số điện thoại hợp lệ | Hồ sơ được lưu chính xác | Đạt |
| 11 | Đổi mật khẩu | Mật khẩu hiện tại đúng và mật khẩu mới hợp lệ | Cập nhật hash; mật khẩu mới đăng nhập được | Đạt |
| 12 | Đổi mật khẩu sai | Mật khẩu hiện tại không đúng | Báo lỗi và không đổi mật khẩu | Đạt |
| 13 | Phân quyền admin | Khách mở `/admin/courts`, `/admin/users` | Trả HTTP 403; khách vãng lai được chuyển hướng đăng nhập | Đạt |
| 14 | Admin quản lý sân/người dùng | Admin mở hai trang quản trị | Trả HTTP 200 và render danh sách | Đạt |
| 15 | CRUD sân | Admin thêm, sửa, xóa sân | Dữ liệu cập nhật; xóa sân xóa đánh giá liên quan | Đạt |
| 16 | Trung bình đánh giá | Hai khách lần lượt chấm 4 và 5 | Trang chủ và chi tiết hiển thị 4.5 và 2 đánh giá | Đạt |
| 17 | Đánh giá lại | Một khách gửi đánh giá lần hai cho cùng sân | UPSERT cập nhật; vẫn chỉ có một bản ghi | Đạt |
| 18 | Điểm đánh giá ngoài miền | Rating = 9 | Báo lỗi; không thay đổi đánh giá đã lưu | Đạt |
| 19 | Không được phép đánh giá | Khách vãng lai hoặc admin gửi form đánh giá | Khách vãng lai chuyển đến login; admin nhận HTTP 403 | Đạt |
| 20 | CSRF | POST thiếu token hợp lệ | Trả HTTP 400; không thay đổi dữ liệu | Đạt |

## Bổ sung kiểm thử tìm kiếm và giờ tùy ý

| STT | Chức năng | Dữ liệu vào | Kết quả thực tế |
|---:|---|---|---|
| 21 | Tìm sân | `GET /?q=Quận 7` | Chỉ trả về sân có tên hoặc địa điểm khớp từ khóa |
| 22 | Đặt giờ tùy ý | `08:15`–`09:45` | Tạo đơn với đúng khoảng thời gian; tiền sân tính theo 90 phút |
| 23 | Chống giao nhau | Đơn `08:15`–`09:45`, đơn mới giao với khoảng trên | Từ chối đơn mới trong transaction |
| 24 | Giờ ngoài giờ hoạt động | Bắt đầu trước giờ mở hoặc kết thúc sau giờ đóng | Từ chối dữ liệu không hợp lệ |
