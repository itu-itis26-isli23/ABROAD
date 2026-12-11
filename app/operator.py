"""Operator profile and dashboard pages (FR-10, Q-08)."""

import mysql.connector
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth import clean_phone, login_required
from app.db import get_connection
from app.operator_stations import operator_required
from app.reservations import db_message, load_statements

operator_bp = Blueprint("operator", __name__)


@operator_bp.route("/operator/profile", methods=["GET", "POST"])
@login_required
def operator_profile():
    """Create or update the signed-in operator's company profile."""
    if g.current_user["role"] != "operator":
        return render_template("operator_forbidden.html", error=None), 403

    profile = None
    error = None
    connection = None
    statements = load_statements("flask_operator_profile.sql")
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(statements[0], (g.current_user["user_id"],))
            profile = cursor.fetchone()
            if request.method == "POST":
                company_name = request.form.get("company_name", "").strip()
                phone_ok, contact_phone = clean_phone(request.form.get("contact_phone"))
                tax_no = request.form.get("tax_no", "").strip()
                if not company_name or len(company_name) > 100:
                    error = "Şirket adı 1–100 karakter olmalı."
                elif not phone_ok or contact_phone is None or len(contact_phone) > 20:
                    error = "İletişim telefonu + ile başlayabilir ve 10–15 rakam olmalı."
                elif profile:
                    cursor.execute(
                        statements[2],
                        (
                            company_name,
                            contact_phone,
                            g.current_user["user_id"],
                        ),
                    )
                    connection.commit()
                    flash("Operatör profili güncellendi.", "ok")
                    return redirect(url_for("operator.operator_profile"))
                elif len(tax_no) not in (10, 11) or not tax_no.isdigit():
                    error = "Vergi numarası 10 veya 11 rakam olmalı."
                else:
                    cursor.execute(
                        statements[1],
                        (
                            g.current_user["user_id"],
                            company_name,
                            tax_no,
                            contact_phone,
                        ),
                    )
                    connection.commit()
                    flash("Operatör profili oluşturuldu.", "ok")
                    return redirect(url_for("operator.operator_profile"))
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        if exc.errno == 1062:
            error = "Bu vergi numarası başka bir operatör profili tarafından kullanılıyor."
        elif exc.errno == 3819:
            error = "Şirket bilgileri veritabanı kurallarına uymuyor."
        else:
            error = db_message(exc)
    finally:
        if connection is not None:
            connection.close()

    return render_template("operator_profile.html", profile=profile, error=error)


@operator_bp.get("/operator/dashboard")
@operator_required
def operator_dashboard():
    """Show Q-08 metrics scoped to the signed-in operator."""
    error = None
    rows = []
    connection = None
    try:
        statements = load_statements("q08_operator_dashboard_app.sql")
        if len(statements) != 1:
            raise RuntimeError("q08_operator_dashboard_app.sql must contain one query")
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(statements[0], (g.operator["operator_id"],))
            rows = cursor.fetchall()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        error = db_message(exc)
    finally:
        if connection is not None:
            connection.close()
    return render_template("q08.html", rows=rows, error=error, operator=g.operator)
