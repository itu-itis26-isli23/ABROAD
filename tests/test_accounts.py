"""Tests for the account, vehicle and admin pages (FR-01, FR-02, FR-12).

The validation tests need no database. The route tests run against the local
MySQL server from .env: the class rebuilds the abroad database before and after,
so the seed is the same when the tests finish.
Run: python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.auth import (check_password, clean_email, clean_phone,  # noqa: E402
                      hash_password, safe_next)
from app.vehicles import clean_battery, clean_plate  # noqa: E402


class ValidationTests(unittest.TestCase):
    """Form parsing that mirrors the CHECK constraints of User and Vehicle."""

    def test_plate_is_normalized(self) -> None:
        """Spaces go, letters become uppercase, wrong formats are refused.

        Input: plate strings.
        Output: none.
        """
        self.assertEqual(clean_plate("34 abc 123"), "34ABC123")
        self.assertEqual(clean_plate("06a1234"), "06A1234")
        self.assertIsNone(clean_plate("ABC123"))
        self.assertIsNone(clean_plate("34ABCD12"))

    def test_battery_range(self) -> None:
        """Battery must be in (0, 250] with two decimals at most.

        Input: battery strings.
        Output: none.
        """
        self.assertEqual(clean_battery("77,4"), Decimal("77.4"))
        self.assertEqual(clean_battery("250"), Decimal("250"))
        self.assertIsNone(clean_battery("0"))
        self.assertIsNone(clean_battery("250.01"))
        self.assertIsNone(clean_battery("12.345"))

    def test_email_and_phone(self) -> None:
        """E-mail is lowercased; phone follows chk_user_phone; empty phone is allowed.

        Input: address and phone strings.
        Output: none.
        """
        self.assertEqual(clean_email("  Elif.Yilmaz@ABROAD.test "), "elif.yilmaz@abroad.test")
        self.assertIsNone(clean_email("no-at-sign"))
        self.assertEqual(clean_phone(""), (True, None))
        self.assertEqual(clean_phone("+90 555 100 0006"), (True, "+905551000006"))
        self.assertFalse(clean_phone("12345")[0])

    def test_password_hash_round_trip(self) -> None:
        """A bcrypt hash matches its password and nothing else.

        Input: a password.
        Output: none.
        """
        stored = hash_password("Abroad2026!")
        self.assertTrue(stored.startswith("$2b$"))
        self.assertTrue(check_password("Abroad2026!", stored))
        self.assertFalse(check_password("wrong-pass", stored))
        self.assertFalse(check_password("x", "not-a-hash"))

    def test_next_accepts_local_paths_only(self) -> None:
        """The post-login redirect cannot leave the site.

        Input: candidate next values.
        Output: none.
        """
        self.assertEqual(safe_next("/vehicles"), "/vehicles")
        self.assertIsNone(safe_next("https://evil.example/"))
        self.assertIsNone(safe_next("//evil.example/"))
        self.assertIsNone(safe_next(""))


class AccountRouteTests(unittest.TestCase):
    """Register, login, profile, vehicles and admin pages on the seed database."""

    @classmethod
    def setUpClass(cls) -> None:
        """Rebuild the database and build a test client.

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
        """Restore the seed for the next run.

        Input: none.
        Output: none.
        """
        from scripts import init_db

        init_db.main()

    def setUp(self) -> None:
        """Start every test with a fresh, signed-out client.

        Input: none.
        Output: none.
        """
        self.client = self.app.test_client()

    def login(self, email: str, password: str = "Test1234!"):
        """Post the login form.

        Input: e-mail and password.
        Output: the Flask response.
        """
        return self.client.post("/login", data={"email": email, "password": password})

    def page(self, path: str) -> str:
        """GET a page and return its HTML.

        Input: path.
        Output: decoded response body.
        """
        return self.client.get(path).get_data(as_text=True)

    def query(self, sql: str, params: tuple = ()):
        """Read rows straight from MySQL to confirm what the routes wrote.

        Input: SELECT text and parameters.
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

    # ---------------------------------------------------------- auth

    def test_register_creates_driver_and_signs_in(self) -> None:
        """A new account is stored with role user, a bcrypt hash and lowercase e-mail.

        Input: registration form.
        Output: none.
        """
        response = self.client.post("/register", data={
            "first_name": "Test", "last_name": "Sürücü", "email": "Test.Kayit@abroad.test",
            "phone": "+905550001122", "password": "Abroad2026!", "password2": "Abroad2026!",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/profile"))
        rows = self.query(
            "SELECT role, password_hash FROM `User` WHERE email = %s",
            ("test.kayit@abroad.test",),
        )
        self.assertEqual(rows[0][0], "user")
        self.assertTrue(check_password("Abroad2026!", rows[0][1]))
        self.assertIn("test.kayit@abroad.test", self.page("/profile"))

    def test_register_rejects_duplicate_email_and_bad_input(self) -> None:
        """uq_user_email and the form checks stop invalid accounts.

        Input: an existing e-mail, then a short password.
        Output: none.
        """
        duplicate = self.client.post("/register", data={
            "first_name": "A", "last_name": "B", "email": "egenur.bilgin@abroad.test",
            "password": "Abroad2026!", "password2": "Abroad2026!",
        })
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn("Bu e-posta ile kayıtlı bir hesap var.", duplicate.get_data(as_text=True))
        short = self.client.post("/register", data={
            "first_name": "A", "last_name": "B", "email": "kisa@abroad.test",
            "password": "123", "password2": "123",
        })
        self.assertEqual(short.status_code, 400)
        self.assertEqual(self.query("SELECT COUNT(*) FROM `User` WHERE email = 'kisa@abroad.test'")[0][0], 0)

    def test_login_rejects_wrong_password(self) -> None:
        """A wrong password returns 401 and keeps the visitor signed out.

        Input: seed account with a wrong password.
        Output: none.
        """
        response = self.login("egenur.bilgin@abroad.test", "wrong-pass")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/vehicles").status_code, 302)

    def test_protected_pages_redirect_and_driver_gets_403(self) -> None:
        """Anonymous visitors go to login; a driver cannot open admin pages.

        Input: none.
        Output: none.
        """
        response = self.client.get("/vehicles")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login?next=/vehicles", response.headers["Location"])
        self.login("egenur.bilgin@abroad.test")
        self.assertEqual(self.client.get("/admin/users").status_code, 403)
        self.assertEqual(self.client.get("/reports/dormant-users").status_code, 403)

    # ---------------------------------------------------------- profile

    def test_profile_update_and_password_change(self) -> None:
        """Name and phone are updated; the password changes only with the right current one.

        Input: Zelha Akçay (user 40).
        Output: none.
        """
        self.login("zelha.akcay@abroad.test")
        self.client.post("/profile", data={
            "first_name": "Zelha", "last_name": "Akçay Kaya", "phone": "+905559998877",
        })
        self.assertEqual(
            self.query("SELECT last_name, phone FROM `User` WHERE user_id = 40")[0],
            ("Akçay Kaya", "+905559998877"),
        )
        wrong = self.client.post("/profile/password", data={
            "current_password": "nope-nope", "new_password": "Yeni2026!!", "new_password2": "Yeni2026!!",
        }, follow_redirects=True)
        self.assertIn("Mevcut şifre yanlış.", wrong.get_data(as_text=True))
        self.client.post("/profile/password", data={
            "current_password": "Test1234!", "new_password": "Yeni2026!!", "new_password2": "Yeni2026!!",
        })
        self.client.post("/logout")
        self.assertEqual(self.login("zelha.akcay@abroad.test", "Test1234!").status_code, 401)
        self.assertEqual(self.login("zelha.akcay@abroad.test", "Yeni2026!!").status_code, 302)

    # ---------------------------------------------------------- vehicles

    def test_vehicle_add_duplicate_edit_delete(self) -> None:
        """Full vehicle CRUD for one driver.

        Input: Nili Durmuş (user 44), who has no bookings.
        Output: none.
        """
        self.login("nili.durmus@abroad.test")
        self.client.post("/vehicles", data={
            "plate": "34 der 777", "make": "Hyundai", "model": "Kona",
            "battery_kwh": "64,8", "connector_type": "CCS2",
        })
        rows = self.query("SELECT vehicle_id, user_id, battery_kwh FROM Vehicle WHERE plate = '34DER777'")
        self.assertEqual(len(rows), 1)
        vehicle_id, owner, battery = rows[0]
        self.assertEqual((owner, battery), (44, Decimal("64.80")))

        duplicate = self.client.post("/vehicles", data={
            "plate": "32AUJ52", "make": "X", "model": "Y", "battery_kwh": "50", "connector_type": "CCS2",
        }, follow_redirects=True)
        self.assertIn("Bu plaka ile kayıtlı bir araç var.", duplicate.get_data(as_text=True))

        self.client.post(f"/vehicles/{vehicle_id}/edit", data={
            "make": "Hyundai", "model": "Kona Electric", "battery_kwh": "65.4", "connector_type": "Type2",
        })
        self.assertEqual(
            self.query("SELECT model, connector_type FROM Vehicle WHERE vehicle_id = %s", (vehicle_id,))[0],
            ("Kona Electric", "Type2"),
        )
        self.client.post(f"/vehicles/{vehicle_id}/delete")
        self.assertEqual(self.query("SELECT COUNT(*) FROM Vehicle WHERE vehicle_id = %s", (vehicle_id,))[0][0], 0)

    def test_vehicle_rules_from_the_database(self) -> None:
        """History blocks delete; an upcoming booking blocks a connector change;
        another driver's car cannot be touched.

        Input: Egenur (user 38, car 1 has history), Nihan (user 39, car 3),
        and a fresh upcoming booking 30 days ahead from tests.booking.
        Output: none.
        """
        from tests.booking import book_free_hour

        self.login("egenur.bilgin@abroad.test")
        blocked = self.client.post("/vehicles/1/delete", follow_redirects=True)
        self.assertIn("rezervasyon geçmişi var", blocked.get_data(as_text=True))
        self.assertEqual(self.query("SELECT COUNT(*) FROM Vehicle WHERE vehicle_id = 1")[0][0], 1)
        foreign = self.client.post("/vehicles/3/delete", follow_redirects=True)
        self.assertIn("Araç bulunamadı.", foreign.get_data(as_text=True))
        self.client.post("/logout")

        booking = book_free_hour(skip_user=38)
        self.assertIsNotNone(booking)
        user_email = self.query(
            "SELECT email FROM `User` WHERE user_id = %s", (booking["user_id"],)
        )[0][0]
        vehicle_id, make, model, battery_kwh, connector_type = self.query(
            "SELECT v.vehicle_id, v.make, v.model, v.battery_kwh, v.connector_type "
            "FROM Reservation AS r JOIN Vehicle AS v ON v.vehicle_id = r.vehicle_id "
            "WHERE r.reservation_id = %s",
            (booking["reservation_id"],),
        )[0]
        other_connector = "CHAdeMO" if connector_type != "CHAdeMO" else "Type2"

        self.login(user_email)
        refused = self.client.post(f"/vehicles/{vehicle_id}/edit", data={
            "make": make, "model": model, "battery_kwh": str(battery_kwh),
            "connector_type": other_connector,
        }, follow_redirects=True)
        self.assertIn("yaklaşan rezervasyonu var", refused.get_data(as_text=True))
        self.assertEqual(
            self.query("SELECT connector_type FROM Vehicle WHERE vehicle_id = %s", (vehicle_id,))[0][0],
            connector_type,
        )

    def test_q09_on_vehicles_page(self) -> None:
        """The vehicles page shows Q-09 totals for both of Egenur's cars.

        Input: Egenur (user 38).
        Output: none.
        """
        self.login("egenur.bilgin@abroad.test")
        html = self.page("/vehicles")
        self.assertIn("Q-09", html)
        self.assertIn("32AUJ52", html)
        self.assertIn("73P3286", html)

    # ---------------------------------------------------------- admin

    def test_admin_list_filter_and_create(self) -> None:
        """Role filter narrows the list; a new operator account is created.

        Input: admin Işin Duran (user 1).
        Output: none.
        """
        self.login("isin.duran@abroad.test")
        operators = self.page("/admin/users?role=operator")
        self.assertIn("ozokcu.akar@abroad.test", operators)
        self.assertNotIn("egenur.bilgin@abroad.test", operators)
        self.client.post("/admin/users", data={
            "first_name": "Yeni", "last_name": "Operatör", "email": "yeni.op@abroad.test",
            "new_role": "operator", "password": "Gecici2026!",
        })
        self.assertEqual(
            self.query("SELECT role FROM `User` WHERE email = 'yeni.op@abroad.test'")[0][0], "operator"
        )

    def test_admin_rules(self) -> None:
        """Trigger, RESTRICT and self-protection rules hold through the admin page.

        Input: admin Işin (user 1), operator Özokçu (user 6), driver Erseç (user 41).
        Output: none.
        """
        self.login("isin.duran@abroad.test")
        role = self.client.post("/admin/users/6/role", data={"new_role": "user"}, follow_redirects=True)
        self.assertIn("operatör profili var", role.get_data(as_text=True))
        self.assertEqual(self.query("SELECT role FROM `User` WHERE user_id = 6")[0][0], "operator")

        own = self.client.post("/admin/users/1/active", data={"set_active": "0"}, follow_redirects=True)
        self.assertIn("Kendi hesabını pasifleştiremezsin.", own.get_data(as_text=True))

        history = self.client.post("/admin/users/41/delete", follow_redirects=True)
        self.assertIn("silinemez", history.get_data(as_text=True))
        self.assertEqual(self.query("SELECT COUNT(*) FROM `User` WHERE user_id = 41")[0][0], 1)

        self.client.post("/admin/users/41/active", data={"set_active": "0"})
        self.client.post("/logout")
        self.assertEqual(self.login("ersec.ocalan@abroad.test").status_code, 403)

    def test_admin_deletes_account_without_history(self) -> None:
        """An account with no reservations is deleted; its vehicle goes by CASCADE.

        Input: a driver created and given a car during the test.
        Output: none.
        """
        self.client.post("/register", data={
            "first_name": "Sil", "last_name": "Beni", "email": "sil.beni@abroad.test",
            "password": "Abroad2026!", "password2": "Abroad2026!",
        })
        self.client.post("/vehicles", data={
            "plate": "35SIL001", "make": "MG", "model": "MG4", "battery_kwh": "64", "connector_type": "CCS2",
        })
        user_id = self.query("SELECT user_id FROM `User` WHERE email = 'sil.beni@abroad.test'")[0][0]
        self.client.post("/logout")
        self.login("isin.duran@abroad.test")
        self.client.post(f"/admin/users/{user_id}/delete")
        self.assertEqual(self.query("SELECT COUNT(*) FROM `User` WHERE user_id = %s", (user_id,))[0][0], 0)
        self.assertEqual(self.query("SELECT COUNT(*) FROM Vehicle WHERE plate = '35SIL001'")[0][0], 0)

    def test_q10_report(self) -> None:
        """Q-10 lists dormant drivers for an admin.

        Input: admin Işin.
        Output: none.
        """
        self.login("isin.duran@abroad.test")
        html = self.page("/reports/dormant-users")
        self.assertIn("izel.arsoy@abroad.test", html)
        self.assertIn("cihan.safak@abroad.test", html)


if __name__ == "__main__":
    unittest.main()
