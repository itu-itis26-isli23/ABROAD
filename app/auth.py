"""Registration, login and logout (FR-01), plus the access helpers.

Pages:
  GET/POST /register   create a driver account and sign it in
  GET/POST /login      check e-mail and bcrypt hash, then sign in
  POST     /logout     clear the signed-in account

The signed-in account id is kept in the Flask session under "auth_user_id".
Every page that reads or changes a user's own rows takes the id from
g.current_user, never from the form or the URL. Role and active flag are
reloaded from MySQL on every request, so a deactivated account or a changed
role takes effect at once.
All SQL is in sql/queries/flask_auth.sql and runs with parameters.
"""

from __future__ import annotations

import re
from functools import wraps
from urllib.parse import urlsplit

import bcrypt
import mysql.connector
from flask import (Blueprint, flash, g, redirect, render_template, request,
                   session, url_for)

from app.db import get_connection, load_statements

auth_bp = Blueprint("auth", __name__)

ER_DUP_ENTRY = 1062
ER_CHECK = 3819
MIN_PASSWORD = 8
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9]{10,15}$")
ROLES = {"user": "Sürücü", "operator": "Operatör", "admin": "Yönetici"}


# ---------------------------------------------------------------- validation

def clean_name(text: str | None) -> str | None:
    """Validate a first or last name.

    Input: raw form text.
    Output: the trimmed name, or None when it is empty or longer than 50 characters.
    """
    name = (text or "").strip()
    return name if 0 < len(name) <= 50 else None


def clean_email(text: str | None) -> str | None:
    """Normalize an e-mail address.

    Input: raw form text.
    Output: lowercase address, or None when it is not an address or exceeds 100 characters.
    """
    email = (text or "").strip().lower()
    if len(email) > 100 or not EMAIL_RE.fullmatch(email):
        return None
    return email


def clean_phone(text: str | None) -> tuple[bool, str | None]:
    """Normalize an optional phone number.

    Input: raw form text. Spaces are removed.
    Output: (valid, value). An empty field is valid and returns None.
    The pattern matches chk_user_phone in sql/schema/01_user.sql.
    """
    phone = (text or "").replace(" ", "").strip()
    if not phone:
        return True, None
    return bool(PHONE_RE.fullmatch(phone)), phone


def hash_password(password: str) -> str:
    """Hash a password with bcrypt.

    Input: the plain password.
    Output: the bcrypt hash as text, stored in User.password_hash.
    """
    # bcrypt.hashpw returns bytes; gensalt chooses the default cost of 12.
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def check_password(password: str, password_hash: str) -> bool:
    """Compare a password with a stored bcrypt hash.

    Input: the plain password and the stored hash.
    Output: True when they match. A malformed hash counts as no match.
    """
    try:
        # bcrypt.checkpw re-hashes with the salt inside password_hash.
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:
        return False


def safe_next(target: str | None) -> str | None:
    """Accept only a local path as the post-login redirect.

    Input: the next parameter from the login form.
    Output: the path, or None for an absolute, protocol-relative, backslash,
    or control-character URL.
    """
    if not target:
        return None
    if "\\" in target or any(ord(ch) < 32 for ch in target):
        return None
    parts = urlsplit(target)
    if parts.scheme or parts.netloc or not target.startswith("/") or target.startswith("//"):
        return None
    return target


# ---------------------------------------------------------------- session

def sign_in(user_id: int) -> None:
    """Start a fresh session for an account.

    Input: the account id.
    Output: none. The old session is discarded to prevent session fixation.
    """
    session.clear()
    session["auth_user_id"] = user_id


@auth_bp.before_app_request
def load_signed_in_user() -> None:
    """Load the signed-in account into g.current_user for this request.

    Input: auth_user_id from the Flask session.
    Output: none. g.current_user is a dict or None. An unknown or inactive
    account is signed out.
    """
    g.current_user = None
    user_id = session.get("auth_user_id")
    if user_id is None:
        return
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            (_, _, reload_sql) = load_statements("flask_auth.sql")
            cursor.execute(reload_sql, (user_id,))
            row = cursor.fetchone()
        finally:
            cursor.close()
    except mysql.connector.Error:
        # The page shows its own database error; the visitor stays anonymous.
        return
    finally:
        if connection is not None:
            connection.close()
    if row is None or not row["is_active"]:
        session.pop("auth_user_id", None)
        return
    g.current_user = row


@auth_bp.app_context_processor
def inject_current_user() -> dict:
    """Expose the signed-in account and role labels to every template.

    Input: none.
    Output: current_user and role_labels for Jinja.
    """
    return {"current_user": g.get("current_user"), "role_labels": ROLES}


