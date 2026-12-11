"""Own profile page (FR-01).

Pages:
  GET  /profile            account details of the signed-in user
  POST /profile            update first name, last name and phone
  POST /profile/password   change the password after checking the current one

Every statement is scoped to the signed-in user's id. SQL is in
sql/queries/flask_profile.sql.
"""

from __future__ import annotations

import mysql.connector
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth import (MIN_PASSWORD, check_password, clean_name, clean_phone,
                      hash_password, login_required)
from app.db import get_connection
from app.reservations import load_statements

profile_bp = Blueprint("profile", __name__)

ER_CHECK = 3819


@profile_bp.get("/profile")
@login_required
def show_profile():
    """Show the signed-in account.

    Input: none.
    Output: rendered profile page, or the page with a database error.
    """
    account, error = None, None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            (select_sql, _, _, _) = load_statements("flask_profile.sql")
            cursor.execute(select_sql, (g.current_user["user_id"],))
            account = cursor.fetchone()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()
    return render_template("profile.html", account=account, error=error)


@profile_bp.post("/profile")
@login_required
def update_profile():
    """Update name and phone of the signed-in account.

    Input: form fields first_name, last_name and phone (optional).
    Output: redirect to the profile with a success or error message.
    """
    first_name = clean_name(request.form.get("first_name"))
    last_name = clean_name(request.form.get("last_name"))
    phone_ok, phone = clean_phone(request.form.get("phone"))
    back = redirect(url_for("profile.show_profile"))
    if first_name is None or last_name is None:
        flash("Ad ve soyad 1–50 karakter olmalı.", "error")
        return back
    if not phone_ok:
        flash("Telefon + ile başlayabilir ve 10–15 rakam olmalı.", "error")
        return back

    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        try:
            (_, update_sql, _, _) = load_statements("flask_profile.sql")
            cursor.execute(
                update_sql, (first_name, last_name, phone, g.current_user["user_id"])
            )
            connection.commit()
        finally:
            cursor.close()
        flash("Profil güncellendi.", "ok")
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        if exc.errno == ER_CHECK:
            flash("Değer veritabanı kuralına uymuyor: " + (exc.msg or ""), "error")
        else:
            flash("Veritabanı hatası: " + str(exc), "error")
    finally:
        if connection is not None:
            connection.close()
    return back


@profile_bp.post("/profile/password")
@login_required
def change_password():
    """Replace the password hash after verifying the current password.

    Input: form fields current_password, new_password and new_password2.
    Output: redirect to the profile with a success or error message.
    """
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    back = redirect(url_for("profile.show_profile"))
    if len(new) < MIN_PASSWORD:
        flash(f"Yeni şifre en az {MIN_PASSWORD} karakter olmalı.", "error")
        return back
    if new != request.form.get("new_password2", ""):
        flash("Yeni şifreler aynı değil.", "error")
        return back

    user_id = g.current_user["user_id"]
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            (_, _, hash_sql, write_sql) = load_statements("flask_profile.sql")
            cursor.execute(hash_sql, (user_id,))
            row = cursor.fetchone()
            if row is None or not check_password(current, row["password_hash"]):
                flash("Mevcut şifre yanlış.", "error")
                return back
            cursor.execute(write_sql, (hash_password(new), user_id))
            connection.commit()
        finally:
            cursor.close()
        flash("Şifre değiştirildi.", "ok")
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash("Veritabanı hatası: " + str(exc), "error")
    finally:
        if connection is not None:
            connection.close()
    return back
