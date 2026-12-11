"""Operator station pages (FR-11).

Pages:
  GET  /operator/stations   the signed-in operator's stations and the new-station form
  POST /operator/stations   create a station together with its first points

Only accounts with role 'operator' and a StationOperator row may open these
pages. The SQL is in sql/queries/flask_operator_stations.sql and runs with parameters.
"""

from __future__ import annotations

from datetime import time
from decimal import Decimal, InvalidOperation
from functools import wraps

import mysql.connector
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth import login_required
from app.db import get_connection
from app.reservations import load_statements

STATION_SQL = "flask_operator_stations.sql"
ER_DUP_ENTRY = 1062
ER_CHECK = 3819
# Connector values allowed by chk_point_connector.
CONNECTORS = ("CCS2", "Type2", "CHAdeMO", "CCS1", "Type1", "GBT")
# Point rows offered in the new-station form. Empty rows are skipped.
POINT_ROWS = 4
MAX_POWER = Decimal("400")
MAX_PRICE = Decimal("9999.99")

operator_stations_bp = Blueprint("operator_stations", __name__)


# ---------------------------------------------------------------- access

def load_operator(user_id: int) -> dict | None:
    """Find the operator row of an account.

    Input: the signed-in user_id.
    Output: dict with operator_id and company_name, or None.
    """
    connection = get_connection()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(load_statements(STATION_SQL)[0], (user_id,))
            return cursor.fetchone()
        finally:
            cursor.close()
    finally:
        connection.close()


def operator_required(view):
    """Allow only signed-in operators that have a StationOperator row.

    Input: a view function.
    Output: the wrapped view with g.operator set. Other roles get HTTP 403.
    """
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        operator = None
        if g.current_user["role"] == "operator":
            try:
                operator = load_operator(g.current_user["user_id"])
            except mysql.connector.Error as exc:
                return render_template("operator_forbidden.html", error=str(exc)), 503
        if operator is None:
            return render_template("operator_forbidden.html", error=None), 403
        g.operator = operator
        return view(*args, **kwargs)
    return wrapped


# ---------------------------------------------------------------- validation

def read_decimal(text: str | None, low: Decimal, high: Decimal) -> Decimal | None:
    """Read a number from a form field.

    Input: raw text such as 41.0151 or 41,0151, and the allowed range.
    Output: the Decimal inside [low, high], or None when it is missing or wrong.
    """
    try:
        value = Decimal((text or "").strip().replace(",", "."))
    except InvalidOperation:
        return None
    if not value.is_finite() or value < low or value > high:
        return None
    return value


def read_point(form, prefix: str) -> tuple[dict | None, list[str]]:
    """Read one charging point from form fields that share a prefix.

    Input: the form and a prefix, for example "" or "_2", added to point_no,
    connector_type, power_kw and price_per_kwh.
    Output: (point dict or None for an empty row, error texts).
    """
    point_no = (form.get(f"point_no{prefix}") or "").strip()
    connector = form.get(f"connector_type{prefix}") or ""
    power_text = (form.get(f"power_kw{prefix}") or "").strip()
    price_text = (form.get(f"price_per_kwh{prefix}") or "").strip()
    # The connector list always has a value, so it does not mark a row as used.
    if not (point_no or power_text or price_text):
        return None, []
    label = point_no or "Numarasız nokta"
    errors = []
    if not point_no or len(point_no) > 10:
        errors.append(f"{label}: nokta numarası 1–10 karakter olmalı, örneğin A1.")
    if connector not in CONNECTORS:
        errors.append(f"{label}: listeden bir soket türü seç.")
    power = read_decimal(power_text, Decimal("0"), MAX_POWER)
    if power is None or power == 0:
        errors.append(f"{label}: güç 0'dan büyük ve en fazla 400 kW olmalı.")
    price = read_decimal(price_text, Decimal("0"), MAX_PRICE)
    if price is None:
        errors.append(f"{label}: fiyat 0 ile 9999.99 TL/kWh arasında olmalı.")
    point = {
        "point_no": point_no,
        "connector_type": connector,
        "power_kw": power,
        "price_per_kwh": price,
    }
    return point, errors


