"""Operator station pages (FR-11).

Pages:
  GET  /operator/stations                         the operator's stations and the new-station form
  POST /operator/stations                         create a station together with its first points
  GET  /operator/stations/<id>                    one station with its points
  POST /operator/stations/<id>/status             change the station status
  POST /operator/stations/<id>/edit               change the name, address and opening hours
  POST /operator/stations/<id>/delete             delete a station without booking history
  POST /operator/stations/<id>/points             add a point
  POST /operator/stations/<id>/points/<pid>       change the price and status of a point
  POST /operator/stations/<id>/points/<pid>/delete  delete a point, never the last one

Only accounts with role 'operator' and a StationOperator row may open these
pages. The SQL is in sql/queries/flask_operator_stations.sql and
sql/queries/flask_operator_points.sql and runs with parameters.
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
POINT_SQL = "flask_operator_points.sql"
ER_ROW_IS_REFERENCED = 1451
ER_DUP_ENTRY = 1062
ER_CHECK = 3819
# Connector values allowed by chk_point_connector.
CONNECTORS = ("CCS2", "Type2", "CHAdeMO", "CCS1", "Type1", "GBT")
# Point rows offered in the new-station form. Empty rows are skipped.
POINT_ROWS = 4
MAX_POWER = Decimal("400")
MAX_PRICE = Decimal("9999.99")
# Status values of the ChargingStation and ChargingPoint ENUM columns.
STATION_STATUSES = ("active", "maintenance", "closed")
POINT_STATUSES = ("operational", "maintenance", "out_of_service")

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


def read_hours(form) -> tuple[time | None, time | None, list[str]]:
    """Read the opening hours from the open_time and close_time fields.

    Input: a form with HH:MM values.
    Output: (open time, close time, error texts). 23:59 becomes 23:59:59, the
    schema default for a station that is open until midnight.
    """
    try:
        open_time = time.fromisoformat(form.get("open_time") or "")
        close_time = time.fromisoformat(form.get("close_time") or "")
    except ValueError:
        return None, None, ["Açılış ve kapanış saatlerini seç."]
    if close_time == time(23, 59):
        # The form has minutes only. 23:59 means open until midnight, like the schema default.
        close_time = time(23, 59, 59)
    if open_time >= close_time:
        # chk_station_hours has the same rule.
        return None, None, ["Açılış saati kapanıştan önce olmalı. Gece yarısını geçen saatler desteklenmiyor."]
    return open_time, close_time, []


def read_name_address(form) -> tuple[str, str, list[str]]:
    """Read the station name and address.

    Input: a form with the name and address fields.
    Output: (name, address, error texts). name is VARCHAR(100), address is TEXT.
    """
    name = (form.get("name") or "").strip()
    address = (form.get("address") or "").strip()
    errors = []
    if not name or len(name) > 100:
        errors.append("İstasyon adı 1–100 karakter olmalı.")
    if not address:
        errors.append("Adres boş olamaz.")
    return name, address, errors


def read_station_form(form) -> tuple[dict, list[dict], list[str]]:
    """Read and check the new-station form.

    Input: request.form with the station fields and POINT_ROWS point rows.
    Output: (station dict, list of point dicts, error texts). The same rules
    are CHECK constraints in MySQL; checking here gives a clear message first.
    """
    station = {key: (form.get(key) or "").strip() for key in ("city", "district")}
    station["name"], station["address"], errors = read_name_address(form)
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

    station["open_time"], station["close_time"], hour_errors = read_hours(form)
    errors.extend(hour_errors)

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


# ---------------------------------------------------------------- point management

def clock(value) -> str:
    """Format a MySQL TIME value for the page.

    Input: the timedelta that mysql.connector returns for a TIME column.
    Output: HH:MM text, for example 08:00. 23:59:59 is shown as 23:59.
    """
    seconds = int(value.total_seconds())
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}"


def station_page(station_id: int):
    """Redirect to one station page.

    Input: the station id.
    Output: a redirect response.
    """
    return redirect(url_for("operator_stations.station_detail", station_id=station_id))


def station_not_found():
    """Send the operator back to the list.

    Input: none.
    Output: a redirect with one message. A missing station and another
    operator's station get the same answer, so ids of others are not revealed.
    """
    flash("İstasyon bulunamadı.", "error")
    return redirect(url_for("operator_stations.list_operator_stations"))


@operator_stations_bp.get("/operator/stations/<int:station_id>")
@operator_required
def station_detail(station_id: int):
    """Show one station of the operator with its points.

    Input: station_id in the URL.
    Output: rendered station page, or a redirect when the station is not the operator's.
    """
    statements = load_statements(POINT_SQL)
    operator_id = g.operator["operator_id"]
    station, points, error = None, [], None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(statements[0], (station_id, operator_id))
            station = cursor.fetchone()
            if station is not None:
                cursor.execute(statements[1], (station_id, operator_id))
                points = cursor.fetchall()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()
    if station is None and error is None:
        return station_not_found()
    opens = clock(station["open_time"]) if station else ""
    closes = clock(station["close_time"]) if station else ""
    return render_template(
        "operator_station.html",
        operator=g.operator,
        station=station,
        opens=opens,
        closes=closes,
        points=points,
        connectors=CONNECTORS,
        station_statuses=STATION_STATUSES,
        point_statuses=POINT_STATUSES,
        error=error,
    )


@operator_stations_bp.post("/operator/stations/<int:station_id>/status")
@operator_required
def update_station_status(station_id: int):
    """Change the status of one station.

    Input: station_id in the URL, status in the form.
    Output: redirect to the station page. A non-active station takes no new
    reservations (trg_reservation_bi), so upcoming bookings are reported.
    """
    status = request.form.get("status", "")
    if status not in STATION_STATUSES:
        flash("Listeden bir istasyon durumu seç.", "error")
        return station_page(station_id)
    statements = load_statements(POINT_SQL)
    operator_id = g.operator["operator_id"]
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            connection.start_transaction()
            cursor.execute(statements[0], (station_id, operator_id))
            station = cursor.fetchone()
            if station is None:
                connection.rollback()
                return station_not_found()
            cursor.execute(statements[6], (status, station_id, operator_id))
            cursor.execute(statements[7], (station_id, None, None))
            upcoming = cursor.fetchone()["upcoming"]
            connection.commit()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_error_text(exc), "error")
        return station_page(station_id)
    finally:
        if connection is not None:
            connection.close()
    flash(f"{station['name']} durumu {status} yapıldı.", "ok")
    if status != "active" and upcoming:
        flash(
            f"Dikkat: bu istasyonda {upcoming} yaklaşan rezervasyon var. Yeni rezervasyon "
            "alınmaz ama mevcut rezervasyonların sürücülerine haber verilmeli.",
            "error",
        )
    return station_page(station_id)


@operator_stations_bp.post("/operator/stations/<int:station_id>/edit")
@operator_required
def edit_station(station_id: int):
    """Change the name, address and opening hours of one station.

    Input: station_id in the URL; name, address, open_time and close_time
    (HH:MM) in the form.
    Output: redirect to the station page. Nothing is saved while an upcoming
    booking would fall outside the new hours, because every booking must lie
    inside the opening hours (trg_reservation_bi).
    """
    name, address, errors = read_name_address(request.form)
    open_time, close_time, hour_errors = read_hours(request.form)
    errors.extend(hour_errors)
    if errors:
        for text in errors:
            flash(text, "error")
        return station_page(station_id)
    statements = load_statements(POINT_SQL)
    operator_id = g.operator["operator_id"]
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            connection.start_transaction()
            # sp_create_reservation locks the point first, so a booking made now waits here.
            cursor.execute(statements[2], (station_id, operator_id))
            if not cursor.fetchall():
                # Every station keeps at least one point, so no row means not this operator's station.
                connection.rollback()
                return station_not_found()
            cursor.execute(statements[8], (station_id, open_time, close_time))
            outside = cursor.fetchone()["outside"]
            if outside:
                connection.rollback()
                flash(
                    f"{outside} yaklaşan rezervasyon yeni saatlerin dışında kalıyor, hiçbir bilgi değişmedi. "
                    "Bu rezervasyonlar bitince veya iptal edilince tekrar dene.",
                    "error",
                )
                return station_page(station_id)
            cursor.execute(statements[9], (name, address, open_time, close_time, station_id, operator_id))
            connection.commit()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_error_text(exc), "error")
        return station_page(station_id)
    finally:
        if connection is not None:
            connection.close()
    flash(f"{name} kaydedildi. Açık: {open_time:%H:%M}–{close_time:%H:%M}.", "ok")
    return station_page(station_id)


@operator_stations_bp.post("/operator/stations/<int:station_id>/delete")
@operator_required
def delete_station(station_id: int):
    """Delete a station of the operator that has no booking history.

    Input: station_id in the URL.
    Output: redirect to the station list. The points and reviews go with the
    station (ON DELETE CASCADE). A station whose points have reservations is
    kept by fk_res_point (error 1451); it can be set to closed instead.
    """
    statements = load_statements(POINT_SQL)
    operator_id = g.operator["operator_id"]
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            connection.start_transaction()
            cursor.execute(statements[0], (station_id, operator_id))
            station = cursor.fetchone()
            if station is None:
                connection.rollback()
                return station_not_found()
            cursor.execute(statements[10], (station_id, operator_id))
            connection.commit()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        if exc.errno == ER_ROW_IS_REFERENCED:
            flash(
                "Bu istasyonun noktalarında rezervasyon geçmişi var, istasyon silinemez. "
                "Kullanımdan kaldırmak için durumunu closed yap.",
                "error",
            )
        else:
            flash(db_error_text(exc), "error")
        return station_page(station_id)
    finally:
        if connection is not None:
            connection.close()
    flash(f"{station['name']} noktalarıyla birlikte silindi.", "ok")
    return redirect(url_for("operator_stations.list_operator_stations"))


@operator_stations_bp.post("/operator/stations/<int:station_id>/points")
@operator_required
def add_point(station_id: int):
    """Add one point to a station of the operator.

    Input: station_id in the URL; point_no, connector_type, power_kw and
    price_per_kwh in the form.
    Output: redirect to the station page. A repeated point_no is rejected by
    uq_point_station_no.
    """
    point, errors = read_point(request.form, "")
    if point is None:
        errors = ["Nokta numarası, güç ve fiyatı doldur."]
    if errors:
        for text in errors:
            flash(text, "error")
        return station_page(station_id)
    statements = load_statements(POINT_SQL)
    operator_id = g.operator["operator_id"]
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            connection.start_transaction()
            # Lock the station's points: the station must be the operator's.
            cursor.execute(statements[2], (station_id, operator_id))
            owned = cursor.fetchall()
            cursor.execute(statements[0], (station_id, operator_id))
            if cursor.fetchone() is None:
                connection.rollback()
                return station_not_found()
            cursor.execute(
                statements[3],
                (
                    station_id,
                    point["point_no"],
                    point["connector_type"],
                    point["power_kw"],
                    point["price_per_kwh"],
                ),
            )
            connection.commit()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_error_text(exc), "error")
        return station_page(station_id)
    finally:
        if connection is not None:
            connection.close()
    flash(f"{point['point_no']} eklendi. İstasyonda artık {len(owned) + 1} nokta var.", "ok")
    return station_page(station_id)


@operator_stations_bp.post("/operator/stations/<int:station_id>/points/<int:point_id>")
@operator_required
def update_point(station_id: int, point_id: int):
    """Change the price and status of one point.

    Input: station_id and point_id in the URL; price_per_kwh and status in the form.
    Output: redirect to the station page. A point that is not operational takes
    no new reservations, so its upcoming bookings are reported.
    """
    price = read_decimal(request.form.get("price_per_kwh"), Decimal("0"), MAX_PRICE)
    status = request.form.get("status", "")
    errors = []
    if price is None:
        errors.append("Fiyat 0 ile 9999.99 TL/kWh arasında olmalı.")
    if status not in POINT_STATUSES:
        errors.append("Listeden bir nokta durumu seç.")
    if errors:
        for text in errors:
            flash(text, "error")
        return station_page(station_id)
    statements = load_statements(POINT_SQL)
    operator_id = g.operator["operator_id"]
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            connection.start_transaction()
            cursor.execute(statements[2], (station_id, operator_id))
            owned = {row["point_id"]: row["point_no"] for row in cursor.fetchall()}
            if not owned:
                # Every station keeps at least one point, so no row means not this operator's station.
                connection.rollback()
                return station_not_found()
            if point_id not in owned:
                connection.rollback()
                flash("Nokta bulunamadı.", "error")
                return station_page(station_id)
            cursor.execute(statements[4], (price, status, point_id, station_id))
            cursor.execute(statements[7], (station_id, point_id, point_id))
            upcoming = cursor.fetchone()["upcoming"]
            connection.commit()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_error_text(exc), "error")
        return station_page(station_id)
    finally:
        if connection is not None:
            connection.close()
    flash(f"{owned[point_id]} güncellendi: {price} TL/kWh, {status}.", "ok")
    if status != "operational" and upcoming:
        flash(
            f"Dikkat: {owned[point_id]} noktasında {upcoming} yaklaşan rezervasyon var. "
            "Yeni rezervasyon alınmaz ama bu sürücülere haber verilmeli.",
            "error",
        )
    return station_page(station_id)


@operator_stations_bp.post("/operator/stations/<int:station_id>/points/<int:point_id>/delete")
@operator_required
def delete_point(station_id: int, point_id: int):
    """Delete one point, but never the last point of a station.

    Input: station_id and point_id in the URL.
    Output: redirect to the station page. The points are locked first, so the
    count cannot change before the DELETE. A point with reservations is kept
    by fk_res_point (error 1451).
    """
    statements = load_statements(POINT_SQL)
    operator_id = g.operator["operator_id"]
    owned = {}
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            connection.start_transaction()
            cursor.execute(statements[2], (station_id, operator_id))
            owned = {row["point_id"]: row["point_no"] for row in cursor.fetchall()}
            if not owned:
                # Every station keeps at least one point, so no row means not this operator's station.
                connection.rollback()
                return station_not_found()
            if point_id not in owned:
                connection.rollback()
                flash("Nokta bulunamadı.", "error")
                return station_page(station_id)
            if len(owned) == 1:
                connection.rollback()
                flash(
                    f"{owned[point_id]} istasyonun son noktası, silinemez. Her istasyonda en az "
                    "bir nokta olmalı. Kullanımdan kaldırmak için durumunu out_of_service yap.",
                    "error",
                )
                return station_page(station_id)
            cursor.execute(statements[5], (point_id, station_id))
            connection.commit()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        if exc.errno == ER_ROW_IS_REFERENCED:
            flash(
                f"{owned.get(point_id, 'Bu')} noktasının rezervasyon geçmişi var, silinemez. "
                "Kullanımdan kaldırmak için durumunu out_of_service yap.",
                "error",
            )
        else:
            flash(db_error_text(exc), "error")
        return station_page(station_id)
    finally:
        if connection is not None:
            connection.close()
    flash(f"{owned[point_id]} silindi.", "ok")
    return station_page(station_id)
