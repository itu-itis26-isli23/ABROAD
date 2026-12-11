"""Admin account management (FR-12) and the Q-10 report.

Pages (admin role only):
  GET  /admin/users                     filtered, paginated account list
  POST /admin/users                     create a driver, operator or admin account
  POST /admin/users/<id>/role           change the role
  POST /admin/users/<id>/active         activate or deactivate an account
  POST /admin/users/<id>/delete         delete an account without history
  GET  /reports/dormant-users           Q-10: active drivers idle for 90 days

An admin cannot change, deactivate or delete their own account, so the
system always keeps the signed-in admin. trg_user_role_lock refuses a role
change while an operator profile exists. Accounts with reservations cannot be
deleted (fk_res_user ON DELETE RESTRICT); they are deactivated instead.
SQL is in sql/queries/flask_admin_users.sql and q10_dormant_users.sql.
"""

from __future__ import annotations

import mysql.connector
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth import (MIN_PASSWORD, ROLES, admin_required, clean_email,
                      clean_name, clean_phone, hash_password)
from app.db import get_connection
from app.report_access import select_text
from app.reports import run_query_file
from app.reservations import load_statements

admin_bp = Blueprint("admin", __name__)

PAGE_SIZE = 10
ER_DUP_ENTRY = 1062
ER_ROW_IS_REFERENCED = 1451
ER_SIGNAL = 1644
ER_CHECK = 3819


def read_filters(args) -> dict:
    """Read the list filters from the query string.

    Input: request.args with optional role, active ('1' or '0'), q and page.
    Output: dict with role, active, q, page; unknown values become None or 1.
    """
    role = args.get("role") if args.get("role") in ROLES else None
    active_raw = args.get("active")
    active = {"1": 1, "0": 0}.get(active_raw)
    q = (args.get("q") or "").strip().lower() or None
    page_raw = args.get("page", "1")
    page = int(page_raw) if page_raw.isdigit() and int(page_raw) > 0 else 1
    return {"role": role, "active": active, "q": q, "page": page}


