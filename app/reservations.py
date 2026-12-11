"""Reservation routes: open and cancel a booking.

GET /reservations shows the booking form and the reservation list.
POST /reservations opens a booking with sp_create_reservation.
POST /reservations/<id>/cancel sets a confirmed booking to cancelled.
The SQL lives in sql/queries/flask_*reservation*.sql. Login is not built yet,
so the page asks which driver is acting.
"""

from datetime import date, datetime, time
from pathlib import Path

import mysql.connector
from flask import Blueprint, flash, redirect, render_template, request, url_for

from app.db import get_connection
from scripts.sql_exec import iter_statements

ROOT = Path(__file__).resolve().parents[1]
QUERIES = ROOT / "sql" / "queries"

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


def load_statements(name: str) -> list[str]:
    """Load the statements of one SQL file in sql/queries.

    Input: file name, for example flask_list_reservations.sql.
    Output: statement texts in file order, without comments or semicolons.
    """
    return iter_statements((QUERIES / name).read_text(encoding="utf-8"))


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


@reservations_bp.get("/reservations")
def list_reservations():
    """Show the booking form and the reservations of the chosen driver.

    Input: optional query parameter user_id. Without it every booking is listed
    and the form asks for a driver first.
    Output: rendered reservations page, or the same page with a database error.
    """
    user_id = read_int(request.args.get("user_id"))
    users, vehicles, points, rows = [], [], [], []
    error = None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            users_sql, vehicles_sql, points_sql = load_statements(
                "flask_reservation_options.sql"
            )
            cursor.execute(users_sql)
            users = cursor.fetchall()
            if user_id is not None:
                cursor.execute(vehicles_sql, (user_id,))
                vehicles = cursor.fetchall()
                cursor.execute(points_sql)
                points = cursor.fetchall()
            (list_sql,) = load_statements("flask_list_reservations.sql")
            # user_id is sent twice: once for IS NULL, once for the comparison.
            cursor.execute(list_sql, (user_id, user_id))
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
        user_id=user_id,
        users=users,
        vehicles=vehicles,
        points=points,
        rows=rows,
        today=date.today().isoformat(),
        error=error,
    )


@reservations_bp.post("/reservations")
def create_reservation():
    """Open a confirmed booking.

    Input: form fields user_id, vehicle_id, point_id, day, start and end.
    Output: redirect to the driver's list with a success or error message.
    The CALL runs in one transaction. A SIGNAL from the procedure or the
    trigger rolls it back.
    """
    user_id = read_int(request.form.get("user_id"))
    vehicle_id = read_int(request.form.get("vehicle_id"))
    point_id = read_int(request.form.get("point_id"))
    back = redirect(url_for("reservations.list_reservations", user_id=user_id))
    if user_id is None or vehicle_id is None or point_id is None:
        flash("Kullanıcı, araç ve şarj noktası seç.", "error")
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
    finally:
        if connection is not None:
            connection.close()
    return back


@reservations_bp.post("/reservations/<int:reservation_id>/cancel")
def cancel_reservation(reservation_id: int):
    """Cancel a confirmed booking of the driver before its slot starts.

    Input: reservation_id in the URL, user_id in the form.
    Output: redirect to the driver's list. The row stays with status cancelled.
    """
    user_id = read_int(request.form.get("user_id"))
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
    return redirect(url_for("reservations.list_reservations", user_id=user_id))
