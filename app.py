import hmac
import math
import os
import re
import sqlite3
import secrets
from datetime import date, datetime, timedelta
from html import escape
import xml.etree.ElementTree as ET
from contextlib import closing
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit

import click
from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    Response,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = Path(__file__).resolve().parent
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def calculate_court_price(court, booking_date):
    day = date.fromisoformat(booking_date)
    if day.weekday() >= 5:
        return court["weekend_price"] or court["price_per_hour"]
    return court["weekday_price"] or court["price_per_hour"]


def build_slots(court):
    opening = datetime.strptime(court["opening_time"] or "06:00", "%H:%M")
    closing = datetime.strptime(court["closing_time"] or "22:00", "%H:%M")
    duration = max(int(court["slot_duration"] or 60), 30)
    slots = []
    current = opening
    while current + timedelta(minutes=duration) <= closing:
        end = current + timedelta(minutes=duration)
        slots.append((current.strftime("%H:%M"), end.strftime("%H:%M")))
        current = end
    return slots


def slot_count(court):
    return len(build_slots(court))


def parse_booking_range(court, start_time, end_time):
    try:
        start = datetime.strptime(start_time, "%H:%M")
        end = datetime.strptime(end_time, "%H:%M")
    except (TypeError, ValueError):
        return None
    if not start < end:
        return None
    return start, end


