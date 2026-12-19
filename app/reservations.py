"""Reservation routes: open and cancel a booking, and the admin delete.

GET /reservations shows the booking form and the reservation list.
POST /reservations opens a booking with sp_create_reservation.
POST /reservations/<id>/cancel sets a confirmed booking to cancelled.
GET /admin/reservations shows all bookings to an admin.
POST /admin/reservations/<id>/delete removes a booking without a session.
The SQL lives in sql/queries/flask_*reservation*.sql. The driver routes act
for g.current_user only; no user id is read from the form or the URL.
"""

from datetime import date, datetime, time

import mysql.connector
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth import admin_required, driver_required
from app.db import get_connection, load_statements  # noqa: F401  (other modules import it from here)

# Bookings shown on one page of the list.
PAGE_SIZE = 20

# Values of Reservation.status, for the admin filter.
STATUSES = ("confirmed", "in_progress", "completed", "cancelled", "no_show")

# MySQL error when a child row still points at the deleted row.
ER_ROW_IS_REFERENCED = 1451

# MESSAGE_TEXT of the SIGNAL lines in sp_create_reservation and
# sp_assert_reservation_refs, shown to the driver in Turkish.
SIGNAL_MESSAGES = {
    "Overlapping active reservation": "Bu nokta seçtiğin saatte dolu.",
    "Vehicle already has an active reservation in this slot": (
        "Bu aracın aynı saatte başka bir rezervasyonu var."
    ),
    "Vehicle does not exist": "Araç bulunamadı.",
    "Vehicle does not belong to the reserving user": "Araç bu kullanıcıya ait değil.",
    "Charging point does not exist": "Şarj noktası bulunamadı.",
    "Charging point is not operational": "Şarj noktası şu an hizmet dışı.",
    "Station is not active": "İstasyon şu an aktif değil.",
    "Connector is not compatible": "Aracın soketi bu noktaya uymuyor.",
    "Reservation is outside station hours": (
        "Saat aralığı istasyonun çalışma saatlerinin dışında."
    ),
}

reservations_bp = Blueprint("reservations", __name__)


def db_message(exc: mysql.connector.Error) -> str:
    """Turn a MySQL error into a message for the page.

    Input: the error raised by mysql.connector.
    Output: the Turkish text of a known SIGNAL, otherwise the MySQL text.
    """
    text = getattr(exc, "msg", None) or str(exc)
    return SIGNAL_MESSAGES.get(text, f"Veritabanı hatası: {text}")


def read_int(value: str | None) -> int | None:
    """Read a positive id from a form field.

    Input: the raw field text.
    Output: the id, or None when the field is empty or not a positive number.
    """
    if value is None or not value.strip().isdigit():
        return None
    number = int(value)
    return number if number > 0 else None


def read_slot(day_text: str, start_text: str, end_text: str) -> tuple[datetime, datetime]:
    """Build the booking slot from the form fields.

    Input: day as 2026-12-28, start and end as 10:00 and 11:00.
    Output: (start, end) on the same day.
    Raises ValueError with a Turkish message when a field is missing or wrong.
    """
    try:
        day = date.fromisoformat(day_text)
        start = time.fromisoformat(start_text)
        end = time.fromisoformat(end_text)
    except ValueError:
        raise ValueError("Tarih ve iki saati de seç.") from None
    if end <= start:
        raise ValueError("Bitiş saati başlangıç saatinden sonra olmalı.")
    return datetime.combine(day, start), datetime.combine(day, end)


def read_page(value: str | None) -> int:
    """Read a page number from the URL.

    Input: the raw page text.
    Output: the page number, 1 when it is missing or wrong.
    """
    return read_int(value) or 1


def form_values(source) -> dict:
    """Collect the booking form values to show them again.

    Input: request.args or request.form.
    Output: city, point_id, day, start and end as text, with the defaults of an empty form.
    """
    return {
        "city": (source.get("city") or "").strip(),
        "point_id": read_int(source.get("point_id")),
        "day": source.get("day") or date.today().isoformat(),
        "start": source.get("start") or "10:00",
        "end": source.get("end") or "11:00",
    }


