"""Own vehicles page (FR-02) with the Q-09 activity summary.

Pages:
  GET  /vehicles                    the user's vehicles and Q-09 per-vehicle totals
  POST /vehicles                    add a vehicle
  POST /vehicles/<id>/edit          change make, model, battery or connector
  POST /vehicles/<id>/delete        delete a vehicle without booking history

Only drivers (role 'user') own vehicles, so every route needs a signed-in
driver; operators and admins get HTTP 403.
Every statement matches vehicle_id and the signed-in user_id. A connector
change is refused while the car has an upcoming active booking, because the
booking was accepted for the old connector. SQL is in
sql/queries/flask_vehicles.sql and sql/queries/q09_vehicle_activity.sql.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

import mysql.connector
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth import driver_required
from app.db import get_connection
from app.reservations import load_statements

vehicles_bp = Blueprint("vehicles", __name__)

CONNECTORS = ("CCS2", "Type2", "CHAdeMO", "CCS1", "Type1", "GBT")
PLATE_RE = re.compile(r"^[0-9]{2}[A-Z]{1,3}[0-9]{2,4}$")
ER_DUP_ENTRY = 1062
ER_ROW_IS_REFERENCED = 1451
ER_CHECK = 3819


def clean_plate(text: str | None) -> str | None:
    """Normalize a Turkish licence plate.

    Input: raw form text such as '34 abc 123'.
    Output: uppercase plate without spaces ('34ABC123'), or None when the
    format is not province code + 1–3 letters + 2–4 digits.
    """
    plate = (text or "").replace(" ", "").upper()
    return plate if PLATE_RE.fullmatch(plate) else None


def clean_battery(text: str | None) -> Decimal | None:
    """Parse the battery capacity.

    Input: form text such as '77.4' or '77,4'.
    Output: Decimal with at most two decimals in (0, 250], or None.
    The range matches chk_vehicle_battery.
    """
    raw = (text or "").strip().replace(",", ".")
    if not re.fullmatch(r"\d{1,3}(\.\d{1,2})?", raw):
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    return value if Decimal("0") < value <= Decimal("250") else None


def clean_text(text: str | None, limit: int = 50) -> str | None:
    """Validate make or model.

    Input: raw form text and the column length.
    Output: trimmed text, or None when empty or too long.
    """
    value = (text or "").strip()
    return value if 0 < len(value) <= limit else None


def read_vehicle_form(form) -> tuple[dict, list[str]]:
    """Read the shared vehicle fields.

    Input: request.form.
    Output: (values, errors). values holds make, model, battery_kwh and
    connector_type; errors lists Turkish messages for the invalid fields.
    """
    values = {
        "make": clean_text(form.get("make")),
        "model": clean_text(form.get("model")),
        "battery_kwh": clean_battery(form.get("battery_kwh")),
        "connector_type": form.get("connector_type", ""),
    }
    errors = []
    if values["make"] is None or values["model"] is None:
        errors.append("Marka ve model 1–50 karakter olmalı.")
    if values["battery_kwh"] is None:
        errors.append("Batarya kapasitesi 0'dan büyük, en fazla 250 kWh olmalı.")
    if values["connector_type"] not in CONNECTORS:
        errors.append("Soket türünü listeden seç.")
    return values, errors


def vehicle_activity(cursor, user_id: int) -> list[dict]:
    """Run Q-09 for one user.

    Input: an open dictionary cursor and the user id.
    Output: one row per vehicle with total_kwh, total_spend_try and avg_minutes.
    The SELECT is taken from q09_vehicle_activity.sql unchanged; the file's
    @user_id variable is set from the parameter first.
    """
    select_sql = next(
        statement
        for statement in load_statements("q09_vehicle_activity.sql")
        if "SELECT" in statement.upper() and "FROM VEHICLE" in statement.upper()
    )
    cursor.execute("SET @user_id = %s", (user_id,))
    cursor.execute(select_sql)
    return cursor.fetchall()


def db_message(exc: mysql.connector.Error) -> str:
    """Turn a MySQL error into a Turkish form message.

    Input: the error raised by mysql.connector.
    Output: text for the page.
    """
    if exc.errno == ER_DUP_ENTRY:
        return "Bu plaka ile kayıtlı bir araç var."
    if exc.errno == ER_ROW_IS_REFERENCED:
        return (
            "Bu aracın rezervasyon geçmişi var, silinemez. "
            "Geçmiş kayıtlar ödeme ve rapor için saklanır."
        )
    if exc.errno == ER_CHECK:
        return "Değer veritabanı kuralına uymuyor: " + (exc.msg or "")
    return "Veritabanı hatası: " + str(exc)


@vehicles_bp.get("/vehicles")
@driver_required
def list_vehicles():
    """Show the user's vehicles, the add form and Q-09 totals.

    Input: none.
    Output: rendered vehicles page, or the page with a database error.
    """
    user_id = g.current_user["user_id"]
    vehicles, activity, error = [], [], None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            list_sql = load_statements("flask_vehicles.sql")[0]
            cursor.execute(list_sql, (user_id,))
            vehicles = cursor.fetchall()
            activity = vehicle_activity(cursor, user_id)
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()
    return render_template(
        "vehicles.html",
        vehicles=vehicles,
        activity=activity,
        connectors=CONNECTORS,
        error=error,
    )


@vehicles_bp.post("/vehicles")
@driver_required
def add_vehicle():
    """Add a vehicle for the signed-in user.

    Input: form fields plate, make, model, battery_kwh, connector_type.
    Output: redirect to the list. A duplicate plate is rejected by uq_vehicle_plate.
    """
    back = redirect(url_for("vehicles.list_vehicles"))
    plate = clean_plate(request.form.get("plate"))
    values, errors = read_vehicle_form(request.form)
    if plate is None:
        errors.insert(0, "Plaka il kodu + 1–3 harf + 2–4 rakam olmalı, örneğin 34ABC123.")
    if errors:
        for text in errors:
            flash(text, "error")
        return back

    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        try:
            insert_sql = load_statements("flask_vehicles.sql")[1]
            cursor.execute(
                insert_sql,
                (
                    g.current_user["user_id"],
                    plate,
                    values["make"],
                    values["model"],
                    values["battery_kwh"],
                    values["connector_type"],
                ),
            )
            connection.commit()
        finally:
            cursor.close()
        flash(f"{plate} eklendi.", "ok")
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_message(exc), "error")
    finally:
        if connection is not None:
            connection.close()
    return back


@vehicles_bp.post("/vehicles/<int:vehicle_id>/edit")
@driver_required
def edit_vehicle(vehicle_id: int):
    """Update one of the user's vehicles.

    Input: vehicle_id in the URL; make, model, battery_kwh, connector_type in the form.
    Output: redirect to the list. The vehicle row is locked, its upcoming
    active bookings are counted, and a connector change is refused when any exist.
    """
    back = redirect(url_for("vehicles.list_vehicles"))
    values, errors = read_vehicle_form(request.form)
    if errors:
        for text in errors:
            flash(text, "error")
        return back

    user_id = g.current_user["user_id"]
    statements = load_statements("flask_vehicles.sql")
    lock_sql, upcoming_sql, update_sql = statements[2], statements[3], statements[4]
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            connection.start_transaction()
            cursor.execute(lock_sql, (vehicle_id, user_id))
            row = cursor.fetchone()
            if row is None:
                connection.rollback()
                flash("Araç bulunamadı.", "error")
                return back
            if row["connector_type"] != values["connector_type"]:
                cursor.execute(upcoming_sql, (vehicle_id,))
                if cursor.fetchone()["upcoming"] > 0:
                    connection.rollback()
                    flash(
                        "Bu aracın yaklaşan rezervasyonu var. Soket türü, "
                        "rezervasyon bitince veya iptal edilince değiştirilebilir.",
                        "error",
                    )
                    return back
            cursor.execute(
                update_sql,
                (
                    values["make"],
                    values["model"],
                    values["battery_kwh"],
                    values["connector_type"],
                    vehicle_id,
                    user_id,
                ),
            )
            connection.commit()
        finally:
            cursor.close()
        flash("Araç güncellendi.", "ok")
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_message(exc), "error")
    finally:
        if connection is not None:
            connection.close()
    return back


@vehicles_bp.post("/vehicles/<int:vehicle_id>/delete")
@driver_required
def delete_vehicle(vehicle_id: int):
    """Delete one of the user's vehicles.

    Input: vehicle_id in the URL.
    Output: redirect to the list. A vehicle referenced by a reservation is kept
    (fk_res_vehicle ON DELETE RESTRICT, MySQL error 1451).
    """
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        try:
            delete_sql = load_statements("flask_vehicles.sql")[5]
            cursor.execute(delete_sql, (vehicle_id, g.current_user["user_id"]))
            deleted = cursor.rowcount
            connection.commit()
        finally:
            cursor.close()
        if deleted == 1:
            flash("Araç silindi.", "ok")
        else:
            flash("Araç bulunamadı.", "error")
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_message(exc), "error")
    finally:
        if connection is not None:
            connection.close()
    return redirect(url_for("vehicles.list_vehicles"))