def calculate_interval_price(court, booking_date, start_time, end_time):
    interval = parse_booking_range(court, start_time, end_time)
    if interval is None:
        return None
    minutes = int((interval[1] - interval[0]).total_seconds() // 60)
    return math.ceil(calculate_court_price(court, booking_date) * minutes / 60)


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        # Giá trị mặc định chỉ dành cho phát triển; hãy đặt SECRET_KEY khi triển khai.
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-this-secret-key"),
        DATABASE=os.environ.get(
            "DATABASE", str(BASE_DIR / "instance" / "badminton_accounts.sqlite")
        ),
    )
    if test_config:
        app.config.update(test_config)

    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    init_db(app)

    @app.teardown_appcontext
    def close_db(_exception=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.before_request
    def load_user_and_check_csrf():
        g.user = None
        user_id = session.get("user_id")
        if user_id is not None:
            g.user = get_db().execute(
                """
                SELECT id, username, full_name, email, phone, role, created_at
                FROM users WHERE id = ?
                """,
                (user_id,),
            ).fetchone()
            if g.user is None:
                session.clear()

        if "_csrf_token" not in session:
            session["_csrf_token"] = secrets.token_urlsafe(32)
        if request.method == "POST":
            submitted_token = request.form.get("_csrf_token", "")
            if not hmac.compare_digest(submitted_token, session["_csrf_token"]):
                abort(400, description="Mã bảo vệ biểu mẫu không hợp lệ. Hãy tải lại trang.")

    @app.context_processor
    def inject_template_values():
        return {"csrf_token": session.get("_csrf_token", "")}

    def login_required(view):
        @wraps(view)
        def wrapped_view(**kwargs):
            if g.user is None:
                flash("Vui lòng đăng nhập để tiếp tục.", "warning")
                return redirect(url_for("login", next=request.full_path.rstrip("?")))
            return view(**kwargs)

        return wrapped_view

    def admin_required(view):
        @wraps(view)
        def wrapped_view(**kwargs):
            if g.user is None:
                flash("Vui lòng đăng nhập bằng tài khoản quản trị.", "warning")
                return redirect(url_for("login", next=request.path))
            if g.user["role"] != "admin":
                abort(403)
            return view(**kwargs)

        return wrapped_view

    @app.get("/")
    def index():
        search = request.args.get("q", "").strip()
        query = """
            SELECT c.*, ROUND(COALESCE(AVG(r.rating), 0), 1) AS average_rating,
                   COUNT(r.id) AS review_count
            FROM courts AS c
            LEFT JOIN reviews AS r ON r.court_id = c.id
            WHERE COALESCE(c.is_active, 1) = 1
        """
        params = []
        if not app.config.get("TESTING"):
            seed_default_courts(get_db())
        if search:
            query += " AND (c.name LIKE ? COLLATE NOCASE OR c.location LIKE ? COLLATE NOCASE)"
            term = f"%{search}%"
            params.extend([term, term])
        query += " GROUP BY c.id ORDER BY CASE WHEN c.name GLOB 'Sân [0-9]*' THEN CAST(SUBSTR(c.name, 5) AS INTEGER) ELSE 999 END, c.name COLLATE NOCASE, c.id"
        courts = get_db().execute(
            query, params
        ).fetchall()
        return render_template("index.html", courts=courts, search=search)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user is not None:
            return redirect(url_for("index"))
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            password_confirm = request.form.get("password_confirm", "")
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip()
            phone = request.form.get("phone", "").strip()
            error = validate_registration(
                username, password, password_confirm, full_name, email, phone
            )
            if error is None and get_db().execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone():
                error = "Tên đăng nhập này đã được sử dụng."

            if error:
                flash(error, "danger")
            else:
                try:
                    cursor = get_db().execute(
                        """
                        INSERT INTO users
                            (username, password_hash, full_name, email, phone, role)
                        VALUES (?, ?, ?, ?, ?, 'khach')
                        """,
                        (
                            username,
                            generate_password_hash(password),
                            full_name,
                            email,
                            phone,
                        ),
                    )
                    get_db().commit()
                except sqlite3.IntegrityError:
                    flash("Tên đăng nhập này đã được sử dụng.", "danger")
                else:
                    session.clear()
                    session["user_id"] = cursor.lastrowid
                    session["_csrf_token"] = secrets.token_urlsafe(32)
                    flash("Đăng ký tài khoản thành công.", "success")
                    return redirect(url_for("index"))
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user is not None:
            return redirect(url_for("index"))
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            user = get_db().execute(
                "SELECT id, password_hash FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            if user is None or not check_password_hash(user["password_hash"], password):
                flash("Tên đăng nhập hoặc mật khẩu không chính xác.", "danger")
            else:
                session.clear()
                session["user_id"] = user["id"]
                session["_csrf_token"] = secrets.token_urlsafe(32)
                flash("Đăng nhập thành công.", "success")
                next_url = request.form.get("next", "")
                return redirect(next_url if is_safe_next_url(next_url) else url_for("index"))
        return render_template("login.html", next_url=request.args.get("next", ""))

    @app.post("/logout")
    @login_required
    def logout():
        session.clear()
        flash("Bạn đã đăng xuất.", "info")
        return redirect(url_for("index"))

    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        if request.method == "POST":
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip()
            phone = request.form.get("phone", "").strip()
            error = validate_profile(full_name, email, phone)
            if error:
                flash(error, "danger")
            else:
                get_db().execute(
                    "UPDATE users SET full_name = ?, email = ?, phone = ? WHERE id = ?",
                    (full_name, email, phone, g.user["id"]),
                )
                get_db().commit()
                flash("Hồ sơ đã được cập nhật.", "success")
                return redirect(url_for("profile"))
        return render_template("profile.html", user=g.user)

    @app.post("/change-password")
    @login_required
    def change_password():
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")
        user = get_db().execute(
            "SELECT password_hash FROM users WHERE id = ?", (g.user["id"],)
        ).fetchone()
        if not check_password_hash(user["password_hash"], current_password):
            flash("Mật khẩu hiện tại không chính xác.", "danger")
        elif len(new_password) < 6:
            flash("Mật khẩu mới phải có ít nhất 6 ký tự.", "danger")
        elif new_password != confirm_password:
            flash("Mật khẩu mới nhập lại không khớp.", "danger")
        else:
            get_db().execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new_password), g.user["id"]),
            )
            get_db().commit()
            flash("Đổi mật khẩu thành công.", "success")
        return redirect(url_for("profile"))

    @app.get("/courts/<int:court_id>")
    def court_detail(court_id):
        db = get_db()
        court = db.execute(
            """
            SELECT c.*, ROUND(COALESCE(AVG(r.rating), 0), 1) AS average_rating,
                   COUNT(r.id) AS review_count
            FROM courts AS c
            LEFT JOIN reviews AS r ON r.court_id = c.id
            WHERE c.id = ?
            GROUP BY c.id
            """,
            (court_id,),
        ).fetchone()
        if court is None:
            abort(404)
        selected_date = request.args.get("date", date.today().isoformat())
        try:
            date.fromisoformat(selected_date)
        except ValueError:
            selected_date = date.today().isoformat()
        slots = build_slots(court)
        occupied = [
            (row["start_time"], row["end_time"])
            for row in db.execute(
                """
                SELECT start_time, end_time FROM bookings
                WHERE court_id = ? AND booking_date = ? AND status != 'cancelled'
                """,
                (court_id, selected_date),
            ).fetchall()
        ]
        slot_rows = [
            {
                "start": start,
                "end": end,
                "available": not any(
                    start < occupied_end and end > occupied_start
                    for occupied_start, occupied_end in occupied
                ),
                "price": calculate_court_price(court, selected_date),
            }
            for start, end in slots
        ]
        services = db.execute(
            "SELECT * FROM services WHERE is_active = 1 ORDER BY name COLLATE NOCASE"
        ).fetchall()
        reviews = db.execute(
            """
            SELECT r.id, r.rating, r.comment, r.created_at, u.username, u.full_name
            FROM reviews AS r
            JOIN users AS u ON u.id = r.user_id
            WHERE r.court_id = ?
            ORDER BY r.created_at DESC, r.id DESC
            """,
            (court_id,),
        ).fetchall()
        existing_review = None
        if g.user is not None and g.user["role"] == "khach":
            existing_review = db.execute(
                "SELECT rating, comment FROM reviews WHERE court_id = ? AND user_id = ?",
                (court_id, g.user["id"]),
            ).fetchone()
        return render_template(
            "court_detail.html",
            court=court,
            reviews=reviews,
            existing_review=existing_review,
            selected_date=selected_date,
            today=date.today().isoformat(),
            slot_rows=slot_rows,
            services=services,
            can_book=bool(court["is_active"] if "is_active" in court.keys() else 1),
        )

    @app.post("/courts/<int:court_id>/reviews")
    @login_required
    def submit_review(court_id):
        if g.user["role"] != "khach":
            abort(403)
        if get_db().execute(
            "SELECT id FROM courts WHERE id = ?", (court_id,)
        ).fetchone() is None:
            abort(404)

        raw_rating = request.form.get("rating", "")
        try:
            rating = int(raw_rating)
        except (TypeError, ValueError):
            rating = 0
        comment = request.form.get("comment", "").strip()
        if rating not in range(1, 6):
            flash("Điểm đánh giá phải là số nguyên từ 1 đến 5 sao.", "danger")
        elif len(comment) > 1000:
            flash("Nhận xét không được vượt quá 1.000 ký tự.", "danger")
        else:
            get_db().execute(
                """
                INSERT INTO reviews (user_id, court_id, rating, comment)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, court_id) DO UPDATE SET
                    rating = excluded.rating,
                    comment = excluded.comment,
                    created_at = CURRENT_TIMESTAMP
                """,
                (g.user["id"], court_id, rating, comment or None),
            )
            get_db().commit()
            flash("Cảm ơn bạn đã gửi đánh giá.", "success")
        return redirect(url_for("court_detail", court_id=court_id))

    @app.post("/courts/<int:court_id>/book")
    @login_required
    def create_booking(court_id):
        if g.user["role"] != "khach":
            abort(403)
        db = get_db()
        court = db.execute(
            "SELECT * FROM courts WHERE id = ? AND COALESCE(is_active, 1) = 1",
            (court_id,),
        ).fetchone()
        if court is None:
            abort(404)

        booking_date = request.form.get("booking_date", "")
        start_time = request.form.get("start_time", "") or request.form.get("slot_start", "")
        end_time = request.form.get("end_time", "")
        try:
            requested_date = date.fromisoformat(booking_date)
        except ValueError:
            flash("Ngày đặt sân không hợp lệ.", "danger")
            return redirect(url_for("court_detail", court_id=court_id))
        if not end_time and start_time not in {slot[0] for slot in build_slots(court)}:
            flash("Khung giờ không hợp lệ.", "danger")
            return redirect(url_for("court_detail", court_id=court_id, date=booking_date))

        valid_slots = dict(build_slots(court))
        if not end_time:
            end_time = valid_slots.get(start_time, "")
        court_amount = calculate_interval_price(court, booking_date, start_time, end_time)
        if court_amount is None:
            flash("Khung giờ không hợp lệ.", "danger")
            return redirect(url_for("court_detail", court_id=court_id, date=booking_date))

        services_amount = 0
        selected_services = []
        for key, quantity_raw in request.form.items():
            if not key.startswith("service_"):
                continue
            try:
                service_id = int(key.split("_", 1)[1])
                quantity = int(quantity_raw)
            except (IndexError, TypeError, ValueError):
                continue
            if quantity <= 0:
                continue
            service = db.execute(
                "SELECT * FROM services WHERE id = ? AND is_active = 1",
                (service_id,),
            ).fetchone()
            if service:
                total = service["price"] * quantity
                services_amount += total
                selected_services.append((service, quantity, total))

        try:
            db.execute("BEGIN IMMEDIATE")
            conflict = db.execute(
                """
                SELECT id FROM bookings
                WHERE court_id = ? AND booking_date = ? AND status != 'cancelled'
                  AND start_time < ? AND end_time > ?
                """,
                (court_id, booking_date, end_time, start_time),
            ).fetchone()
            if conflict:
                db.rollback()
                flash("Khung giờ này vừa được người khác đặt. Vui lòng chọn giờ khác.", "danger")
                return redirect(url_for("court_detail", court_id=court_id, date=booking_date))
            cursor = db.execute(
                """
                INSERT INTO bookings
                    (court_id, user_id, booking_date, start_time, end_time, status,
                     source, customer_name, customer_phone, court_amount, services_amount, total_amount)
                VALUES (?, ?, ?, ?, ?, 'pending', 'customer', ?, ?, ?, ?, ?)
                """,
                (
                    court_id, g.user["id"], booking_date, start_time, end_time,
                    g.user["full_name"], g.user["phone"], court_amount,
                    services_amount, court_amount + services_amount,
                ),
            )
            booking_id = cursor.lastrowid
            db.executemany(
                """
                INSERT INTO booking_services
                    (booking_id, service_id, service_name, quantity, unit_price, total_price)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (booking_id, service["id"], service["name"], quantity,
                     service["price"], total)
                    for service, quantity, total in selected_services
                ],
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            flash("Khung giờ này đã có đơn đặt. Vui lòng chọn giờ khác.", "danger")
            return redirect(url_for("court_detail", court_id=court_id, date=booking_date))
        flash("Đặt sân thành công. Đơn đang chờ quản trị xác nhận.", "success")
        return redirect(url_for("my_bookings"))

    @app.get("/bookings")
    @login_required
    def my_bookings():
        bookings = get_db().execute(
            """
            SELECT b.*, c.name AS court_name, c.location
            FROM bookings b JOIN courts c ON c.id = b.court_id
            WHERE b.user_id = ? ORDER BY b.booking_date DESC, b.start_time DESC, b.id DESC
            """,
            (g.user["id"],),
        ).fetchall()
        return render_template("my_bookings.html", bookings=bookings)

    @app.post("/bookings/<int:booking_id>/cancel")
    @login_required
    def cancel_booking(booking_id):
        db = get_db()
        booking = db.execute(
            "SELECT * FROM bookings WHERE id = ?",
            (booking_id,),
        ).fetchone()
        if booking is None:
            abort(404)
        if g.user["role"] != "admin" and booking["user_id"] != g.user["id"]:
            abort(403)
        if booking["status"] in ("cancelled", "completed"):
            flash("Không thể hủy đơn ở trạng thái hiện tại.", "warning")
        else:
            db.execute("UPDATE bookings SET status = 'cancelled' WHERE id = ?", (booking_id,))
            db.commit()
            flash("Đã hủy đơn đặt sân.", "success")
        return redirect(url_for("admin_bookings") if g.user["role"] == "admin" else url_for("my_bookings"))

    @app.get("/admin")
    @app.get("/admin/dashboard")
    @admin_required
    def admin_dashboard():
        db = get_db()
        today = date.today().isoformat()
        month_prefix = date.today().strftime("%Y-%m")
        revenue_day = db.execute(
            """
            SELECT COALESCE(SUM(total_amount), 0) AS value FROM bookings
            WHERE booking_date = ? AND status != 'cancelled'
            """,
            (today,),
        ).fetchone()["value"]
        revenue_month = db.execute(
            """
            SELECT COALESCE(SUM(total_amount), 0) AS value FROM bookings
            WHERE substr(booking_date, 1, 7) = ? AND status != 'cancelled'
            """,
            (month_prefix,),
        ).fetchone()["value"]
        booking_count = db.execute(
            "SELECT COUNT(*) AS value FROM bookings WHERE status != 'cancelled'"
        ).fetchone()["value"]
        court_count = db.execute(
            "SELECT COUNT(*) AS value FROM courts WHERE COALESCE(is_active, 1) = 1"
        ).fetchone()["value"]
        today_slots = db.execute(
            "SELECT COALESCE(SUM(slot_duration), 0) AS value FROM courts "
            "WHERE COALESCE(is_active, 1) = 1"
        ).fetchone()["value"]
        booked_today = db.execute(
            """
            SELECT COUNT(*) AS value FROM bookings
            WHERE booking_date = ? AND status != 'cancelled'
            """,
            (today,),
        ).fetchone()["value"]
        active_courts = db.execute(
            "SELECT * FROM courts WHERE COALESCE(is_active, 1) = 1"
        ).fetchall()
        total_today_slots = sum(slot_count(court) for court in active_courts)
        occupancy = round(booked_today / max(total_today_slots, 1) * 100, 1)
        top_courts = db.execute(
            """
            SELECT c.name, COUNT(b.id) AS bookings
            FROM courts c LEFT JOIN bookings b
              ON b.court_id = c.id AND b.status != 'cancelled'
            GROUP BY c.id ORDER BY bookings DESC, c.name LIMIT 5
            """,
        ).fetchall()
        monthly = db.execute(
            """
            SELECT booking_date, COALESCE(SUM(total_amount), 0) AS revenue,
                   COUNT(*) AS bookings
            FROM bookings
            WHERE substr(booking_date, 1, 7) = ? AND status != 'cancelled'
            GROUP BY booking_date ORDER BY booking_date
            """,
            (month_prefix,),
        ).fetchall()
        return render_template(
            "admin_dashboard.html",
            revenue_day=revenue_day,
            revenue_month=revenue_month,
            booking_count=booking_count,
            occupancy=occupancy,
            top_courts=top_courts,
            monthly=monthly,
            today=today,
        )

    @app.get("/admin/bookings")
    @admin_required
    def admin_bookings():
        status = request.args.get("status", "")
        params = []
        where = ""
        if status in ("pending", "confirmed", "cancelled", "completed"):
            where = "WHERE b.status = ?"
            params.append(status)
        bookings = get_db().execute(
            """
            SELECT b.*, c.name AS court_name, c.location,
                   u.username
            FROM bookings b JOIN courts c ON c.id = b.court_id
            LEFT JOIN users u ON u.id = b.user_id
            """ + where + """
            ORDER BY b.created_at DESC, b.id DESC
            """,
            params,
        ).fetchall()
        return render_template("admin_bookings.html", bookings=bookings, status=status)

    @app.post("/admin/bookings/<int:booking_id>/<action>")
    @admin_required
    def update_booking_status(booking_id, action):
        if action not in ("confirm", "cancel", "complete"):
            abort(404)
        status = {"confirm": "confirmed", "cancel": "cancelled", "complete": "completed"}[action]
        db = get_db()
        cursor = db.execute("UPDATE bookings SET status = ? WHERE id = ?", (status, booking_id))
        if cursor.rowcount == 0:
            abort(404)
        db.commit()
        flash("Đã cập nhật trạng thái đơn đặt sân.", "success")
        return redirect(url_for("admin_bookings"))

    @app.route("/admin/bookings/counter", methods=["GET", "POST"])
    @admin_required
    def counter_booking():
        db = get_db()
        courts = db.execute(
            "SELECT * FROM courts WHERE COALESCE(is_active, 1) = 1 ORDER BY name"
        ).fetchall()
        services = db.execute(
            "SELECT * FROM services WHERE is_active = 1 ORDER BY name"
        ).fetchall()
        if request.method == "POST":
            try:
                court_id = int(request.form.get("court_id", ""))
                court = db.execute("SELECT * FROM courts WHERE id = ?", (court_id,)).fetchone()
            except (TypeError, ValueError):
                court = None
            booking_date = request.form.get("booking_date", "")
            start_time = request.form.get("start_time", "")
            end_time = request.form.get("end_time", "")
            customer_name = request.form.get("customer_name", "").strip()
            customer_phone = request.form.get("customer_phone", "").strip()
            if court is None:
                flash("Vui lòng chọn sân.", "danger")
            elif not customer_name or not customer_phone:
                flash("Vui lòng nhập tên và số điện thoại khách.", "danger")
            else:
                try:
                    requested_date = date.fromisoformat(booking_date)
                    valid_slots = dict(build_slots(court))
                except (ValueError, TypeError):
                    requested_date = None
                    valid_slots = {}
                if requested_date is None:
                    flash("NgÃ y Ä‘áº·t sÃ¢n khÃ´ng há»£p lá»‡.", "danger")
                elif (court_amount := calculate_interval_price(court, booking_date, start_time, end_time)) is None:
                    flash("Khung giờ đặt không hợp lệ.", "danger")
                else:
                    service_rows = []
                    services_amount = 0
                    for key, quantity_raw in request.form.items():
                        if not key.startswith("service_"):
                            continue
                        try:
                            quantity = int(quantity_raw)
                            service_id = int(key.split("_", 1)[1])
                        except (TypeError, ValueError):
                            continue
                        if quantity > 0:
                            service = db.execute(
                                "SELECT * FROM services WHERE id = ? AND is_active = 1",
                                (service_id,),
                            ).fetchone()
                            if service:
                                total = service["price"] * quantity
                                services_amount += total
                                service_rows.append((service, quantity, total))
                    try:
                        db.execute("BEGIN IMMEDIATE")
                        conflict = db.execute(
                            """
                            SELECT id FROM bookings
                            WHERE court_id = ? AND booking_date = ? AND status != 'cancelled'
                              AND start_time < ? AND end_time > ?
                            """,
                            (court_id, booking_date, end_time, start_time),
                        ).fetchone()
                        if conflict:
                            db.rollback()
                            flash("Khung giờ đã có người đặt.", "danger")
                        else:
                            cursor = db.execute(
                                """
                                INSERT INTO bookings
                                (court_id, user_id, booking_date, start_time, end_time, status,
                                 source, customer_name, customer_phone, court_amount,
                                 services_amount, total_amount)
                                VALUES (?, NULL, ?, ?, ?, 'confirmed', 'counter', ?, ?, ?, ?, ?)
                                """,
                                (court_id, booking_date, start_time, end_time,
                                 customer_name, customer_phone, court_amount,
                                 services_amount, court_amount + services_amount),
                            )
                            booking_id = cursor.lastrowid
                            db.executemany(
                                """
                                INSERT INTO booking_services
                                (booking_id, service_id, service_name, quantity, unit_price, total_price)
                                VALUES (?, ?, ?, ?, ?, ?)
                                """,
                                [(booking_id, s["id"], s["name"], q, s["price"], total)
                                 for s, q, total in service_rows],
                            )
                            db.commit()
                            flash("Đã tạo đơn đặt sân tại quầy.", "success")
                            return redirect(url_for("admin_bookings"))
                    except sqlite3.IntegrityError:
                        db.rollback()
                        flash("Khung giờ đã có đơn đặt.", "danger")
        return render_template(
            "counter_booking.html", courts=courts, services=services,
            today=date.today().isoformat(),
        )

    @app.get("/admin/reports/export")
    @admin_required
    def export_report():
        rows = get_db().execute(
            """
            SELECT b.id, b.booking_date, b.start_time, b.end_time, b.status,
                   b.source, c.name AS court_name, COALESCE(u.full_name, b.customer_name) AS customer_name,
                   b.total_amount
            FROM bookings b JOIN courts c ON c.id = b.court_id
            LEFT JOIN users u ON u.id = b.user_id
            ORDER BY b.booking_date DESC, b.start_time DESC
            """,
        ).fetchall()
        # Excel 2003 SpreadsheetML keeps this export dependency-free. All
        # elements must be in the schema namespace to be recognized by Excel.
        namespace = "urn:schemas-microsoft-com:office:spreadsheet"
        ET.register_namespace("ss", namespace)
        tag = lambda name: f"{{{namespace}}}{name}"
        workbook = ET.Element(tag("Workbook"))
        worksheet = ET.SubElement(workbook, tag("Worksheet"), {tag("Name"): "DonDatSan"})
        data = ET.SubElement(worksheet, tag("Table"))
        headers = ["Mã đơn", "Ngày", "Giờ bắt đầu", "Giờ kết thúc", "Sân",
                   "Khách hàng", "Trạng thái", "Nguồn", "Tổng tiền"]
        header_row = ET.SubElement(data, tag("Row"))
        for header in headers:
            cell = ET.SubElement(header_row, tag("Cell"))
            ET.SubElement(cell, tag("Data"), {tag("Type"): "String"}).text = header
        for row in rows:
            xml_row = ET.SubElement(data, tag("Row"))
            values = [row["id"], row["booking_date"], row["start_time"], row["end_time"],
                      row["court_name"], row["customer_name"] or "", row["status"],
                      row["source"], row["total_amount"]]
            for value in values:
                cell = ET.SubElement(xml_row, tag("Cell"))
                value_type = "Number" if isinstance(value, (int, float)) else "String"
                ET.SubElement(cell, tag("Data"), {tag("Type"): value_type}).text = str(value)
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<?mso-application progid="Excel.Sheet"?>'
            + ET.tostring(workbook, encoding="unicode")
        )
        return Response(
            xml,
            mimetype="application/vnd.ms-excel",
            headers={
                "Content-Disposition": "attachment; filename=bao-cao-dat-san.xls",
                "Cache-Control": "no-store",
            },
        )

    @app.route("/admin/services", methods=["GET", "POST"])
    @admin_required
    def admin_services():
        db = get_db()
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            unit = request.form.get("unit", "lần").strip() or "lần"
            try:
                price = int(request.form.get("price", ""))
            except (TypeError, ValueError):
                price = -1
            if not name or price < 0:
                flash("Tên và giá dịch vụ không hợp lệ.", "danger")
            else:
                db.execute(
                    "INSERT INTO services (name, price, unit) VALUES (?, ?, ?)",
                    (name, price, unit),
                )
                db.commit()
                flash("Đã thêm dịch vụ kèm.", "success")
        services = db.execute("SELECT * FROM services ORDER BY name COLLATE NOCASE").fetchall()
        return render_template("admin_services.html", services=services)

    @app.post("/admin/services/<int:service_id>/toggle")
    @admin_required
    def toggle_service(service_id):
        db = get_db()
        service = db.execute("SELECT * FROM services WHERE id = ?", (service_id,)).fetchone()
        if service is None:
            abort(404)
        db.execute("UPDATE services SET is_active = ? WHERE id = ?", (1 - service["is_active"], service_id))
        db.commit()
        flash("Đã cập nhật trạng thái dịch vụ.", "success")
        return redirect(url_for("admin_services"))

    @app.post("/admin/services/<int:service_id>/delete")
    @admin_required
    def delete_service(service_id):
        db = get_db()
        cursor = db.execute("DELETE FROM services WHERE id = ?", (service_id,))
        if cursor.rowcount == 0:
            abort(404)
        db.commit()
        flash("Đã xóa dịch vụ.", "success")
        return redirect(url_for("admin_services"))

    @app.post("/admin/courts/<int:court_id>/toggle")
    @admin_required
    def toggle_court(court_id):
        db = get_db()
        court = db.execute("SELECT * FROM courts WHERE id = ?", (court_id,)).fetchone()
        if court is None:
            abort(404)
        db.execute(
            "UPDATE courts SET is_active = ? WHERE id = ?",
            (1 - (court["is_active"] if "is_active" in court.keys() else 1), court_id),
        )
        db.commit()
        flash("Đã cập nhật trạng thái bảo trì sân.", "success")
        return redirect(url_for("admin_courts"))

    @app.get("/admin/courts")
    @admin_required
    def admin_courts():
        courts = get_db().execute(
            """
            SELECT c.*, ROUND(COALESCE(AVG(r.rating), 0), 1) AS average_rating,
                   COUNT(r.id) AS review_count
            FROM courts AS c
            LEFT JOIN reviews AS r ON r.court_id = c.id
            GROUP BY c.id
            ORDER BY c.name COLLATE NOCASE, c.id
            """
        ).fetchall()
        return render_template("admin_courts.html", courts=courts)

    @app.route("/admin/courts/new", methods=["GET", "POST"])
    @admin_required
    def create_court():
        if request.method == "POST":
            values, error = validate_court_form(request.form)
            if error:
                flash(error, "danger")
            else:
                db = get_db()
                try:
                    weekday_price = int(request.form.get("weekday_price") or values[2])
                    weekend_price = int(request.form.get("weekend_price") or values[2])
                    opening_time = request.form.get("opening_time", "06:00")
                    closing_time = request.form.get("closing_time", "22:00")
                    slot_duration = int(request.form.get("slot_duration") or 60)
                    is_active = 1 if request.form.get("is_active") == "1" else 0
                except (TypeError, ValueError):
                    flash("Cấu hình sân không hợp lệ.", "danger")
                    return render_template("court_form.html", court=None)
                db.execute(
                    """
                    INSERT INTO courts
                    (name, location, price_per_hour, description, is_active,
                     weekday_price, weekend_price, opening_time, closing_time, slot_duration)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*values, is_active, weekday_price, weekend_price,
                     opening_time, closing_time, slot_duration),
                )
                get_db().commit()
                flash("Đã thêm sân mới.", "success")
                return redirect(url_for("admin_courts"))
        return render_template("court_form.html", court=None)

    @app.route("/admin/courts/<int:court_id>/edit", methods=["GET", "POST"])
    @admin_required
    def edit_court(court_id):
        db = get_db()
        court = db.execute("SELECT * FROM courts WHERE id = ?", (court_id,)).fetchone()
        if court is None:
            abort(404)
        if request.method == "POST":
            values, error = validate_court_form(request.form)
            if error:
                flash(error, "danger")
            else:
                try:
                    weekday_price = int(request.form.get("weekday_price") or values[2])
                    weekend_price = int(request.form.get("weekend_price") or values[2])
                    opening_time = request.form.get("opening_time", "06:00")
                    closing_time = request.form.get("closing_time", "22:00")
                    slot_duration = int(request.form.get("slot_duration") or 60)
                    is_active = 1 if request.form.get("is_active") == "1" else 0
                except (TypeError, ValueError):
                    flash("Cấu hình sân không hợp lệ.", "danger")
                    return render_template("court_form.html", court=court)
                db.execute(
                    """
                    UPDATE courts
                    SET name = ?, location = ?, price_per_hour = ?, description = ?,
                        is_active = ?, weekday_price = ?, weekend_price = ?,
                        opening_time = ?, closing_time = ?, slot_duration = ?
                    WHERE id = ?
                    """,
                    (*values, is_active, weekday_price, weekend_price,
                     opening_time, closing_time, slot_duration, court_id),
                )
                db.commit()
                flash("Đã cập nhật thông tin sân.", "success")
                return redirect(url_for("admin_courts"))
        return render_template("court_form.html", court=court)

    @app.post("/admin/courts/<int:court_id>/delete")
    @admin_required
    def delete_court(court_id):
        cursor = get_db().execute("DELETE FROM courts WHERE id = ?", (court_id,))
        if cursor.rowcount == 0:
            abort(404)
        get_db().commit()
        flash("Đã xóa sân và các đánh giá liên quan.", "success")
        return redirect(url_for("admin_courts"))

    @app.get("/admin/users")
    @admin_required
    def admin_users():
        users = get_db().execute(
            """
            SELECT id, username, full_name, email, phone, role, created_at
            FROM users ORDER BY created_at DESC, id DESC
            """
        ).fetchall()
        return render_template("admin_users.html", users=users)

    @app.errorhandler(403)
    def forbidden(_error):
        return (
            render_template(
                "error.html", code=403, message="Bạn không có quyền truy cập chức năng này."
            ),
            403,
        )

    @app.errorhandler(404)
    def not_found(_error):
        return (
            render_template(
                "error.html", code=404, message="Không tìm thấy nội dung bạn yêu cầu."
            ),
            404,
        )

    @app.cli.command("init-db")
    def init_db_command():
        """Khởi tạo các bảng và tài khoản admin mặc định."""
        init_db(app)
        click.echo("Đã khởi tạo database. Tài khoản mặc định: admin / admin123")

    return app


