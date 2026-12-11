"""Payment method, wallet and payment routes (FR-07, FR-08).

Pages:
  GET  /payment-methods                     saved methods and wallet balance of one user
  POST /payment-methods                     save a new method (masked reference only)
  POST /payment-methods/<id>/default        make a method the user's only default
  POST /payment-methods/<id>/delete         delete an unused method
  POST /wallet/top-up                       add balance to the simulated wallet
  GET  /payments                            payment history, unpaid and failed sessions
  POST /payments                            pay a finished session and create the invoice
  POST /payments/<id>/retry                 retry a failed payment on the same row
  POST /payments/<id>/refund                refund a completed payment
  GET  /payments/<id>/invoice               invoice of one payment

Access: methods, wallet, paying and retrying need a signed-in driver and act
for g.current_user only; no user id is read from the form. A refund is an
admin operation (M2 CRUD table, FR-12). An admin may open /payments?user=<id
or e-mail> to see one driver's payments and refund them. An invoice opens for
its owner and for admins.

All SQL is raw and parameterized. Writes run in one transaction; on any error
the transaction is rolled back and the page shows the reason. The database
rules (uq_method_one_default, chk_method_masked_ref, trg_payment_bi/bu,
chk_user_balance) still apply, so the routes cannot store an invalid row.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

import mysql.connector
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth import admin_required, driver_required, roles_required
from app.db import get_connection

payments_bp = Blueprint("payments", __name__)

METHOD_TYPES = {"credit_card": "Kredi kartı", "debit_card": "Banka kartı", "wallet": "Cüzdan"}
MAX_TOP_UP = Decimal("5000.00")

# MySQL error numbers turned into form messages.
ER_DUP_ENTRY = 1062
ER_ROW_IS_REFERENCED = 1451
ER_SIGNAL = 1644
ER_CHECK = 3819


# ---------------------------------------------------------------- helpers

def _user_id() -> int:
    """Return the id of the signed-in account.

    Input: none. The routes that call it are wrapped in driver_required.
    Output: g.current_user["user_id"].
    """
    return g.current_user["user_id"]


def _db_message(exc: mysql.connector.Error) -> str:
    """Turn a MySQL error into a short Turkish message.

    Input: the error raised by mysql.connector.
    Output: text for the page.
    """
    if exc.errno == ER_DUP_ENTRY and "uq_method_one_default" in str(exc):
        return "Kullanıcının zaten bir varsayılan yöntemi var."
    if exc.errno == ER_DUP_ENTRY and "uq_method_user_ref" in str(exc):
        return "Bu ödeme yöntemi zaten kayıtlı."
    if exc.errno == ER_DUP_ENTRY and "uq_payment_session" in str(exc):
        return "Bu oturumun ödemesi zaten var."
    if exc.errno == ER_ROW_IS_REFERENCED:
        return "Bu yöntem geçmiş bir ödemede kullanıldığı için silinemez."
    if exc.errno == ER_CHECK:
        return "Değer veritabanı kuralına uymuyor: " + (exc.msg or "")
    if exc.errno == ER_SIGNAL:
        return "Veritabanı işlemi reddetti: " + (exc.msg or "")
    return "Veritabanı hatası: " + str(exc)


def _amount(text: str) -> Decimal | None:
    """Parse a money amount with at most two decimals.

    Input: form text such as '150' or '150,50'.
    Output: Decimal, or None when the text is not a valid amount.
    """
    text = text.strip().replace(",", ".")
    if not re.fullmatch(r"\d{1,7}(\.\d{1,2})?", text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _account(cursor, user_id: int) -> dict | None:
    """Name, e-mail and wallet balance of one account.

    Input: an open dictionary cursor and the user id.
    Output: one row, or None when the id does not exist.
    """
    cursor.execute(
        "SELECT user_id, CONCAT(first_name, ' ', last_name) AS full_name, email, role, balance "
        "FROM `User` WHERE user_id = %s",
        (user_id,),
    )
    return cursor.fetchone()


def _find_account(cursor, text: str) -> dict | None:
    """Find the account an admin typed in the payment lookup.

    Input: an open dictionary cursor and a user id or an e-mail address.
    Output: the _account row, or None when nothing matches.
    """
    text = text.strip()
    if text.isdigit():
        return _account(cursor, int(text))
    cursor.execute("SELECT user_id FROM `User` WHERE email = %s", (text.lower(),))
    row = cursor.fetchone()
    return _account(cursor, row["user_id"]) if row else None


def _methods(cursor, user_id: int) -> list[dict]:
    """Saved methods of one user with how many payments used each.

    Input: an open dictionary cursor and the user id.
    Output: method rows, default first.
    """
    cursor.execute(
        "SELECT m.method_id, m.type, m.label, m.masked_ref, m.is_default, "
        "       COUNT(p.payment_id) AS used_in "
        "FROM PaymentMethod AS m "
        "LEFT JOIN Payment AS p ON p.method_id = m.method_id "
        "WHERE m.user_id = %s "
        "GROUP BY m.method_id, m.type, m.label, m.masked_ref, m.is_default "
        "ORDER BY m.is_default DESC, m.method_id",
        (user_id,),
    )
    return cursor.fetchall()


def _run(work) -> bool:
    """Run one write transaction and flash the outcome.

    Input: a function work(cursor) that performs the writes and returns a success
    message, or raises ValueError with a message for the user.
    Output: True when committed, False when rolled back.
    """
    connection = None
    try:
        connection = get_connection()
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        try:
            message = work(cursor)
        finally:
            cursor.close()
        connection.commit()
        flash(message, "ok")
        return True
    except ValueError as exc:
        if connection is not None:
            connection.rollback()
        flash(str(exc), "error")
    except mysql.connector.Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        flash(_db_message(exc), "error")
    finally:
        if connection is not None and connection.is_connected():
            connection.close()
    return False


def _next_invoice_no(cursor) -> str:
    """Next invoice number of the current year.

    Input: an open cursor inside the payment transaction.
    Output: 'INV-YYYY-NNNNNN', one above the highest number of that year.
    The FOR UPDATE read locks the index range, so two payments in parallel
    cannot take the same number; uq_payment_invoice is the final guard.
    """
    cursor.execute(
        "SELECT CONCAT('INV-', YEAR(CURDATE()), '-') AS prefix, "
        "       COALESCE(MAX(CAST(SUBSTRING(invoice_no, 10) AS UNSIGNED)), 0) AS last_no "
        "FROM Payment "
        "WHERE invoice_no LIKE CONCAT('INV-', YEAR(CURDATE()), '-%') "
        "FOR UPDATE"
    )
    row = cursor.fetchone()
    return f"{row['prefix']}{int(row['last_no']) + 1:06d}"


def _charge(cursor, user_id: int, method_id: int, amount: Decimal) -> tuple[bool, str]:
    """Collect the amount with the chosen method.

    Input: open cursor in the transaction, user id, method id, amount.
    Output: (paid, method_type). A card is always accepted (simulated). A wallet
    payment locks the user row, checks the balance and subtracts the amount;
    without enough balance nothing is subtracted and paid is False.
    """
    cursor.execute(
        "SELECT type FROM PaymentMethod WHERE method_id = %s AND user_id = %s",
        (method_id, user_id),
    )
    method = cursor.fetchone()
    if method is None:
        raise ValueError("Bu ödeme yöntemi seçili kullanıcıya ait değil.")
    if method["type"] != "wallet":
        return True, method["type"]
    cursor.execute("SELECT balance FROM `User` WHERE user_id = %s FOR UPDATE", (user_id,))
    balance = cursor.fetchone()["balance"]
    if balance < amount:
        return False, "wallet"
    cursor.execute(
        "UPDATE `User` SET balance = balance - %s WHERE user_id = %s",
        (amount, user_id),
    )
    return True, "wallet"


# ---------------------------------------------------------------- FR-08 methods

@payments_bp.get("/payment-methods")
@driver_required
def list_methods():
    """Show the signed-in driver's saved methods, wallet balance and forms.

    Input: none.
    Output: rendered payment_methods.html.
    """
    user_id = _user_id()
    account, methods, error = None, [], None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            account = _account(cursor, user_id)
            methods = _methods(cursor, user_id)
        finally:
            cursor.close()
    except Exception as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()
    return render_template(
        "payment_methods.html",
        account=account, methods=methods,
        method_types=METHOD_TYPES, max_top_up=MAX_TOP_UP, error=error,
    )


@payments_bp.post("/payment-methods")
@driver_required
def add_method():
    """Save a new payment method for the active user.

    Input: form fields type, label, last4 (cards only) and is_default.
    Output: redirect to the list with a success or error message.
    Only the last four digits are accepted; the masked reference is built here.
    """
    user_id = _user_id()
    method_type = request.form.get("type", "")
    label = request.form.get("label", "").strip()
    last4 = request.form.get("last4", "").strip()
    make_default = request.form.get("is_default") == "on"

    def work(cursor):
        if method_type not in METHOD_TYPES:
            raise ValueError("Geçersiz ödeme yöntemi türü.")
        if not 1 <= len(label) <= 50:
            raise ValueError("Etiket 1 ile 50 karakter arasında olmalı.")
        if method_type == "wallet":
            masked = "WALLET"
        else:
            if not re.fullmatch(r"\d{4}", last4):
                raise ValueError("Kart için yalnızca son 4 hane girilir (ör. 1234).")
            masked = f"**** **** **** {last4}"
        cursor.execute(
            "SELECT COUNT(*) AS n FROM PaymentMethod WHERE user_id = %s FOR UPDATE",
            (user_id,),
        )
        first_method = cursor.fetchone()["n"] == 0
        is_default = make_default or first_method
        if is_default:
            # uq_method_one_default allows one default per user, so clear the old one first.
            cursor.execute(
                "UPDATE PaymentMethod SET is_default = FALSE "
                "WHERE user_id = %s AND is_default = TRUE",
                (user_id,),
            )
        cursor.execute(
            "INSERT INTO PaymentMethod (user_id, type, label, masked_ref, is_default) "
            "VALUES (%s, %s, %s, %s, %s)",
            (user_id, method_type, label, masked, is_default),
        )
        return f"'{label}' kaydedildi" + (" ve varsayılan yapıldı." if is_default else ".")

    _run(work)
    return redirect(url_for("payments.list_methods"))


@payments_bp.post("/payment-methods/<int:method_id>/default")
@driver_required
def make_default(method_id: int):
    """Make one method the active user's only default.

    Input: method id in the URL.
    Output: redirect to the list.
    """
    user_id = _user_id()

    def work(cursor):
        cursor.execute(
            "SELECT label FROM PaymentMethod WHERE method_id = %s AND user_id = %s FOR UPDATE",
            (method_id, user_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError("Yöntem bulunamadı.")
        cursor.execute(
            "UPDATE PaymentMethod SET is_default = FALSE "
            "WHERE user_id = %s AND is_default = TRUE",
            (user_id,),
        )
        cursor.execute(
            "UPDATE PaymentMethod SET is_default = TRUE WHERE method_id = %s AND user_id = %s",
            (method_id, user_id),
        )
        return f"'{row['label']}' artık varsayılan yöntem."

    _run(work)
    return redirect(url_for("payments.list_methods"))


@payments_bp.post("/payment-methods/<int:method_id>/delete")
@driver_required
def delete_method(method_id: int):
    """Delete a method that no payment uses.

    Input: method id in the URL.
    Output: redirect to the list. fk_payment_method (ON DELETE RESTRICT) blocks
    a used method. When the default is deleted, the oldest remaining method
    becomes the default so the user keeps exactly one.
    """
    user_id = _user_id()

    def work(cursor):
        cursor.execute(
            "SELECT label, is_default FROM PaymentMethod "
            "WHERE method_id = %s AND user_id = %s FOR UPDATE",
            (method_id, user_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError("Yöntem bulunamadı.")
        cursor.execute(
            "DELETE FROM PaymentMethod WHERE method_id = %s AND user_id = %s",
            (method_id, user_id),
        )
        if row["is_default"]:
            cursor.execute(
                "UPDATE PaymentMethod SET is_default = TRUE "
                "WHERE user_id = %s ORDER BY method_id LIMIT 1",
                (user_id,),
            )
        return f"'{row['label']}' silindi."

    _run(work)
    return redirect(url_for("payments.list_methods"))


@payments_bp.post("/wallet/top-up")
@driver_required
def top_up():
    """Add money to the active user's simulated wallet.

    Input: form field amount, more than 0 and at most 5,000 TRY.
    Output: redirect to the list. The user row is locked while the balance changes.
    """
    user_id = _user_id()
    amount = _amount(request.form.get("amount", ""))

    def work(cursor):
        if amount is None or amount <= 0 or amount > MAX_TOP_UP:
            raise ValueError("Tutar 0'dan büyük ve en fazla 5.000,00 TL olmalı.")
        cursor.execute("SELECT balance FROM `User` WHERE user_id = %s FOR UPDATE", (user_id,))
        if cursor.fetchone() is None:
            raise ValueError("Kullanıcı bulunamadı.")
        cursor.execute(
            "UPDATE `User` SET balance = balance + %s WHERE user_id = %s",
            (amount, user_id),
        )
        return f"Cüzdana {amount} TL yüklendi."

    _run(work)
    return redirect(url_for("payments.list_methods"))


# ---------------------------------------------------------------- FR-07 payments

HISTORY_SQL = (
    "SELECT p.payment_id, p.invoice_no, p.amount, p.status, p.paid_at, "
    "       m.label AS method_label, m.type AS method_type, "
    "       s.session_id, s.end_time, s.energy_kwh, "
    "       st.name AS station_name, cp.point_no "
    "FROM Payment AS p "
    "JOIN ChargingSession AS s ON s.session_id = p.session_id "
    "JOIN Reservation AS r ON r.reservation_id = s.reservation_id "
    "JOIN ChargingPoint AS cp ON cp.point_id = r.point_id "
    "JOIN ChargingStation AS st ON st.station_id = cp.station_id "
    "JOIN PaymentMethod AS m ON m.method_id = p.method_id "
    "WHERE r.user_id = %s "
    "ORDER BY s.end_time DESC"
)

UNPAID_SQL = (
    "SELECT s.session_id, s.end_time, s.energy_kwh, s.cost, s.status, "
    "       st.name AS station_name, cp.point_no "
    "FROM ChargingSession AS s "
    "JOIN Reservation AS r ON r.reservation_id = s.reservation_id "
    "JOIN ChargingPoint AS cp ON cp.point_id = r.point_id "
    "JOIN ChargingStation AS st ON st.station_id = cp.station_id "
    "WHERE r.user_id = %s AND s.status <> 'active' "
    "  AND NOT EXISTS (SELECT 1 FROM Payment AS p WHERE p.session_id = s.session_id) "
    "ORDER BY s.end_time"
)


@payments_bp.get("/payments")
@roles_required("user", "admin")
def list_payments():
    """Show invoices, unpaid sessions and failed payments.

    Input: for a driver nothing, the page shows the driver's own payments.
    For an admin the optional query parameter user (user id or e-mail) chooses
    the driver whose payments are shown, read-only except the refund button.
    Output: rendered payments.html.
    """
    is_admin = g.current_user["role"] == "admin"
    lookup = request.args.get("user", "").strip() if is_admin else ""
    account, methods, history, unpaid, error = None, [], [], [], None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            if is_admin:
                account = _find_account(cursor, lookup) if lookup else None
                if lookup and account is None:
                    flash("Bu numara veya e-postayla bir hesap yok.", "error")
            else:
                account = _account(cursor, _user_id())
                methods = _methods(cursor, account["user_id"])
                cursor.execute(UNPAID_SQL, (account["user_id"],))
                unpaid = cursor.fetchall()
            if account is not None:
                cursor.execute(HISTORY_SQL, (account["user_id"],))
                history = cursor.fetchall()
        finally:
            cursor.close()
    except Exception as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()
    return render_template(
        "payments.html",
        is_admin=is_admin, lookup=lookup, account=account, methods=methods,
        history=history, unpaid=unpaid, method_types=METHOD_TYPES, error=error,
    )


@payments_bp.post("/payments")
@driver_required
def pay_session():
    """Pay a finished session and create its invoice.

    Input: form fields session_id and method_id.
    Output: redirect to the payment list. In one transaction the Payment row is
    inserted as 'pending' with amount = session cost, then set to 'completed'
    (card, or wallet with enough balance) or 'failed' (wallet without balance).
    trg_payment_bi checks owner, finished session and amount again.
    """
    user_id = _user_id()
    session_id = request.form.get("session_id", type=int)
    method_id = request.form.get("method_id", type=int)

    def work(cursor):
        cursor.execute(
            "SELECT s.cost FROM ChargingSession AS s "
            "JOIN Reservation AS r ON r.reservation_id = s.reservation_id "
            "WHERE s.session_id = %s AND r.user_id = %s AND s.status <> 'active' "
            "  AND NOT EXISTS (SELECT 1 FROM Payment AS p WHERE p.session_id = s.session_id) "
            "FOR UPDATE",
            (session_id, user_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError("Ödenecek bitmiş bir oturum bulunamadı ya da oturum zaten ödenmiş.")
        amount = row["cost"]
        invoice_no = _next_invoice_no(cursor)
        cursor.execute(
            "INSERT INTO Payment (session_id, method_id, amount, status, invoice_no) "
            "VALUES (%s, %s, %s, 'pending', %s)",
            (session_id, method_id, amount, invoice_no),
        )
        payment_id = cursor.lastrowid
        paid, _ = _charge(cursor, user_id, method_id, amount)
        if paid:
            cursor.execute(
                "UPDATE Payment SET status = 'completed', paid_at = NOW() WHERE payment_id = %s",
                (payment_id,),
            )
            return f"{invoice_no} ödendi: {amount} TL."
        cursor.execute(
            "UPDATE Payment SET status = 'failed' WHERE payment_id = %s", (payment_id,)
        )
        return f"{invoice_no} oluşturuldu ama cüzdan bakiyesi yetmedi; ödeme başarısız. Yeniden denenebilir."

    _run(work)
    return redirect(url_for("payments.list_payments"))


@payments_bp.post("/payments/<int:payment_id>/retry")
@driver_required
def retry_payment(payment_id: int):
    """Retry a failed payment on the same row.

    Input: payment id in the URL, form field method_id.
    Output: redirect to the payment list. session_id is UNIQUE, so the retry
    updates the failed row (failed -> completed) instead of inserting a new one.
    """
    user_id = _user_id()
    method_id = request.form.get("method_id", type=int)

    def work(cursor):
        cursor.execute(
            "SELECT p.amount, p.invoice_no FROM Payment AS p "
            "JOIN ChargingSession AS s ON s.session_id = p.session_id "
            "JOIN Reservation AS r ON r.reservation_id = s.reservation_id "
            "WHERE p.payment_id = %s AND r.user_id = %s AND p.status = 'failed' "
            "FOR UPDATE",
            (payment_id, user_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError("Yeniden denenecek başarısız bir ödeme bulunamadı.")
        paid, _ = _charge(cursor, user_id, method_id, row["amount"])
        if not paid:
            raise ValueError("Cüzdan bakiyesi yetmiyor. Bakiye yükleyip tekrar dene.")
        cursor.execute(
            "UPDATE Payment SET method_id = %s, status = 'completed', paid_at = NOW() "
            "WHERE payment_id = %s AND status = 'failed'",
            (method_id, payment_id),
        )
        return f"{row['invoice_no']} yeniden denendi ve ödendi."

    _run(work)
    return redirect(url_for("payments.list_payments"))


@payments_bp.post("/payments/<int:payment_id>/refund")
@admin_required
def refund_payment(payment_id: int):
    """Refund a completed payment (admin only, M2 CRUD table).

    Input: payment id in the URL.
    Output: redirect to the payment list of the driver who paid.
    completed -> refunded; a wallet payment also returns the amount to that
    driver's balance in the same transaction.
    """
    owner = {}

    def work(cursor):
        cursor.execute(
            "SELECT p.amount, p.invoice_no, m.type, r.user_id FROM Payment AS p "
            "JOIN PaymentMethod AS m ON m.method_id = p.method_id "
            "JOIN ChargingSession AS s ON s.session_id = p.session_id "
            "JOIN Reservation AS r ON r.reservation_id = s.reservation_id "
            "WHERE p.payment_id = %s AND p.status = 'completed' "
            "FOR UPDATE",
            (payment_id,),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError("İade edilecek tamamlanmış bir ödeme bulunamadı.")
        user_id = owner["user_id"] = row["user_id"]
        cursor.execute(
            "UPDATE Payment SET status = 'refunded' WHERE payment_id = %s AND status = 'completed'",
            (payment_id,),
        )
        if row["type"] == "wallet":
            cursor.execute(
                "UPDATE `User` SET balance = balance + %s WHERE user_id = %s",
                (row["amount"], user_id),
            )
            return f"{row['invoice_no']} iade edildi; {row['amount']} TL cüzdana döndü."
        return f"{row['invoice_no']} iade edildi."

    _run(work)
    return redirect(url_for("payments.list_payments", user=owner.get("user_id")))


@payments_bp.get("/payments/<int:payment_id>/invoice")
@roles_required("user", "admin")
def invoice(payment_id: int):
    """Show one invoice to its owner or to an admin.

    Input: payment id in the URL.
    Output: rendered invoice.html, or a redirect when a driver opens another
    driver's invoice (the WHERE clause does not find it).
    """
    # NULL lets an admin open every invoice; a driver only matches the own ones.
    user_id = None if g.current_user["role"] == "admin" else _user_id()
    connection = get_connection()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(
                "SELECT p.payment_id, p.invoice_no, p.amount, p.status, p.paid_at, "
                "       m.label AS method_label, m.masked_ref, "
                "       s.session_id, s.start_time, s.end_time, s.energy_kwh, s.status AS session_status, "
                "       cp.point_no, cp.connector_type, cp.price_per_kwh, "
                "       st.name AS station_name, st.address, st.district, st.city, "
                "       so.company_name, "
                "       CONCAT(u.first_name, ' ', u.last_name) AS customer, v.plate "
                "FROM Payment AS p "
                "JOIN PaymentMethod AS m ON m.method_id = p.method_id "
                "JOIN ChargingSession AS s ON s.session_id = p.session_id "
                "JOIN Reservation AS r ON r.reservation_id = s.reservation_id "
                "JOIN `User` AS u ON u.user_id = r.user_id "
                "JOIN Vehicle AS v ON v.vehicle_id = r.vehicle_id "
                "JOIN ChargingPoint AS cp ON cp.point_id = r.point_id "
                "JOIN ChargingStation AS st ON st.station_id = cp.station_id "
                "JOIN StationOperator AS so ON so.operator_id = st.operator_id "
                "WHERE p.payment_id = %s AND (%s IS NULL OR r.user_id = %s)",
                (payment_id, user_id, user_id),
            )
            row = cursor.fetchone()
        finally:
            cursor.close()
    finally:
        connection.close()
    if row is None:
        flash("Fatura bulunamadı.", "error")
        return redirect(url_for("payments.list_payments"))
    return render_template("invoice.html", inv=row)
