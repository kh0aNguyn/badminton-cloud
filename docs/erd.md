# ERD — Tài khoản và đánh giá sân

```mermaid
erDiagram
    USERS ||--o{ REVIEWS : writes
    COURTS ||--o{ REVIEWS : receives

    USERS {
        INTEGER id PK
        TEXT username UK
        TEXT password_hash
        TEXT full_name
        TEXT email
        TEXT phone
        TEXT role
        TEXT created_at
    }

    COURTS {
        INTEGER id PK
        TEXT name
        TEXT location
        INTEGER price_per_hour
        TEXT description
    }

    REVIEWS {
        INTEGER id PK
        INTEGER user_id FK
        INTEGER court_id FK
        INTEGER rating
        TEXT comment
        TEXT created_at
    }
```

## Bảng

### `users`

Lưu thông tin tài khoản, hàm băm mật khẩu và vai trò. `username` duy nhất, không phân biệt chữ hoa/thường. `role` chỉ nhận `khach` hoặc `admin`; tài khoản đăng ký mới mặc định là `khach`.

### `courts`

Lưu tên sân, địa điểm, giá thuê theo giờ và mô tả. Giá thuê phải là số nguyên dương.

### `reviews`

Liên kết người dùng với sân được đánh giá. `rating` bị giới hạn từ 1 đến 5; `UNIQUE(user_id, court_id)` đảm bảo mỗi khách chỉ có một đánh giá cho mỗi sân. Gửi đánh giá lần nữa sẽ cập nhật bản ghi hiện có. Xóa tài khoản hoặc sân sẽ xóa các đánh giá liên quan (`ON DELETE CASCADE`).

Ứng dụng bật `PRAGMA foreign_keys = ON` trên từng kết nối SQLite. Điểm trung bình và tổng lượt đánh giá được truy vấn trực tiếp từ bảng `reviews`.

## ERD đầy đủ cho đặt sân

```mermaid
erDiagram
    USERS ||--o{ BOOKINGS : creates
    USERS ||--o{ REVIEWS : writes
    COURTS ||--o{ BOOKINGS : receives
    COURTS ||--o{ REVIEWS : receives
    BOOKINGS ||--o{ BOOKING_SERVICES : contains
    SERVICES ||--o{ BOOKING_SERVICES : selected
    COURTS ||--o{ COURT_SLOTS : configures
```

`bookings` lưu cả giá sân và giá dịch vụ tại thời điểm đặt để báo cáo không bị thay đổi khi admin cập nhật bảng giá. `booking_services` lưu tên/đơn giá snapshot và liên kết mềm tới `services`; vì vậy lịch sử đơn vẫn hiển thị được khi dịch vụ bị xóa.
