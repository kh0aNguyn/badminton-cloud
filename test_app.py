import os
import tempfile
import unittest
import xml.etree.ElementTree as ET

from werkzeug.security import check_password_hash, generate_password_hash

from app import create_app, get_db, seed_default_courts


class BadmintonAccountReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret",
                "DATABASE": os.path.join(self.temp_dir.name, "test.sqlite"),
            }
        )
        self.client = self.app.test_client()
        with self.app.app_context():
            db = get_db()
            db.execute(
                """
                INSERT INTO courts (name, location, price_per_hour, description)
                VALUES (?, ?, ?, ?)
                """,
                ("Sân Trung Tâm", "Quận 1", 120000, "Sân trong nhà"),
            )
            db.commit()

    def tearDown(self):
        self.client = None
        self.temp_dir.cleanup()

    def csrf(self):
        with self.client.session_transaction() as current_session:
            return current_session["_csrf_token"]

    def register(self, username, email=None, password="matkhau123"):
        self.client.get("/register")
        return self.client.post(
            "/register",
            data={
                "_csrf_token": self.csrf(),
                "username": username,
                "full_name": f"Người dùng {username}",
                "email": email or f"{username}@example.com",
                "phone": "0901234567",
                "password": password,
                "password_confirm": password,
            },
            follow_redirects=True,
        )

    def login(self, username, password, next_url=None, follow_redirects=True):
        url = "/login"
        if next_url:
            url += "?next=" + next_url
        self.client.get(url)
        return self.client.post(
            url,
            data={
                "_csrf_token": self.csrf(),
                "username": username,
                "password": password,
                "next": next_url or "",
            },
            follow_redirects=follow_redirects,
        )

    def add_user(self, username, role="khach"):
        with self.app.app_context():
            get_db().execute(
                """
                INSERT INTO users
                    (username, password_hash, full_name, email, phone, role)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    username,
                    generate_password_hash("matkhau123"),
                    f"Người dùng {username}",
                    f"{username}@example.com",
                    "0900000000",
                    role,
                ),
            )
            get_db().commit()

    def test_default_admin_is_created_with_hashed_password(self):
        with self.app.app_context():
            admin = get_db().execute(
                "SELECT username, password_hash, role FROM users WHERE username = ?",
                ("admin",),
            ).fetchone()
        self.assertEqual(admin["role"], "admin")
        self.assertNotEqual(admin["password_hash"], "admin123")
        self.assertTrue(check_password_hash(admin["password_hash"], "admin123"))

    def test_registration_success_duplicate_username_and_short_password(self):
        response = self.register("player1")
        self.assertIn("Đăng ký tài khoản thành công".encode(), response.data)
        with self.app.app_context():
            user = get_db().execute(
                "SELECT role, password_hash FROM users WHERE username = ?",
                ("player1",),
            ).fetchone()
        self.assertEqual(user["role"], "khach")
        self.assertNotEqual(user["password_hash"], "matkhau123")

        self.client.post("/logout", data={"_csrf_token": self.csrf()})
        response = self.register("PLAYER1")
        self.assertIn("đã được sử dụng".encode(), response.data)
        self.client.post("/logout", data={"_csrf_token": self.csrf()})
        response = self.register("shorty", password="12345")
        self.assertIn("ít nhất 6 ký tự".encode(), response.data)

    def test_registration_requires_password_confirmation_and_valid_fields(self):
        self.client.get("/register")
        response = self.client.post(
            "/register",
            data={
                "_csrf_token": self.csrf(),
                "username": "player2",
                "full_name": "Player Two",
                "email": "not-an-email",
                "phone": "0900000000",
                "password": "matkhau123",
                "password_confirm": "khongkhop",
            },
        )
        self.assertIn("không khớp".encode(), response.data)
        with self.app.app_context():
            count = get_db().execute(
                "SELECT COUNT(*) AS count FROM users WHERE username = ?",
                ("player2",),
            ).fetchone()["count"]
        self.assertEqual(count, 0)
        response = self.client.post(
            "/register",
            data={
                "_csrf_token": self.csrf(),
                "username": "xy",
                "full_name": "Tên hợp lệ",
                "email": "bad-email",
                "phone": "0900000000",
                "password": "matkhau123",
                "password_confirm": "matkhau123",
            },
        )
        self.assertIn("ít nhất 3 ký tự".encode(), response.data)
        response = self.client.post(
            "/register",
            data={
                "_csrf_token": self.csrf(),
                "username": "bademail",
                "full_name": "Tên hợp lệ",
                "email": "bad-email",
                "phone": "0900000000",
                "password": "matkhau123",
                "password_confirm": "matkhau123",
            },
        )
        self.assertIn("Email không hợp lệ".encode(), response.data)

    def test_login_wrong_and_correct_password_and_post_logout(self):
        self.register("loginuser")
        self.client.post("/logout", data={"_csrf_token": self.csrf()})
        wrong = self.login("loginuser", "sai-mat-khau", follow_redirects=False)
        self.assertEqual(wrong.status_code, 200)
        self.assertIn("không chính xác".encode(), wrong.data)
        success = self.login("loginuser", "matkhau123", follow_redirects=False)
        self.assertEqual(success.status_code, 302)
        self.assertEqual(success.headers["Location"], "/")
        logout = self.client.post(
            "/logout", data={"_csrf_token": self.csrf()}, follow_redirects=False
        )
        self.assertEqual(logout.status_code, 302)
        self.assertEqual(self.client.get("/profile").status_code, 302)

    def test_login_next_allows_local_path_and_rejects_open_redirect(self):
        self.add_user("nextuser")
        local = self.login("nextuser", "matkhau123", "/profile", follow_redirects=False)
        self.assertEqual(local.headers["Location"], "/profile")
        self.client.post("/logout", data={"_csrf_token": self.csrf()})
        external = self.login(
            "nextuser", "matkhau123", "https://attacker.example", follow_redirects=False
        )
        self.assertEqual(external.headers["Location"], "/")
        self.client.post("/logout", data={"_csrf_token": self.csrf()})
        protocol_relative = self.login(
            "nextuser", "matkhau123", "//attacker.example", follow_redirects=False
        )
        self.assertEqual(protocol_relative.headers["Location"], "/")

    def test_profile_requires_login_can_update_and_change_password(self):
        self.assertEqual(self.client.get("/profile").status_code, 302)
        self.register("profileuser")
        response = self.client.post(
            "/profile",
            data={
                "_csrf_token": self.csrf(),
                "full_name": "Tên cập nhật",
                "email": "updated@example.com",
                "phone": "0911111111",
            },
            follow_redirects=True,
        )
        self.assertIn("Tên cập nhật".encode(), response.data)
        with self.app.app_context():
            user = get_db().execute(
                "SELECT full_name, email, phone FROM users WHERE username = ?",
                ("profileuser",),
            ).fetchone()
        self.assertEqual(user["full_name"], "Tên cập nhật")
        self.assertEqual(user["email"], "updated@example.com")
        self.assertEqual(user["phone"], "0911111111")

        response = self.client.post(
            "/change-password",
            data={
                "_csrf_token": self.csrf(),
                "current_password": "sai",
                "new_password": "password-moi",
                "confirm_password": "password-moi",
            },
            follow_redirects=True,
        )
        self.assertIn("không chính xác".encode(), response.data)
        response = self.client.post(
            "/change-password",
            data={
                "_csrf_token": self.csrf(),
                "current_password": "matkhau123",
                "new_password": "password-moi",
                "confirm_password": "password-moi",
            },
            follow_redirects=True,
        )
        self.assertIn("Đổi mật khẩu thành công".encode(), response.data)
        self.client.post("/logout", data={"_csrf_token": self.csrf()})
        self.assertEqual(
            self.login("profileuser", "password-moi", follow_redirects=False).status_code,
            302,
        )

    def test_admin_routes_require_login_and_forbid_customers(self):
        self.assertEqual(self.client.get("/admin/courts").status_code, 302)
        self.assertEqual(self.client.get("/admin/users").status_code, 302)
        self.register("normaluser")
        self.assertEqual(self.client.get("/admin/courts").status_code, 403)
        self.assertEqual(self.client.get("/admin/users").status_code, 403)
        self.client.post("/logout", data={"_csrf_token": self.csrf()})
        admin = self.login("admin", "admin123")
        self.assertEqual(admin.status_code, 200)
        self.assertEqual(self.client.get("/admin/courts").status_code, 200)
        self.assertEqual(self.client.get("/admin/users").status_code, 200)

    def test_admin_can_create_edit_and_delete_courts(self):
        self.login("admin", "admin123")
        response = self.client.post(
            "/admin/courts/new",
            data={
                "_csrf_token": self.csrf(),
                "name": "Sân mới",
                "location": "Quận 3",
                "price_per_hour": "150000",
                "description": "Sàn gỗ",
            },
            follow_redirects=True,
        )
        self.assertIn("Sân mới".encode(), response.data)
        with self.app.app_context():
            court_id = get_db().execute(
                "SELECT id FROM courts WHERE name = ?", ("Sân mới",)
            ).fetchone()["id"]
        response = self.client.post(
            f"/admin/courts/{court_id}/edit",
            data={
                "_csrf_token": self.csrf(),
                "name": "Sân đã sửa",
                "location": "Quận 5",
                "price_per_hour": "180000",
                "description": "Mô tả mới",
            },
            follow_redirects=True,
        )
        self.assertIn("Sân đã sửa".encode(), response.data)
        response = self.client.post(
            f"/admin/courts/{court_id}/delete",
            data={"_csrf_token": self.csrf()},
            follow_redirects=True,
        )
        self.assertIn("Đã xóa sân".encode(), response.data)

    def test_two_reviews_average_to_4_5_on_home_and_detail(self):
        self.add_user("reviewer4")
        self.add_user("reviewer5")
        self.login("reviewer4", "matkhau123")
        self.client.post(
            "/courts/1/reviews",
            data={"_csrf_token": self.csrf(), "rating": "4", "comment": "Tốt"},
        )
        self.client.post("/logout", data={"_csrf_token": self.csrf()})
        self.login("reviewer5", "matkhau123")
        self.client.post(
            "/courts/1/reviews",
            data={"_csrf_token": self.csrf(), "rating": "5", "comment": "Rất tốt"},
        )
        home = self.client.get("/")
        detail = self.client.get("/courts/1")
        self.assertIn("4.5".encode(), home.data)
        self.assertIn("2 đánh giá".encode(), home.data)
        self.assertIn("4.5".encode(), detail.data)
        self.assertIn("2 đánh giá".encode(), detail.data)

    def test_review_upsert_invalid_rating_and_access_permissions(self):
        self.add_user("reviewer")
        self.login("reviewer", "matkhau123")
        first = self.client.post(
            "/courts/1/reviews",
            data={"_csrf_token": self.csrf(), "rating": "4", "comment": "Lần đầu"},
            follow_redirects=True,
        )
        self.assertIn("Gửi đánh giá".encode(), first.data)
        self.client.post(
            "/courts/1/reviews",
            data={"_csrf_token": self.csrf(), "rating": "5", "comment": "Cập nhật"},
        )
        with self.app.app_context():
            review = get_db().execute(
                "SELECT COUNT(*) AS count, rating, comment FROM reviews WHERE user_id = "
                "(SELECT id FROM users WHERE username = 'reviewer') AND court_id = 1"
            ).fetchone()
        self.assertEqual(review["count"], 1)
        self.assertEqual(review["rating"], 5)
        self.assertEqual(review["comment"], "Cập nhật")

        response = self.client.post(
            "/courts/1/reviews",
            data={"_csrf_token": self.csrf(), "rating": "9", "comment": "Sai điểm"},
            follow_redirects=True,
        )
        self.assertIn("từ 1 đến 5".encode(), response.data)
        with self.app.app_context():
            count = get_db().execute("SELECT COUNT(*) AS count FROM reviews").fetchone()["count"]
        self.assertEqual(count, 1)
        self.client.post("/logout", data={"_csrf_token": self.csrf()})

        self.client.get("/courts/1")
        visitor_response = self.client.post(
            "/courts/1/reviews",
            data={"_csrf_token": self.csrf(), "rating": "5", "comment": ""},
        )
        self.assertEqual(visitor_response.status_code, 302)
        self.login("admin", "admin123")
        admin_response = self.client.post(
            "/courts/1/reviews",
            data={"_csrf_token": self.csrf(), "rating": "5", "comment": ""},
        )
        self.assertEqual(admin_response.status_code, 403)

    def test_foreign_key_cascade_deletes_reviews(self):
        self.add_user("cascadeuser")
        self.login("cascadeuser", "matkhau123")
        self.client.post(
            "/courts/1/reviews",
            data={"_csrf_token": self.csrf(), "rating": "5", "comment": "Tốt"},
        )
        self.client.post("/logout", data={"_csrf_token": self.csrf()})
        self.login("admin", "admin123")
        self.client.post(
            "/admin/courts/1/delete", data={"_csrf_token": self.csrf()}
        )
        with self.app.app_context():
            count = get_db().execute("SELECT COUNT(*) AS count FROM reviews").fetchone()["count"]
        self.assertEqual(count, 0)

    def test_all_mutating_forms_require_valid_csrf_token(self):
        response = self.client.post("/register", data={})
        self.assertEqual(response.status_code, 400)

    def test_customer_booking_services_conflict_and_past_date(self):
        self.register("booker")
        today = __import__("datetime").date.today().isoformat()
        response = self.client.post(
            "/courts/1/book",
            data={
                "_csrf_token": self.csrf(),
                "booking_date": today,
                "start_time": "06:00",
                "service_1": "2",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            booking = get_db().execute(
                "SELECT status, end_time, total_amount, services_amount FROM bookings"
            ).fetchone()
        self.assertEqual(booking["status"], "pending")
        self.assertEqual(booking["end_time"], "07:00")
        self.assertEqual(booking["services_amount"], 60000)
        self.assertEqual(booking["total_amount"], 180000)

        conflict = self.client.post(
            "/courts/1/book",
            data={
                "_csrf_token": self.csrf(),
                "booking_date": today,
                "start_time": "06:00",
            },
            follow_redirects=True,
        )
        self.assertEqual(conflict.status_code, 200)
        past = self.client.post(
            "/courts/1/book",
            data={
                "_csrf_token": self.csrf(),
                "booking_date": "2000-01-01",
                "start_time": "08:00",
            },
            follow_redirects=True,
        )
        self.assertEqual(past.status_code, 200)
        with self.app.app_context():
            count = get_db().execute("SELECT COUNT(*) AS count FROM bookings").fetchone()["count"]
            past_booking = get_db().execute(
                "SELECT booking_date, start_time FROM bookings WHERE booking_date = '2000-01-01'"
            ).fetchone()
        self.assertEqual(count, 2)
        self.assertEqual(past_booking["start_time"], "08:00")

    def test_search_and_custom_booking_interval(self):
        with self.app.app_context():
            get_db().execute(
                "INSERT INTO courts (name, location, price_per_hour) VALUES (?, ?, ?)",
                ("Sân Ngoài", "Quận 7", 180000),
            )
            get_db().commit()
        search = self.client.get("/?q=Quận 7")
        self.assertIn("Sân Ngoài".encode(), search.data)
        self.assertNotIn("Sân Trung Tâm".encode(), search.data)

        self.register("custombooker")
        from datetime import date

        response = self.client.post(
            "/courts/1/book",
            data={
                "_csrf_token": self.csrf(),
                "booking_date": date.today().isoformat(),
                "start_time": "08:15",
                "end_time": "09:45",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            booking = get_db().execute(
                "SELECT start_time, end_time, court_amount FROM bookings"
            ).fetchone()
        self.assertEqual((booking["start_time"], booking["end_time"]), ("08:15", "09:45"))
        self.assertEqual(booking["court_amount"], 180000)

        unrestricted_hours = self.client.post(
            "/courts/1/book",
            data={
                "_csrf_token": self.csrf(),
                "booking_date": date.today().isoformat(),
                "start_time": "02:15",
                "end_time": "03:45",
            },
            follow_redirects=True,
        )
        self.assertEqual(unrestricted_hours.status_code, 200)
        with self.app.app_context():
            after_hours_booking = get_db().execute(
                "SELECT booking_date, start_time, end_time FROM bookings WHERE start_time = '02:15'"
            ).fetchone()
        self.assertEqual(after_hours_booking["start_time"], "02:15")
        self.assertEqual(after_hours_booking["end_time"], "03:45")

    def test_admin_confirm_counter_export_and_occupancy(self):
        self.register("dashboarduser")
        today = __import__("datetime").date.today().isoformat()
        self.client.post(
            "/courts/1/book",
            data={"_csrf_token": self.csrf(), "booking_date": today, "start_time": "06:00"},
        )
        self.client.post("/logout", data={"_csrf_token": self.csrf()})
        self.login("admin", "admin123")
        pending_dashboard = self.client.get("/admin/dashboard")
        self.assertIn("120,000đ".encode(), pending_dashboard.data)
        with self.app.app_context():
            booking_id = get_db().execute("SELECT id FROM bookings").fetchone()["id"]
        response = self.client.post(
            f"/admin/bookings/{booking_id}/confirm",
            data={"_csrf_token": self.csrf()},
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Đã xác nhận".encode(), response.data)
        dashboard = self.client.get("/admin/dashboard")
        self.assertIn(b"6.2%", dashboard.data)
        report = self.client.get("/admin/reports/export")
        self.assertEqual(report.status_code, 200)
        self.assertIn("bao-cao-dat-san.xls", report.headers["Content-Disposition"])
        self.assertEqual(report.mimetype, "application/vnd.ms-excel")
        namespace = "urn:schemas-microsoft-com:office:spreadsheet"
        root = ET.fromstring(report.data)
        worksheet = root.find(f"{{{namespace}}}Worksheet")
        self.assertIsNotNone(worksheet)
        rows = worksheet.find(f"{{{namespace}}}Table").findall(f"{{{namespace}}}Row")
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(rows[0].findall(f"{{{namespace}}}Cell")), 9)
        exported_values = [
            cell.find(f"{{{namespace}}}Data").text
            for cell in rows[1].findall(f"{{{namespace}}}Cell")
        ]
        self.assertEqual(exported_values[1], today)
        self.assertEqual(exported_values[8], "120000")

    def test_court_configuration_rejects_invalid_hours_and_prices(self):
        self.login("admin", "admin123")
        response = self.client.post(
            "/admin/courts/new",
            data={
                "_csrf_token": self.csrf(),
                "name": "SÃ¢n sai",
                "location": "Quáº­n 1",
                "price_per_hour": "100000",
                "weekday_price": "-1",
                "weekend_price": "100000",
                "opening_time": "22:00",
                "closing_time": "06:00",
                "slot_duration": "45",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        with self.app.app_context():
            count = get_db().execute("SELECT COUNT(*) AS count FROM courts WHERE name = 'SÃ¢n sai'").fetchone()["count"]
        self.assertEqual(count, 0)


    def test_default_court_list_seeds_ten_without_changing_existing_prices_or_hours(self):
        with self.app.app_context():
            db = get_db()
            db.execute(
                "UPDATE courts SET price_per_hour = 135000, weekday_price = 120000, "
                "weekend_price = 150000, opening_time = '07:00', closing_time = '23:00', "
                "slot_duration = 90 WHERE id = 1"
            )
            db.commit()
            seed_default_courts(db)
            seed_default_courts(db)
            courts = db.execute(
                "SELECT name, price_per_hour, weekday_price, weekend_price, opening_time, "
                "closing_time, slot_duration, image_path FROM courts ORDER BY id"
            ).fetchall()
            self.assertEqual(len(courts), 10)
            self.assertEqual([court["name"] for court in courts], [f"Sân {n}" for n in range(1, 11)])
            self.assertEqual(
                tuple(courts[0][key] for key in (
                    "price_per_hour", "weekday_price", "weekend_price", "opening_time",
                    "closing_time", "slot_duration",
                )),
                (135000, 120000, 150000, "07:00", "23:00", 90),
            )
            self.assertEqual(courts[0]["image_path"], "courts/court-01.png")
            self.assertEqual(courts[-1]["image_path"], "courts/court-10.png")

        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"court-01.png", response.data)
        self.assertIn(b"court-10.png", response.data)
        for court_number in range(1, 11):
            image_response = self.client.get(
                f"/static/courts/court-{court_number:02}.png"
            )
            self.assertEqual(image_response.status_code, 200)
            image_response.close()


if __name__ == "__main__":
    unittest.main()