def validate_registration(username, password, password_confirm, full_name, email, phone):
    if len(username) < 3:
        return "Tên đăng nhập phải có ít nhất 3 ký tự."
    if len(username) > 50:
        return "Tên đăng nhập không được vượt quá 50 ký tự."
    if len(password) < 6:
        return "Mật khẩu phải có ít nhất 6 ký tự."
    if password != password_confirm:
        return "Mật khẩu nhập lại không khớp."
    return validate_profile(full_name, email, phone)


def validate_profile(full_name, email, phone):
    if not full_name or len(full_name) > 120:
        return "Họ tên không được để trống và tối đa 120 ký tự."
    if not EMAIL_PATTERN.fullmatch(email) or len(email) > 254:
        return "Email không hợp lệ."
    if not phone or len(phone) > 30:
        return "Số điện thoại không được để trống và tối đa 30 ký tự."
    return None


def validate_court_form(form):
    name = form.get("name", "").strip()
    location = form.get("location", "").strip()
    description = form.get("description", "").strip()
    try:
        price = int(form.get("price_per_hour", ""))
    except (TypeError, ValueError):
        return None, "Giá thuê phải là số nguyên dương."
    if not name:
        return None, "Tên sân không được để trống."
    if not location:
        return None, "Địa chỉ sân không được để trống."
    if price <= 0:
        return None, "Giá thuê phải lớn hơn 0."
    if len(description) > 2000:
        return None, "Mô tả sân không được vượt quá 2.000 ký tự."
    try:
        weekday_price = int(form.get("weekday_price") or price)
        weekend_price = int(form.get("weekend_price") or price)
        slot_duration = int(form.get("slot_duration") or 60)
        opening_time = datetime.strptime(form.get("opening_time") or "06:00", "%H:%M")
        closing_time = datetime.strptime(form.get("closing_time") or "22:00", "%H:%M")
    except (TypeError, ValueError):
        return None, "Cáº¥u hÃ¬nh giÃ¡, giá» hoáº·c khung giá» khÃ´ng há»£p lá»‡."
    if weekday_price <= 0 or weekend_price <= 0:
        return None, "GiÃ¡ ngÃ y thÆ°á» ng vÃ  cuá»‘i tuáº§n pháº£i lá»›n hÆ¡n 0."
    if closing_time <= opening_time:
        return None, "Giá» Ä‘Ã³ng cá»­a pháº£i sau giá» má»Ÿ cá»­a."
    if slot_duration < 30 or slot_duration > 1440 or slot_duration % 30:
        return None, "Thá»i lÆ°á»£ng slot pháº£i tá»« 30 Ä‘áº¿n 1.440 phÃºt vÃ  chia háº¿t cho 30."
    return (name, location, price, description or None), None