def login_required(view):
    """Redirect anonymous visitors to the login page.

    Input: a view function.
    Output: the wrapped view. The original path is passed as next.
    """
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("current_user") is None:
            flash("Bu sayfa için giriş yap.", "error")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapped


def roles_required(*roles: str):
    """Allow only signed-in accounts with one of the given roles.

    Input: role names from User.role, for example "user" and "admin".
    Output: a decorator. Anonymous visitors go to the login page; other roles
    get HTTP 403 with the names of the allowed roles.
    """
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.current_user["role"] not in roles:
                allowed = ", ".join(ROLES[role] for role in roles)
                return render_template("forbidden.html", allowed=allowed), 403
            return view(*args, **kwargs)
        return wrapped
    return decorator


# Drivers own vehicles, bookings, sessions, payment methods and reviews.
driver_required = roles_required("user")
admin_required = roles_required("admin")


# ---------------------------------------------------------------- routes

@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Create a driver account (role 'user') and sign it in.

    Input: form fields first_name, last_name, email, phone, password, password2.
    Output: redirect to the profile on success; the form with a message otherwise.
    A duplicate e-mail is rejected by uq_user_email.
    """
    form = request.form
    if request.method == "GET":
        return render_template("register.html", form={})

    first_name = clean_name(form.get("first_name"))
    last_name = clean_name(form.get("last_name"))
    email = clean_email(form.get("email"))
    phone_ok, phone = clean_phone(form.get("phone"))
    password = form.get("password", "")
    errors = []
    if first_name is None or last_name is None:
        errors.append("Ad ve soyad 1–50 karakter olmalı.")
    if email is None:
        errors.append("Geçerli bir e-posta yaz.")
    if not phone_ok:
        errors.append("Telefon + ile başlayabilir ve 10–15 rakam olmalı.")
    if len(password) < MIN_PASSWORD:
        errors.append(f"Şifre en az {MIN_PASSWORD} karakter olmalı.")
    elif password != form.get("password2", ""):
        errors.append("Şifreler aynı değil.")
    if errors:
        for text in errors:
            flash(text, "error")
        return render_template("register.html", form=form), 400

    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        try:
            (_, insert_sql, _) = load_statements("flask_auth.sql")
            cursor.execute(
                insert_sql,
                (first_name, last_name, email, hash_password(password), phone),
            )
            user_id = cursor.lastrowid
            connection.commit()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        if exc.errno == ER_DUP_ENTRY:
            flash("Bu e-posta ile kayıtlı bir hesap var.", "error")
        elif exc.errno == ER_CHECK:
            flash("Değer veritabanı kuralına uymuyor: " + (exc.msg or ""), "error")
        else:
            flash("Veritabanı hatası: " + str(exc), "error")
        return render_template("register.html", form=form), 400
    finally:
        if connection is not None:
            connection.close()

    sign_in(user_id)
    flash("Hesabın açıldı. Hoş geldin.", "ok")
    return redirect(url_for("profile.show_profile"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Sign in with e-mail and password.

    Input: form fields email, password and optional next.
    Output: redirect to next (local paths only) or the profile; the form with a
    message otherwise. Wrong e-mail and wrong password give the same message.
    """
    if request.method == "GET":
        return render_template("login.html", next=request.args.get("next", ""), email="")

    email = clean_email(request.form.get("email")) or ""
    password = request.form.get("password", "")
    next_path = safe_next(request.form.get("next"))
    row = None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            (login_sql, _, _) = load_statements("flask_auth.sql")
            cursor.execute(login_sql, (email,))
            row = cursor.fetchone()
        finally:
            cursor.close()
    except mysql.connector.Error as exc:
        flash("Veritabanına bağlanılamadı: " + str(exc), "error")
        return render_template("login.html", next=next_path or "", email=email), 503
    finally:
        if connection is not None:
            connection.close()

    if row is None or not check_password(password, row["password_hash"]):
        flash("E-posta veya şifre yanlış.", "error")
        return render_template("login.html", next=next_path or "", email=email), 401
    if not row["is_active"]:
        flash("Bu hesap yönetici tarafından pasifleştirildi.", "error")
        return render_template("login.html", next=next_path or "", email=email), 403

    sign_in(row["user_id"])
    flash(f"Giriş yapıldı: {row['first_name']} {row['last_name']}.", "ok")
    if next_path:
        return redirect(next_path)
    if row["role"] == "admin":
        return redirect(url_for("admin.list_users"))
    return redirect(url_for("profile.show_profile"))


@auth_bp.post("/logout")
def logout():
    """Sign out.

    Input: none.
    Output: redirect to the login page with an empty session.
    """
    session.clear()
    flash("Çıkış yapıldı.", "ok")
    return redirect(url_for("auth.login"))
