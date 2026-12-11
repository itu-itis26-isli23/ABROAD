"""Review pages: public station feedback and own-review CRUD (FR-09)."""

import mysql.connector
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth import driver_required
from app.db import get_connection
from app.reservations import db_message, load_statements, read_int

reviews_bp = Blueprint("reviews", __name__)


def _review_statements() -> list[str]:
    statements = load_statements("flask_reviews.sql")
    if len(statements) != 9:
        raise RuntimeError("flask_reviews.sql must contain nine statements")
    return statements


@reviews_bp.route("/reviews", methods=["GET", "POST"])
@driver_required
def my_reviews():
    """Write, edit, delete, and list reviews owned by the signed-in driver.

    Only drivers charge, so only drivers review; other roles get HTTP 403.
    """
    user_id = g.current_user["user_id"]
    statements = _review_statements()
    connection = None
    rows = []
    eligible_stations = []
    error = None

    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            if request.method == "POST":
                raw_review_id = request.form.get("review_id", "").strip()
                review_id = read_int(raw_review_id)
                action = request.form.get("action", "save")
                if action == "delete":
                    if review_id is None:
                        error = "Yorum numarası geçersiz."
                    else:
                        cursor.execute(statements[5], (review_id, user_id))
                        if cursor.rowcount == 0:
                            error = "Yorum bulunamadı veya bu yorumu silme yetkiniz yok."
                        else:
                            connection.commit()
                            flash("Yorum silindi.", "ok")
                            return redirect(url_for("reviews.my_reviews"))
                else:
                    rating = read_int(request.form.get("rating"))
                    comment = request.form.get("comment", "").strip() or None
                    if raw_review_id and review_id is None:
                        error = "Yorum numarası geçersiz."
                    elif rating is None or not 1 <= rating <= 5:
                        error = "Puan 1 ile 5 arasında olmalı."
                    elif review_id is not None:
                        cursor.execute(statements[3], (review_id, user_id))
                        if cursor.fetchone() is None:
                            error = "Yorum bulunamadı veya bu yorumu düzenleme yetkiniz yok."
                        else:
                            cursor.execute(
                                statements[4], (rating, comment, review_id, user_id)
                            )
                            connection.commit()
                            flash("Yorum güncellendi.", "ok")
                            return redirect(url_for("reviews.my_reviews"))
                    else:
                        station_id = read_int(request.form.get("station_id"))
                        if station_id is None:
                            error = "İstasyon seçimi geçersiz."
                        else:
                            cursor.execute(
                                statements[2], (user_id, station_id, rating, comment)
                            )
                            connection.commit()
                            flash("Yorum eklendi.", "ok")
                            return redirect(url_for("reviews.my_reviews"))

            cursor.execute(statements[1], (user_id,))
            rows = cursor.fetchall()
            cursor.execute(statements[0], (user_id, user_id))
            eligible_stations = cursor.fetchall()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        if exc.errno == 1062:
            error = "Bu istasyona zaten bir yorum yazdınız."
        elif exc.errno == 1644:
            error = "Yorum yazmak için bu istasyonda tamamlanmış bir şarj oturumu gerekir."
        elif exc.errno == 3819:
            error = "Puan 1 ile 5 arasında olmalı."
        else:
            error = db_message(exc)
    finally:
        if connection is not None:
            connection.close()

    return render_template(
        "reviews.html",
        rows=rows,
        eligible_stations=eligible_stations,
        error=error,
    )


@reviews_bp.get("/stations/<int:station_id>/reviews")
def station_reviews(station_id: int):
    """Show public reviews and the average rating for one station."""
    if station_id < 1:
        return render_template(
            "station_reviews.html",
            station=None,
            rows=[],
            average=None,
            review_count=0,
            error="İstasyon bulunamadı.",
        ), 404

    connection = None
    station = None
    rows = []
    average = None
    review_count = 0
    error = None
    try:
        statements = _review_statements()
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(statements[6], (station_id,))
            station = cursor.fetchone()
            if station is not None:
                cursor.execute(statements[7], (station_id,))
                rows = cursor.fetchall()
                cursor.execute(statements[8], (station_id,))
                summary = cursor.fetchone()
                average = summary["average"]
                review_count = summary["review_count"]
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        error = db_message(exc)
    finally:
        if connection is not None:
            connection.close()

    if station is None and error is None:
        return render_template(
            "station_reviews.html",
            station=None,
            rows=[],
            average=None,
            review_count=0,
            error="İstasyon bulunamadı.",
        ), 404
    return render_template(
        "station_reviews.html",
        station=station,
        rows=rows,
        average=average,
        review_count=review_count,
        error=error,
    )