def read_station_form(form) -> tuple[dict, list[dict], list[str]]:
    """Read and check the new-station form.

    Input: request.form with the station fields and POINT_ROWS point rows.
    Output: (station dict, list of point dicts, error texts). The same rules
    are CHECK constraints in MySQL; checking here gives a clear message first.
    """
    errors = []
    station = {key: (form.get(key) or "").strip() for key in ("name", "address", "city", "district")}
    if not station["name"] or len(station["name"]) > 100:
        errors.append("İstasyon adı 1–100 karakter olmalı.")
    if not station["address"]:
        errors.append("Adres boş olamaz.")
    if not station["city"] or len(station["city"]) > 50:
        errors.append("Şehir 1–50 karakter olmalı.")
    if not station["district"] or len(station["district"]) > 50:
        errors.append("İlçe 1–50 karakter olmalı.")

    # DECIMAL(9,6): six digits after the point, as stored by MySQL.
    six = Decimal("0.000001")
    latitude = read_decimal(form.get("latitude"), Decimal("-90"), Decimal("90"))
    longitude = read_decimal(form.get("longitude"), Decimal("-180"), Decimal("180"))
    if latitude is None:
        errors.append("Enlem -90 ile 90 arasında bir sayı olmalı, örneğin 41.015137.")
    if longitude is None:
        errors.append("Boylam -180 ile 180 arasında bir sayı olmalı, örneğin 28.979530.")
    station["latitude"] = latitude.quantize(six) if latitude is not None else None
    station["longitude"] = longitude.quantize(six) if longitude is not None else None

    try:
        open_time = time.fromisoformat(form.get("open_time") or "")
        close_time = time.fromisoformat(form.get("close_time") or "")
    except ValueError:
        open_time = close_time = None
        errors.append("Açılış ve kapanış saatlerini seç.")
    if close_time == time(23, 59):
        # The form has minutes only. 23:59 means open until midnight, like the schema default.
        close_time = time(23, 59, 59)
    if open_time is not None and close_time is not None and open_time >= close_time:
        errors.append("Açılış saati kapanıştan önce olmalı. Gece yarısını geçen saatler desteklenmiyor.")
    station["open_time"] = open_time
    station["close_time"] = close_time

    points = []
    seen = set()
    for row in range(1, POINT_ROWS + 1):
        point, point_errors = read_point(form, f"_{row}")
        errors.extend(point_errors)
        if point is None:
            continue
        key = point["point_no"].casefold()
        if key and key in seen:
            errors.append(f"{point['point_no']}: aynı nokta numarası iki kez girilmiş.")
        seen.add(key)
        points.append(point)
    if not points:
        errors.append("En az bir şarj noktası gir. İstasyon noktasız kaydedilemez.")
    return station, points, errors


def db_error_text(exc: mysql.connector.Error) -> str:
    """Turn a MySQL error from a station or point write into a message.

    Input: the error raised by mysql.connector.
    Output: a Turkish message for known keys, otherwise the MySQL text.
    """
    text = getattr(exc, "msg", None) or str(exc)
    if exc.errno == ER_DUP_ENTRY and "uq_station_location" in text:
        return "Bu enlem ve boylamda zaten bir istasyon var."
    if exc.errno == ER_DUP_ENTRY and "uq_point_station_no" in text:
        return "Bu istasyonda aynı numaralı bir nokta zaten var."
    if exc.errno == ER_CHECK:
        return f"Değer veritabanı kuralına uymuyor: {text}"
    return f"Veritabanı hatası: {text}"


# ---------------------------------------------------------------- writes

def create_station(cursor, operator_id: int, station: dict, points: list[dict]) -> int:
    """Insert one station and its points.

    Input: an open cursor inside a transaction, the operator id, and the
    checked station and point dicts.
    Output: the new station_id. The caller commits or rolls back.
    """
    statements = load_statements(STATION_SQL)
    insert_station, insert_point = statements[2], statements[3]
    cursor.execute(
        insert_station,
        (
            operator_id,
            station["name"],
            station["address"],
            station["city"],
            station["district"],
            station["latitude"],
            station["longitude"],
            station["open_time"],
            station["close_time"],
        ),
    )
    # lastrowid is the AUTO_INCREMENT id of this INSERT, like LAST_INSERT_ID().
    station_id = cursor.lastrowid
    for point in points:
        cursor.execute(
            insert_point,
            (
                station_id,
                point["point_no"],
                point["connector_type"],
                point["power_kw"],
                point["price_per_kwh"],
            ),
        )
    return station_id


# ---------------------------------------------------------------- routes

def render_station_list(form=None, status: int = 200):
    """Render the operator's station list with the new-station form.

    Input: the submitted form to refill after an error, and the HTTP status.
    Output: the rendered page, or the page with a database error.
    """
    stations, error = [], None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(load_statements(STATION_SQL)[1], (g.operator["operator_id"],))
            stations = cursor.fetchall()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()
    return render_template(
        "operator_stations.html",
        operator=g.operator,
        stations=stations,
        connectors=CONNECTORS,
        point_rows=range(1, POINT_ROWS + 1),
        form=form or {},
        error=error,
    ), status


@operator_stations_bp.get("/operator/stations")
@operator_required
def list_operator_stations():
    """Show the signed-in operator's stations.

    Input: none.
    Output: rendered list with the new-station form.
    """
    return render_station_list()


@operator_stations_bp.post("/operator/stations")
@operator_required
def add_operator_station():
    """Create a station together with its first points in one transaction.

    Input: form fields of the station and up to POINT_ROWS points.
    Output: redirect to the list on success. On an error the form is shown
    again with the typed values, and nothing is saved.
    """
    station, points, errors = read_station_form(request.form)
    if errors:
        for text in errors:
            flash(text, "error")
        return render_station_list(request.form, 400)

    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        try:
            connection.start_transaction()
            create_station(cursor, g.operator["operator_id"], station, points)
            connection.commit()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_error_text(exc), "error")
        return render_station_list(request.form, 400)
    finally:
        if connection is not None:
            connection.close()
    flash(f"{station['name']} {len(points)} noktayla eklendi.", "ok")
    return redirect(url_for("operator_stations.list_operator_stations"))