@reservations_bp.get("/reservations")
@driver_required
def list_reservations():
    """Show the booking form and one page of the signed-in driver's reservations.

    Input: optional query parameters city, point_id, day, start and end (the
    form values, also sent back after a refused booking) and page.
    Output: rendered reservations page, or the same page with a database error.
    """
    user_id = g.current_user["user_id"]
    form = form_values(request.args)
    page = read_page(request.args.get("page"))
    cities, vehicles, points, rows = [], [], [], []
    total = 0
    error = None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            cities_sql, vehicles_sql, points_sql, point_city_sql = load_statements(
                "flask_reservation_options.sql"
            )
            cursor.execute(cities_sql)
            cities = [row["city"] for row in cursor.fetchall()]
            cursor.execute(vehicles_sql, (user_id,))
            vehicles = cursor.fetchall()
            if form["point_id"] is not None and not form["city"]:
                # A point chosen in Q-01 opens the form on its city.
                cursor.execute(point_city_sql, (form["point_id"],))
                found = cursor.fetchone()
                form["city"] = found["city"] if found else ""
            if form["city"]:
                cursor.execute(points_sql, (form["city"],))
                points = cursor.fetchall()
            list_sql, count_sql = load_statements("flask_list_reservations.sql")
            cursor.execute(count_sql, (user_id,))
            total = cursor.fetchone()["total"]
            cursor.execute(list_sql, (user_id, PAGE_SIZE, (page - 1) * PAGE_SIZE))
            rows = cursor.fetchall()
        finally:
            cursor.close()
    except Exception as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()

    return render_template(
        "reservations.html",
        form=form,
        cities=cities,
        vehicles=vehicles,
        points=points,
        rows=rows,
        page=page,
        pages=max(1, -(-total // PAGE_SIZE)),
        total=total,
        error=error,
    )


@reservations_bp.post("/reservations")
@driver_required
def create_reservation():
    """Open a confirmed booking for the signed-in driver.

    Input: form fields vehicle_id, point_id, day, start and end (city only
    keeps the point list).
    Output: redirect to the list with a success message, or back to the form
    with the entered values and an error message.
    The CALL runs in one transaction. A SIGNAL from the procedure or the
    trigger rolls it back. The procedure also checks that the vehicle belongs
    to the driver.
    """
    user_id = g.current_user["user_id"]
    vehicle_id = read_int(request.form.get("vehicle_id"))
    point_id = read_int(request.form.get("point_id"))
    # After an error the form opens again with what the driver entered.
    back = redirect(url_for("reservations.list_reservations", **{
        key: value for key, value in form_values(request.form).items() if value
    }))
    if vehicle_id is None or point_id is None:
        flash("Araç ve şarj noktası seç.", "error")
        return back
    try:
        start, end = read_slot(
            request.form.get("day", ""),
            request.form.get("start", ""),
            request.form.get("end", ""),
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return back
    # The database accepts past slots for the seed, so the form rejects them here.
    if end <= datetime.now():
        flash("Geçmiş bir saate rezervasyon açılamaz.", "error")
        return back

    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        try:
            (call_sql,) = load_statements("flask_create_reservation.sql")
            connection.start_transaction()
            cursor.execute(call_sql, (user_id, vehicle_id, point_id, start, end))
            cursor.execute("SELECT LAST_INSERT_ID()")
            (reservation_id,) = cursor.fetchone()
            connection.commit()
        finally:
            cursor.close()
        flash(
            f"Rezervasyon #{reservation_id} açıldı: {start:%d.%m.%Y %H:%M}–{end:%H:%M}.",
            "ok",
        )
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_message(exc), "error")
        return back
    finally:
        if connection is not None:
            connection.close()
    return redirect(url_for("reservations.list_reservations"))


@reservations_bp.post("/reservations/<int:reservation_id>/cancel")
@driver_required
def cancel_reservation(reservation_id: int):
    """Cancel a confirmed booking of the signed-in driver before its slot starts.

    Input: reservation_id in the URL.
    Output: redirect to the list. The row stays with status cancelled. A booking
    of another driver is not changed, because the UPDATE matches user_id.
    """
    user_id = g.current_user["user_id"]
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        try:
            (cancel_sql,) = load_statements("flask_cancel_reservation.sql")
            cursor.execute(cancel_sql, (reservation_id, user_id))
            changed = cursor.rowcount
            connection.commit()
        finally:
            cursor.close()
        if changed == 1:
            flash(f"Rezervasyon #{reservation_id} iptal edildi.", "ok")
        else:
            flash(
                "Yalnızca henüz başlamamış, onaylı (confirmed) bir rezervasyon iptal edilebilir.",
                "error",
            )
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_message(exc), "error")
    finally:
        if connection is not None:
            connection.close()
    return redirect(url_for("reservations.list_reservations", page=request.form.get("page") or None))


def admin_filters(source) -> dict:
    """Read the filters of the admin list.

    Input: request.args or request.form with optional id, status and q.
    Output: dict with id, status and q; missing or unknown values are None.
    """
    status = source.get("status")
    return {
        "id": read_int(source.get("id")),
        "status": status if status in STATUSES else None,
        "q": (source.get("q") or "").strip().lower() or None,
    }


@reservations_bp.get("/admin/reservations")
@admin_required
def admin_list_reservations():
    """Show one page of all reservations to an admin.

    Input: optional query parameters id, status, q (part of the e-mail) and page.
    Output: rendered admin page, or the same page with a database error.
    """
    filters = admin_filters(request.args)
    page = read_page(request.args.get("page"))
    like = None
    if filters["q"] is not None:
        # % and _ typed by the admin are plain characters, not wildcards.
        escaped = filters["q"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
    params = (
        filters["id"], filters["id"],
        filters["status"], filters["status"],
        like, like,
    )
    rows, total, error = [], 0, None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            list_sql, count_sql, _ = load_statements("flask_admin_reservations.sql")
            cursor.execute(count_sql, params)
            total = cursor.fetchone()["total"]
            cursor.execute(list_sql, params + (PAGE_SIZE, (page - 1) * PAGE_SIZE))
            rows = cursor.fetchall()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()
    return render_template(
        "admin_reservations.html",
        rows=rows,
        filters=filters,
        statuses=STATUSES,
        page=page,
        pages=max(1, -(-total // PAGE_SIZE)),
        total=total,
        error=error,
    )


@reservations_bp.post("/admin/reservations/<int:reservation_id>/delete")
@admin_required
def admin_delete_reservation(reservation_id: int):
    """Delete a booking that never had a charging session.

    Input: reservation_id in the URL; the list filters as hidden form fields.
    Output: redirect to the admin list with a message. A booking with a session
    stays, because fk_session_reservation is ON DELETE RESTRICT (error 1451).
    """
    keep = {key: value for key, value in admin_filters(request.form).items() if value}
    # The deleted row is gone, so a filter on its number would show an empty list.
    back_args = {**keep, "page": request.form.get("page") or None}
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        try:
            _, _, delete_sql = load_statements("flask_admin_reservations.sql")
            cursor.execute(delete_sql, (reservation_id,))
            deleted = cursor.rowcount
            connection.commit()
        finally:
            cursor.close()
        if deleted == 1:
            back_args.pop("id", None)
            flash(f"Rezervasyon #{reservation_id} silindi.", "ok")
        else:
            flash(f"Rezervasyon #{reservation_id} bulunamadı.", "error")
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        if exc.errno == ER_ROW_IS_REFERENCED:
            flash(
                f"Rezervasyon #{reservation_id} silinemez: şarj oturumu var "
                "(fk_session_reservation, ON DELETE RESTRICT, hata 1451).",
                "error",
            )
        else:
            flash(db_message(exc), "error")
    finally:
        if connection is not None:
            connection.close()
    return redirect(url_for("reservations.admin_list_reservations", **back_args))