def is_safe_next_url(target):
    if not target or "\\" in target or any(ord(char) < 32 for char in target):
        return False
    parsed = urlsplit(target)
    return (
        target.startswith("/")
        and not target.startswith("//")
        and parsed.scheme == ""
        and parsed.netloc == ""
    )


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_database_path())
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def current_database_path():
    from flask import current_app

    return current_app.config["DATABASE"]


def init_db(app):
    schema_path = BASE_DIR / "schema.sql"
    with closing(sqlite3.connect(app.config["DATABASE"])) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(schema_path.read_text(encoding="utf-8"))
        court_columns = {
            row[1]: row for row in db.execute("PRAGMA table_info(courts)").fetchall()
        }
        for column, definition in {
            "is_active": "INTEGER NOT NULL DEFAULT 1",
            "weekday_price": "INTEGER",
            "weekend_price": "INTEGER",
            "opening_time": "TEXT NOT NULL DEFAULT '06:00'",
            "closing_time": "TEXT NOT NULL DEFAULT '22:00'",
            "slot_duration": "INTEGER NOT NULL DEFAULT 60",
            "image_path": "TEXT",
        }.items():
            if column not in court_columns:
                db.execute(f"ALTER TABLE courts ADD COLUMN {column} {definition}")
        db.execute(
            """
            INSERT OR IGNORE INTO users
                (username, password_hash, full_name, email, phone, role)
            VALUES (?, ?, ?, ?, ?, 'admin')
            """,
            (
                "admin",
                generate_password_hash("admin123"),
                "Quản trị viên",
                "admin@badminton.local",
                "0000000000",
            ),
        )
        db.executemany(
            "INSERT OR IGNORE INTO services (id, name, price, unit) VALUES (?, ?, ?, ?)",
            [(1, "Thuê vợt", 30000, "chiếc"), (2, "Nước suối", 10000, "chai")],
        )
        db.commit()


