"""Charging session routes: start and finish the session of a booking.

POST /reservations/<id>/start opens an active session and sets the booking to
in_progress. POST /sessions/<id>/finish stores energy and cost and sets the
booking to completed. Each action is one transaction. The SQL lives in
sql/queries/flask_start_session.sql and flask_finish_session.sql.
Both routes need a signed-in driver and match the booking to g.current_user,
so a driver cannot start or finish another driver's charging.
"""

from decimal import Decimal, InvalidOperation

import mysql.connector
from flask import Blueprint, flash, g, redirect, request, url_for

from app.auth import driver_required
from app.db import get_connection, load_statements
from app.reservations import db_message

charging_sessions_bp = Blueprint("charging_sessions", __name__)


def read_energy(value: str | None) -> Decimal | None:
    """Read the delivered energy from the form.

    Input: text such as 12.5 or 12,5.
    Output: a positive Decimal with three decimals, or None when it is not valid.
    """
    try:
        energy = Decimal((value or "").strip().replace(",", "."))
    except InvalidOperation:
        return None
    if not energy.is_finite() or energy <= 0:
        return None
    return energy.quantize(Decimal("0.001"))


def back_to_list():
    """Redirect to the page of the reservation list the button was on.

    Input: optional page field in the form.
    Output: redirect response.
    """
    return redirect(url_for("reservations.list_reservations", page=request.form.get("page") or None))


@charging_sessions_bp.post("/reservations/<int:reservation_id>/start")
@driver_required
def start_session(reservation_id: int):
    """Start charging for a confirmed booking of the signed-in driver.

    Input: reservation_id in the URL.
    Output: redirect to the list with a message.
    The booking row is locked first, so two clicks cannot open two sessions.
    """
    user_id = g.current_user["user_id"]
    back = back_to_list()
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            lock_sql, insert_sql, update_sql = load_statements("flask_start_session.sql")
            connection.start_transaction()
            cursor.execute(lock_sql, (reservation_id, user_id))
            booking = cursor.fetchone()
            if booking is None or booking["status"] != "confirmed":
                connection.rollback()
                flash("Yalnızca onaylı (confirmed) bir rezervasyonda şarj başlatılabilir.", "error")
                return back
            if not booking["can_start"]:
                connection.rollback()
                flash(
                    "Şarj, rezervasyon saatinden en fazla 15 dakika önce ve saat bitmeden başlatılabilir.",
                    "error",
                )
                return back
            cursor.execute(insert_sql, (reservation_id,))
            session_id = cursor.lastrowid
            cursor.execute(update_sql, (reservation_id,))
            connection.commit()
        finally:
            cursor.close()
        flash(f"Şarj oturumu #{session_id} başladı.", "ok")
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_message(exc), "error")
    finally:
        if connection is not None:
            connection.close()
    return back


@charging_sessions_bp.post("/sessions/<int:session_id>/finish")
@driver_required
def finish_session(session_id: int):
    """Finish an active session of the signed-in driver and store its energy and cost.

    Input: session_id in the URL, energy_kwh in the form.
    Output: redirect to the list with the cost, or an error message.
    """
    user_id = g.current_user["user_id"]
    back = back_to_list()
    energy = read_energy(request.form.get("energy_kwh"))
    if energy is None:
        flash("Çekilen enerjiyi kWh olarak gir, örneğin 12.5.", "error")
        return back

    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            lock_sql, close_sql, update_sql = load_statements("flask_finish_session.sql")
            connection.start_transaction()
            cursor.execute(lock_sql, (session_id, user_id))
            session = cursor.fetchone()
            if session is None or session["status"] != "active":
                connection.rollback()
                flash("Yalnızca devam eden (active) bir oturum bitirilebilir.", "error")
                return back
            if energy > session["battery_kwh"]:
                connection.rollback()
                flash(
                    f"Enerji, aracın batarya kapasitesini ({session['battery_kwh']} kWh) aşamaz.",
                    "error",
                )
                return back
            cursor.execute(close_sql, (energy, energy, session_id))
            cursor.execute(update_sql, (session["reservation_id"],))
            cursor.execute(
                "SELECT cost FROM ChargingSession WHERE session_id = %s", (session_id,)
            )
            cost = cursor.fetchone()["cost"]
            connection.commit()
        finally:
            cursor.close()
        flash(f"Şarj oturumu #{session_id} bitti: {energy} kWh, {cost} TL.", "ok")
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        if "chk_session_time" in str(exc):
            flash("Oturum başladığı saniyede bitirilemez. Biraz bekleyip tekrar dene.", "error")
        else:
            flash(db_message(exc), "error")
    finally:
        if connection is not None:
            connection.close()
    return back
