"""Unit and live Flask+MySQL tests for payments, methods, wallet, invoices, and refunds (FR-07, FR-08)."""

from __future__ import annotations

import html
import sys
import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.payments import _amount  # noqa: E402


class PaymentValidationTests(unittest.TestCase):
    """Offline parsing checks for wallet top-up and money amounts."""

    def test_amount_parsing_valid_and_invalid(self) -> None:
        self.assertEqual(_amount("250"), Decimal("250"))
        self.assertEqual(_amount("250.50"), Decimal("250.50"))
        self.assertEqual(_amount(" 250,50 "), Decimal("250.50"))
        self.assertEqual(_amount("0.01"), Decimal("0.01"))
        self.assertEqual(_amount("5000.00"), Decimal("5000.00"))
        self.assertIsNone(_amount("-10"))
        self.assertIsNone(_amount("12.345"))
        self.assertIsNone(_amount("abc"))
        self.assertIsNone(_amount(""))
        self.assertIsNone(_amount("12345678"))


class PaymentWorkflowTests(unittest.TestCase):
    """End-to-end payment method CRUD, wallet, retry, invoice, and refund tests."""

    @classmethod
    def setUpClass(cls) -> None:
        from app import create_app
        from scripts import init_db

        init_db.main()
        app = create_app()
        app.testing = True
        cls.app = app

    @classmethod
    def tearDownClass(cls) -> None:
        from scripts import init_db

        init_db.main()

    def setUp(self) -> None:
        self.client = self.app.test_client()

    def _query(self, sql: str, params: tuple = ()) -> list:
        from app.db import get_connection

        conn = get_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute(sql, params)
                return cur.fetchall()
            finally:
                cur.close()
        finally:
            conn.close()

    def _exec(self, sql: str, params: tuple = ()) -> int:
        from app.db import get_connection

        conn = get_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute(sql, params)
                conn.commit()
                return cur.lastrowid
            finally:
                cur.close()
        finally:
            conn.close()

    def _login(self, email: str, password: str = "Test1234!"):
        return self.client.post("/login", data={"email": email, "password": password})

    def _make_unpaid_finished_session(self, user_id: int) -> tuple[int, Decimal]:
        """Insert a valid past completed booking + unpaid finished session for user_id."""
        from app.db import get_connection

        conn = get_connection()
        try:
            cur = conn.cursor()
            try:
                cur.execute(
                    "SELECT v.vehicle_id, p.point_id, p.price_per_kwh "
                    "FROM Vehicle v JOIN ChargingPoint p ON ("
                    "  v.connector_type = p.connector_type "
                    "  OR (v.connector_type = 'CCS2' AND p.connector_type = 'Type2')"
                    ") JOIN ChargingStation s ON s.station_id = p.station_id "
                    "WHERE v.user_id = %s AND s.status = 'active' AND p.status = 'operational' "
                    "  AND s.open_time <= '10:00:00' AND s.close_time >= '12:00:00' "
                    "LIMIT 1",
                    (user_id,),
                )
                vehicle_id, point_id, price = cur.fetchone()
                # Pick a unique day far enough in the past that no seed booking overlaps.
                day = datetime(2025, 1, 10, 10, 0) + timedelta(days=user_id % 60)
                start_dt = day
                end_dt = day + timedelta(hours=1)
                cur.execute(
                    "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
                    "VALUES (%s, %s, %s, %s, %s, 'completed')",
                    (user_id, vehicle_id, point_id, start_dt, end_dt),
                )
                res_id = cur.lastrowid
                energy = Decimal("10.000")
                cost = (energy * price).quantize(Decimal("0.01"))
                cur.execute(
                    "INSERT INTO ChargingSession (reservation_id, start_time, end_time, energy_kwh, cost, status) "
                    "VALUES (%s, %s, %s, %s, %s, 'completed')",
                    (res_id, start_dt + timedelta(minutes=1), start_dt + timedelta(minutes=31), energy, cost),
                )
                session_id = cur.lastrowid
                conn.commit()
                return session_id, cost
            finally:
                cur.close()
        finally:
            conn.close()

    def test_payment_method_crud_default_promotion_restrict_and_idor(self) -> None:
        """Add card/wallet, reject bad/dup, switch default, promote on delete, block used (1451), block IDOR."""
        # Register a brand-new driver so seed payment methods never collide.
        reg = self.client.post("/register", data={
            "first_name": "Test", "last_name": "Ödeme", "email": "test.odeme@abroad.test",
            "password": "Abroad2026!", "password2": "Abroad2026!",
        })
        self.assertEqual(reg.status_code, 302)
        new_uid = self._query("SELECT user_id FROM `User` WHERE email = 'test.odeme@abroad.test'")[0][0]

        bad_last4 = self.client.post(
            "/payment-methods",
            data={"type": "credit_card", "label": "Kötü Kart", "last4": "12ab"},
            follow_redirects=True,
        )
        self.assertIn("son 4 hane", bad_last4.get_data(as_text=True))

        self.client.post(
            "/payment-methods",
            data={"type": "credit_card", "label": "Ana Kart", "last4": "4242"},
        )
        self.client.post(
            "/payment-methods",
            data={"type": "debit_card", "label": "Banka Kartım", "last4": "9999", "is_default": "on"},
        )
        self.client.post(
            "/payment-methods",
            data={"type": "wallet", "label": "Cüzdanım"},
        )
        rows = self._query(
            "SELECT method_id, type, masked_ref, is_default FROM PaymentMethod "
            "WHERE user_id = %s AND label IN ('Ana Kart', 'Banka Kartım', 'Cüzdanım') ORDER BY method_id",
            (new_uid,),
        )
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0][2], "**** **** **** 4242")
        self.assertEqual(rows[1][2], "**** **** **** 9999")
        self.assertEqual(rows[2][2], "WALLET")
        defaults = [r for r in rows if r[3] == 1]
        self.assertEqual(len(defaults), 1)
        self.assertEqual(defaults[0][1], "debit_card")

        # Duplicate method rejected (uq_method_user_ref)
        dup = self.client.post(
            "/payment-methods",
            data={"type": "wallet", "label": "İkinci Cüzdan"},
            follow_redirects=True,
        )
        self.assertIn("zaten kayıtlı", dup.get_data(as_text=True))

        # Delete current default -> oldest remaining method promoted to default
        debit_id = rows[1][0]
        self.client.post(f"/payment-methods/{debit_id}/delete")
        remaining_defaults = self._query(
            "SELECT COUNT(*) FROM PaymentMethod WHERE user_id = %s AND is_default = TRUE",
            (new_uid,),
        )[0][0]
        self.assertEqual(remaining_defaults, 1)

        # Cross-user IDOR: new driver cannot touch Egenur's (user 38) method
        egenur_used_method = self._query(
            "SELECT p.method_id FROM Payment p JOIN PaymentMethod m ON m.method_id = p.method_id "
            "WHERE m.user_id = 38 LIMIT 1"
        )[0][0]
        idor_def = self.client.post(f"/payment-methods/{egenur_used_method}/default", follow_redirects=True)
        self.assertIn("Yöntem bulunamadı.", idor_def.get_data(as_text=True))
        idor_del = self.client.post(f"/payment-methods/{egenur_used_method}/delete", follow_redirects=True)
        self.assertIn("Yöntem bulunamadı.", idor_del.get_data(as_text=True))
        self.client.post("/logout")

        # Used method cannot be deleted by its own owner (fk_payment_method 1451)
        self._login("egenur.bilgin@abroad.test")
        blocked = self.client.post(f"/payment-methods/{egenur_used_method}/delete", follow_redirects=True)
        self.assertIn("silinemez", blocked.get_data(as_text=True))
        self.assertEqual(
            self._query("SELECT COUNT(*) FROM PaymentMethod WHERE method_id = %s", (egenur_used_method,))[0][0],
            1,
        )

    def test_wallet_top_up_boundaries(self) -> None:
        """Top-up rejects 0, negative, >5000, garbage; accepts Turkish comma and 5000.00."""
        self._login("egenur.bilgin@abroad.test")
        start_bal = self._query("SELECT balance FROM `User` WHERE user_id = 38")[0][0]

        for bad in ("0", "-10", "5000.01", "abc", ""):
            resp = self.client.post("/wallet/top-up", data={"amount": bad}, follow_redirects=True)
            self.assertIn("0'dan büyük ve en fazla 5.000,00 TL", html.unescape(resp.get_data(as_text=True)), bad)
        self.assertEqual(self._query("SELECT balance FROM `User` WHERE user_id = 38")[0][0], start_bal)

        self.client.post("/wallet/top-up", data={"amount": "250,50"})
        self.client.post("/wallet/top-up", data={"amount": "5000.00"})
        end_bal = self._query("SELECT balance FROM `User` WHERE user_id = 38")[0][0]
        self.assertEqual(end_bal, start_bal + Decimal("5250.50"))

    def test_wallet_pay_fail_retry_invoice_and_admin_refund(self) -> None:
        """Insufficient wallet fails in-place; top-up + retry completes; invoice RBAC; admin refund."""
        # Set Egenur (user 38) balance to 1.00 TRY and ensure she has a WALLET method.
        self._exec("UPDATE `User` SET balance = 1.00 WHERE user_id = 38")
        wallet_rows = self._query(
            "SELECT method_id FROM PaymentMethod WHERE user_id = 38 AND type = 'wallet'"
        )
        if wallet_rows:
            wallet_id = wallet_rows[0][0]
        else:
            wallet_id = self._exec(
                "INSERT INTO PaymentMethod (user_id, type, label, masked_ref, is_default) "
                "VALUES (38, 'wallet', 'Test Cüzdan', 'WALLET', FALSE)"
            )

        session_id, cost = self._make_unpaid_finished_session(38)
        self._login("egenur.bilgin@abroad.test")

        # 1. Pay with insufficient balance -> failed row with paid_at IS NULL
        resp = self.client.post(
            "/payments",
            data={"session_id": str(session_id), "method_id": str(wallet_id)},
            follow_redirects=True,
        )
        self.assertIn("başarısız", resp.get_data(as_text=True))
        pay_id, status, paid_at, inv_no = self._query(
            "SELECT payment_id, status, paid_at, invoice_no FROM Payment WHERE session_id = %s",
            (session_id,),
        )[0]
        self.assertEqual(status, "failed")
        self.assertIsNone(paid_at)
        self.assertTrue(inv_no.startswith("INV-"))
        self.assertEqual(self._query("SELECT balance FROM `User` WHERE user_id = 38")[0][0], Decimal("1.00"))

        # 2. Top-up wallet & retry in place on same payment_id
        self.client.post("/wallet/top-up", data={"amount": str(cost)})
        retry = self.client.post(
            f"/payments/{pay_id}/retry",
            data={"method_id": str(wallet_id)},
            follow_redirects=True,
        )
        self.assertIn("yeniden denendi ve ödendi", retry.get_data(as_text=True))
        pay_id2, status2, paid_at2 = self._query(
            "SELECT payment_id, status, paid_at FROM Payment WHERE session_id = %s",
            (session_id,),
        )[0]
        self.assertEqual(pay_id2, pay_id)
        self.assertEqual(status2, "completed")
        self.assertIsNotNone(paid_at2)
        self.assertEqual(self._query("SELECT balance FROM `User` WHERE user_id = 38")[0][0], Decimal("1.00"))

        # 3. Owner sees invoice HTTP 200; driver refund is HTTP 403
        inv = self.client.get(f"/payments/{pay_id}/invoice")
        self.assertEqual(inv.status_code, 200)
        self.assertIn(inv_no, inv.get_data(as_text=True))
        denied_refund = self.client.post(f"/payments/{pay_id}/refund")
        self.assertEqual(denied_refund.status_code, 403)
        self.client.post("/logout")

        # 4. Another driver cannot view Egenur's invoice
        self._login("nihan.yilmaz@abroad.test") if self._query(
            "SELECT 1 FROM `User` WHERE email = 'nihan.yilmaz@abroad.test'"
        ) else self._login("nili.durmus@abroad.test")
        other_inv = self.client.get(f"/payments/{pay_id}/invoice", follow_redirects=True)
        self.assertIn("Fatura bulunamadı.", other_inv.get_data(as_text=True))
        self.client.post("/logout")

        # 5. Admin views invoice and refunds -> credits wallet back exact cost; double refund rejected
        self._login("isin.duran@abroad.test")
        self.assertEqual(self.client.get(f"/payments/{pay_id}/invoice").status_code, 200)
        ref = self.client.post(f"/payments/{pay_id}/refund", follow_redirects=True)
        self.assertIn("iade edildi", ref.get_data(as_text=True))
        self.assertEqual(self._query("SELECT status FROM Payment WHERE payment_id = %s", (pay_id,))[0][0], "refunded")
        self.assertEqual(
            self._query("SELECT balance FROM `User` WHERE user_id = 38")[0][0],
            Decimal("1.00") + cost,
        )
        ref2 = self.client.post(f"/payments/{pay_id}/refund", follow_redirects=True)
        self.assertIn("bulunamadı", ref2.get_data(as_text=True))

    def test_card_payment_double_pay_and_card_refund_keeps_wallet(self) -> None:
        """Card payment succeeds without altering wallet; double-pay blocked; card refund keeps wallet."""
        self._exec("UPDATE `User` SET balance = 50.00 WHERE user_id = 38")
        card_rows = self._query(
            "SELECT method_id FROM PaymentMethod WHERE user_id = 38 AND type IN ('credit_card', 'debit_card') LIMIT 1"
        )
        if card_rows:
            card_id = card_rows[0][0]
        else:
            card_id = self._exec(
                "INSERT INTO PaymentMethod (user_id, type, label, masked_ref, is_default) "
                "VALUES (38, 'credit_card', 'Test Kart', '**** **** **** 1234', FALSE)"
            )

        session_id, _ = self._make_unpaid_finished_session(38)
        self._login("egenur.bilgin@abroad.test")
        self.client.post("/payments", data={"session_id": str(session_id), "method_id": str(card_id)})
        pay_id, status = self._query(
            "SELECT payment_id, status FROM Payment WHERE session_id = %s", (session_id,)
        )[0]
        self.assertEqual(status, "completed")
        self.assertEqual(self._query("SELECT balance FROM `User` WHERE user_id = 38")[0][0], Decimal("50.00"))

        # Double-pay rejected
        dup = self.client.post(
            "/payments",
            data={"session_id": str(session_id), "method_id": str(card_id)},
            follow_redirects=True,
        )
        self.assertIn("zaten ödenmiş", dup.get_data(as_text=True))
        self.client.post("/logout")

        # Admin refunds card payment -> status='refunded', wallet stays 50.00
        self._login("isin.duran@abroad.test")
        self.client.post(f"/payments/{pay_id}/refund")
        self.assertEqual(self._query("SELECT status FROM Payment WHERE payment_id = %s", (pay_id,))[0][0], "refunded")
        self.assertEqual(self._query("SELECT balance FROM `User` WHERE user_id = 38")[0][0], Decimal("50.00"))


if __name__ == "__main__":
    unittest.main()
