"""Tests for who may open and change which page (FR-01, FR-02, FR-05 to FR-10, FR-12).

The route tests run against the local MySQL server from .env on the
sql/seed_large data: the class rebuilds the abroad database before and after,
so the data is the same when the tests finish. Rows are chosen with SQL, so
the tests do not depend on ids.
Run: python -m unittest discover -s tests -t . -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.booking import book_free_hour  # noqa: E402


class PagerTests(unittest.TestCase):
    """The page links helper needs no database."""

    def test_page_window_keeps_first_last_and_neighbours(self) -> None:
        """Only a few page links are shown, with gaps marked by None.

        Input: current page and page count.
        Output: assertions on the chosen page numbers.
        """
        from app import create_app

        page_window = create_app().jinja_env.globals["page_window"]
        self.assertEqual(page_window(6, 100), [1, None, 4, 5, 6, 7, 8, None, 100])
        self.assertEqual(page_window(1, 3), [1, 2, 3])
        self.assertEqual(page_window(1, 1), [1])


class AccessRuleTests(unittest.TestCase):
    """Sign-in and role checks on the seed_large data."""

    @classmethod
    def setUpClass(cls) -> None:
        """Rebuild the database and build the app.

        Input: none.
        Output: none.
        """
        from scripts import init_db
        from app import create_app

        init_db.main()
        app = create_app()
        app.testing = True
        cls.app = app

    @classmethod
    def tearDownClass(cls) -> None:
        """Restore the data for the next run.

        Input: none.
        Output: none.
        """
        from scripts import init_db

        init_db.main()

    # ------------------------------------------------------------ helpers

    def query(self, sql: str, params: tuple = ()):
        """Read rows straight from MySQL.

        Input: SQL text and parameters.
        Output: list of tuples.
        """
        from app.db import get_connection

        connection = get_connection()
        try:
            cursor = connection.cursor()
            cursor.execute(sql, params)
            rows = cursor.fetchall()
            cursor.close()
            return rows
        finally:
            connection.close()

    def first(self, sql: str, params: tuple = ()):
        """Return the first row of a query, or skip the test when there is none.

        Input: SQL text and parameters.
        Output: one tuple.
        """
        rows = self.query(sql, params)
        if not rows:
            self.skipTest("the data has no row for this case")
        return rows[0]

    def client_for(self, role: str | None, skip_user: int | None = None):
        """Sign in an active account of a role.

        Input: 'user', 'operator', 'admin' or None for a visitor; an account to skip.
        Output: (test client, user_id or None).
        """
        client = self.app.test_client()
        if role is None:
            return client, None
        user_id, email = self.first(
            "SELECT u.user_id, u.email FROM `User` AS u WHERE u.role = %s AND u.is_active "
            "AND u.user_id <> %s AND (u.role <> 'operator' OR EXISTS "
            "(SELECT 1 FROM StationOperator AS o WHERE o.user_id = u.user_id)) ORDER BY u.user_id",
            (role, skip_user or 0),
        )
        response = client.post("/login", data={"email": email, "password": "Test1234!"})
        self.assertEqual(response.status_code, 302)
        return client, user_id

    # ------------------------------------------------------------ tests

    def test_visitor_is_sent_to_login_and_changes_nothing(self) -> None:
        """Booking, payment and invoice pages need a signed-in account.

        Input: GET and POST requests without a session.
        Output: redirects to /login and an unchanged wallet balance.
        """
        client, _ = self.client_for(None)
        payment_id = self.first("SELECT payment_id FROM Payment ORDER BY payment_id")[0]
        for path in ("/reservations", "/payments", "/payment-methods", f"/payments/{payment_id}/invoice"):
            response = client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertIn("/login", response.headers["Location"])
        user_id = self.first("SELECT user_id FROM `User` WHERE role = 'user' ORDER BY user_id")[0]
        before = self.query("SELECT balance FROM `User` WHERE user_id = %s", (user_id,))
        client.post("/wallet/top-up", data={"user_id": user_id, "amount": "100"})
        self.assertEqual(self.query("SELECT balance FROM `User` WHERE user_id = %s", (user_id,)), before)

    def test_driver_acts_only_for_the_own_account(self) -> None:
        """A user_id in the form or URL is ignored; another driver's rows do not change.

        Input: a driver who posts another driver's booking, invoice and wallet.
        Output: the other booking stays confirmed, the invoice is refused, only
        the driver's own balance grows.
        """
        client, user_id = self.client_for("user")
        booking = book_free_hour(skip_user=user_id)
        if booking is None:
            self.skipTest("the data has no free point and vehicle for a booking")
        other_booking, other_user = booking["reservation_id"], booking["user_id"]
        client.post(f"/reservations/{other_booking}/cancel", data={"user_id": other_user})
        self.assertEqual(
            self.query("SELECT status FROM Reservation WHERE reservation_id = %s", (other_booking,)),
            [("confirmed",)],
        )

        other_payment = self.first(
            "SELECT p.payment_id FROM Payment AS p JOIN ChargingSession AS s ON s.session_id = p.session_id "
            "JOIN Reservation AS r ON r.reservation_id = s.reservation_id WHERE r.user_id <> %s "
            "ORDER BY p.payment_id",
            (user_id,),
        )[0]
        response = client.get(f"/payments/{other_payment}/invoice")
        self.assertEqual(response.status_code, 302)

        balance_sql = "SELECT balance FROM `User` WHERE user_id = %s"
        own_before = self.query(balance_sql, (user_id,))[0][0]
        other_before = self.query(balance_sql, (other_user,))
        client.post("/wallet/top-up", data={"user_id": other_user, "amount": "25"})
        self.assertEqual(self.query(balance_sql, (other_user,)), other_before)
        self.assertEqual(self.query(balance_sql, (user_id,))[0][0], own_before + 25)

    def test_only_admin_refunds(self) -> None:
        """A driver gets 403 on refund; an admin refunds and the wallet amount goes back to the driver.

        Input: refund requests for a completed wallet payment.
        Output: assertions on the status code, payment status and balance.
        """
        payment_id, owner, amount = self.first(
            "SELECT p.payment_id, r.user_id, p.amount FROM Payment AS p "
            "JOIN PaymentMethod AS m ON m.method_id = p.method_id "
            "JOIN ChargingSession AS s ON s.session_id = p.session_id "
            "JOIN Reservation AS r ON r.reservation_id = s.reservation_id "
            "WHERE p.status = 'completed' AND m.type = 'wallet' ORDER BY p.payment_id"
        )
        status_sql = "SELECT status FROM Payment WHERE payment_id = %s"
        balance_sql = "SELECT balance FROM `User` WHERE user_id = %s"
        driver = self.app.test_client()
        email = self.query("SELECT email FROM `User` WHERE user_id = %s", (owner,))[0][0]
        driver.post("/login", data={"email": email, "password": "Test1234!"})
        self.assertEqual(driver.post(f"/payments/{payment_id}/refund").status_code, 403)
        self.assertEqual(self.query(status_sql, (payment_id,)), [("completed",)])

        admin, _ = self.client_for("admin")
        before = self.query(balance_sql, (owner,))[0][0]
        response = admin.post(f"/payments/{payment_id}/refund")
        self.assertEqual(response.status_code, 302)
        self.assertIn(f"user={owner}", response.headers["Location"])
        self.assertEqual(self.query(status_sql, (payment_id,)), [("refunded",)])
        self.assertEqual(self.query(balance_sql, (owner,))[0][0], before + amount)
        self.assertEqual(admin.get(f"/payments/{payment_id}/invoice").status_code, 200)

    def test_vehicles_and_reviews_are_for_drivers(self) -> None:
        """Operators and admins get 403 on the driver pages and cannot add a vehicle.

        Input: GET /vehicles, GET /reviews and POST /vehicles as operator and admin.
        Output: status codes and no new Vehicle row.
        """
        for role in ("operator", "admin"):
            client, user_id = self.client_for(role)
            self.assertEqual(client.get("/vehicles").status_code, 403, role)
            self.assertEqual(client.get("/reviews").status_code, 403, role)
            response = client.post("/vehicles", data={
                "plate": "34ZZ999", "make": "Test", "model": "Car",
                "battery_kwh": "50", "connector_type": "CCS2",
            })
            self.assertEqual(response.status_code, 403, role)
            self.assertEqual(self.query("SELECT COUNT(*) FROM Vehicle WHERE user_id = %s", (user_id,)), [(0,)])
            html = client.get("/stations").get_data(as_text=True)
            self.assertNotIn('href="/vehicles"', html)
            self.assertNotIn('href="/reviews"', html)

    def test_report_roles(self) -> None:
        """Q-07 is public, Q-04 and Q-10 are for admins, the others for operators and admins.

        Input: GET requests as visitor, driver, operator and admin.
        Output: status codes.
        """
        expected = {
            "/reports/top-stations": {None: 200, "user": 200, "operator": 200, "admin": 200},
            "/reports/utilization": {None: 302, "user": 403, "operator": 200, "admin": 200},
            "/reports/peak-hours": {None: 302, "user": 403, "operator": 200, "admin": 200},
            "/reports/monthly-revenue": {None: 302, "user": 403, "operator": 200, "admin": 200},
            "/reports/payment-share": {None: 302, "user": 403, "operator": 200, "admin": 200},
            "/reports/cancel-rate": {None: 302, "user": 403, "operator": 403, "admin": 200},
            "/reports/dormant-users": {None: 302, "user": 403, "operator": 403, "admin": 200},
        }
        clients = {role: self.client_for(role)[0] for role in (None, "user", "operator", "admin")}
        for path, codes in expected.items():
            for role, code in codes.items():
                self.assertEqual(clients[role].get(path).status_code, code, (path, role))
        html = clients["admin"].get("/reports/cancel-rate").get_data(as_text=True)
        self.assertIn('href="/reports/peak-hours"', html)
        self.assertIn("<details>", html)

    def test_operator_reports_show_only_the_own_company(self) -> None:
        """An operator cannot see another company in Q-02, Q-03 or Q-05 by changing the URL.

        Input: report requests with ?operator=<other company> as an operator.
        Output: the other company's station and company name are not listed.
        """
        client, user_id = self.client_for("operator")
        own = self.first("SELECT operator_id FROM StationOperator WHERE user_id = %s", (user_id,))[0]
        other_id, other_company, other_station = self.first(
            "SELECT o.operator_id, o.company_name, s.name FROM StationOperator AS o "
            "JOIN ChargingStation AS s ON s.operator_id = o.operator_id "
            "WHERE o.operator_id <> %s AND s.status = 'active' "
            "AND s.name NOT IN (SELECT name FROM ChargingStation WHERE operator_id = %s) "
            "AND o.company_name NOT IN (SELECT company_name FROM StationOperator WHERE operator_id = %s) "
            "ORDER BY o.operator_id",
            (own, own, own),
        )
        from markupsafe import escape

        for path in ("/reports/utilization", "/reports/peak-hours", "/reports/monthly-revenue"):
            html = client.get(f"{path}?operator={other_id}&days=365").get_data(as_text=True)
            self.assertNotIn(str(escape(other_station)), html, path)
            self.assertNotIn(f"<td>{escape(other_company)}</td>", html, path)

    def test_favicon_does_not_return_404(self) -> None:
        """The browser's icon request gets an empty answer.

        Input: GET /favicon.ico.
        Output: HTTP 204.
        """
        self.assertEqual(self.app.test_client().get("/favicon.ico").status_code, 204)


if __name__ == "__main__":
    unittest.main()