def seed_default_courts(db):
    """Add the requested sample courts once without changing existing prices or hours."""
    if db.execute(
        "SELECT 1 FROM app_settings WHERE key = 'seeded_courts_1_to_10'"
    ).fetchone():
        return

    locations = [
        "Đường Bắc Sơn, thành phố Thái Nguyên",
        "Đường Lương Ngọc Quyến, thành phố Thái Nguyên",
        "Đường Quang Trung, thành phố Thái Nguyên",
        "Đường Hoàng Văn Thụ, thành phố Thái Nguyên",
        "Khu vực Đồng Quang, thành phố Thái Nguyên",
        "Đường Bắc Sơn, thành phố Thái Nguyên",
        "Đường Lương Ngọc Quyến, thành phố Thái Nguyên",
        "Đường Quang Trung, thành phố Thái Nguyên",
        "Đường Hoàng Văn Thụ, thành phố Thái Nguyên",
        "Khu vực Đồng Quang, thành phố Thái Nguyên",
    ]
    courts = db.execute("SELECT * FROM courts ORDER BY id LIMIT 10").fetchall()
    defaults = {
        "price_per_hour": 80000,
        "weekday_price": None,
        "weekend_price": None,
        "opening_time": "06:00",
        "closing_time": "22:00",
        "slot_duration": 60,
    }
    if courts:
        defaults.update({key: courts[0][key] for key in defaults if key in courts[0].keys()})

    for index in range(10):
        name = f"Sân {index + 1}"
        location = locations[index]
        image = f"courts/court-{index + 1:02}.png"
        description = f"Sân cầu lông tại {location}."
        if index < len(courts):
            db.execute(
                "UPDATE courts SET name = ?, location = ?, description = ?, image_path = ? WHERE id = ?",
                (name, location, description, image, courts[index]["id"]),
            )
        else:
            db.execute(
                """INSERT INTO courts
                   (name, location, price_per_hour, description, image_path,
                    weekday_price, weekend_price, opening_time, closing_time, slot_duration)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (name, location, defaults["price_per_hour"], description, image,
                 defaults["weekday_price"], defaults["weekend_price"],
                 defaults["opening_time"], defaults["closing_time"], defaults["slot_duration"]),
            )
    db.execute(
        "INSERT INTO app_settings (key, value) VALUES ('seeded_courts_1_to_10', '1')"
    )
    db.commit()


app = create_app()