def filter_params(filters: dict) -> tuple:
    """Build the WHERE parameters shared by the list and count statements.

    Input: dict from read_filters.
    Output: six values; each filter is sent twice (IS NULL check, comparison).
    The e-mail filter is a substring match with LIKE wildcards escaped.
    """
    like = None
    if filters["q"] is not None:
        escaped = filters["q"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
    return (
        filters["role"], filters["role"],
        filters["active"], filters["active"],
        like, like,
    )


def db_message(exc: mysql.connector.Error) -> str:
    """Turn a MySQL error into a Turkish admin message.

    Input: the error raised by mysql.connector.
    Output: text for the page.
    """
    if exc.errno == ER_DUP_ENTRY:
        return "Bu e-posta ile kayıtlı bir hesap var."
    if exc.errno == ER_ROW_IS_REFERENCED:
        return (
            "Bu hesabın rezervasyon veya ödeme geçmişi var, silinemez. "
            "Hesabı pasifleştir."
        )
    if exc.errno == ER_SIGNAL and "operator profile" in (exc.msg or ""):
        return "Bu kullanıcının operatör profili var. Önce profil kaldırılmalı, rol değişmez."
    if exc.errno == ER_CHECK:
        return "Değer veritabanı kuralına uymuyor: " + (exc.msg or "")
    return "Veritabanı hatası: " + str(exc)


def back_to_list():
    """Redirect to the account list keeping the current filters.

    Input: filter fields copied into the form as hidden inputs.
    Output: a redirect response.
    """
    keep = {key: request.form.get(key) for key in ("role", "active", "q", "page")}
    return redirect(url_for("admin.list_users", **{k: v for k, v in keep.items() if v}))


def is_self(user_id: int) -> bool:
    """Return True when the target account is the signed-in admin.

    Input: target user id.
    Output: bool.
    """
    return user_id == g.current_user["user_id"]


def run_write(sql: str, params: tuple, success: str) -> int:
    """Execute one write statement in its own transaction.

    Input: SQL text, parameters and the message shown on success.
    Output: affected row count (0 on error). Flashes the result.
    """
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        try:
            cursor.execute(sql, params)
            changed = cursor.rowcount
            connection.commit()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(db_message(exc), "error")
        return 0
    finally:
        if connection is not None:
            connection.close()
    if changed:
        flash(success, "ok")
    else:
        flash("Hesap bulunamadı veya değer zaten aynı.", "error")
    return changed


@admin_bp.get("/admin/users")
@admin_required
def list_users():
    """Show one page of accounts with role, status and e-mail filters.

    Input: query parameters role, active, q, page.
    Output: rendered admin page, or the page with a database error.
    """
    filters = read_filters(request.args)
    users, total, error = [], 0, None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            list_sql, count_sql = load_statements("flask_admin_users.sql")[:2]
            params = filter_params(filters)
            offset = (filters["page"] - 1) * PAGE_SIZE
            cursor.execute(list_sql, params + (PAGE_SIZE, offset))
            users = cursor.fetchall()
            cursor.execute(count_sql, params)
            total = cursor.fetchone()["total"]
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()
    pages = max(1, -(-total // PAGE_SIZE))
    return render_template(
        "admin_users.html",
        users=users,
        total=total,
        pages=pages,
        filters=filters,
        roles=ROLES,
        error=error,
    )


@admin_bp.post("/admin/users")
@admin_required
def create_user():
    """Create an account with a chosen role and a temporary password.

    Input: form fields first_name, last_name, email, phone, role, password.
    Output: redirect to the list with a success or error message.
    """
    form = request.form
    first_name = clean_name(form.get("first_name"))
    last_name = clean_name(form.get("last_name"))
    email = clean_email(form.get("email"))
    phone_ok, phone = clean_phone(form.get("phone"))
    role = form.get("new_role")
    password = form.get("password", "")
    errors = []
    if first_name is None or last_name is None:
        errors.append("Ad ve soyad 1–50 karakter olmalı.")
    if email is None:
        errors.append("Geçerli bir e-posta yaz.")
    if not phone_ok:
        errors.append("Telefon + ile başlayabilir ve 10–15 rakam olmalı.")
    if role not in ROLES:
        errors.append("Rolü listeden seç.")
    if len(password) < MIN_PASSWORD:
        errors.append(f"Geçici şifre en az {MIN_PASSWORD} karakter olmalı.")
    if errors:
        for text in errors:
            flash(text, "error")
        return back_to_list()

    insert_sql = load_statements("flask_admin_users.sql")[2]
    run_write(
        insert_sql,
        (first_name, last_name, email, hash_password(password), phone, role),
        f"{email} hesabı {ROLES[role]} rolüyle açıldı.",
    )
    return back_to_list()


@admin_bp.post("/admin/users/<int:user_id>/role")
@admin_required
def change_role(user_id: int):
    """Change the role of another account.

    Input: user_id in the URL, role in the form (field new_role).
    Output: redirect to the list. trg_user_role_lock may refuse the change.
    """
    role = request.form.get("new_role")
    if role not in ROLES:
        flash("Rolü listeden seç.", "error")
    elif is_self(user_id):
        flash("Kendi rolünü değiştiremezsin.", "error")
    else:
        role_sql = load_statements("flask_admin_users.sql")[3]
        run_write(role_sql, (role, user_id), f"Hesap #{user_id} rolü: {ROLES[role]}.")
    return back_to_list()


@admin_bp.post("/admin/users/<int:user_id>/active")
@admin_required
def set_active(user_id: int):
    """Activate or deactivate another account.

    Input: user_id in the URL, active ('1' or '0') in the form.
    Output: redirect to the list. A deactivated account cannot sign in and its
    history stays in place.
    """
    active = {"1": 1, "0": 0}.get(request.form.get("set_active"))
    if active is None:
        flash("Geçersiz durum.", "error")
    elif is_self(user_id):
        flash("Kendi hesabını pasifleştiremezsin.", "error")
    else:
        active_sql = load_statements("flask_admin_users.sql")[4]
        label = "aktifleştirildi" if active else "pasifleştirildi"
        run_write(active_sql, (active, user_id), f"Hesap #{user_id} {label}.")
    return back_to_list()


@admin_bp.post("/admin/users/<int:user_id>/delete")
@admin_required
def delete_user(user_id: int):
    """Delete another account that has no booking history.

    Input: user_id in the URL.
    Output: redirect to the list. Owned vehicles, payment methods, reviews and
    the operator profile go with ON DELETE CASCADE; reservations block the delete.
    """
    if is_self(user_id):
        flash("Kendi hesabını silemezsin.", "error")
    else:
        delete_sql = load_statements("flask_admin_users.sql")[5]
        run_write(delete_sql, (user_id,), f"Hesap #{user_id} silindi.")
    return back_to_list()


@admin_bp.get("/reports/dormant-users")
@admin_required
def dormant_users():
    """Show active drivers without a reservation in the last 90 days (Q-10).

    Input: none.
    Output: rendered report page, or the page with a database error.
    """
    rows, error = run_query_file("q10_dormant_users.sql")
    return render_template(
        "report_dormant_users.html", rows=rows, error=error,
        sql=select_text("q10_dormant_users.sql"), sql_file="sql/queries/q10_dormant_users.sql",
    )
