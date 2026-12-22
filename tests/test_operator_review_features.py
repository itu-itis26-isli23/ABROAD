"""Focused tests for operator analytics and review ownership."""

import os
import re
import time
import unittest
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import mysql.connector
from flask import Flask

from app import create_app
from app.auth import auth_bp
from app.operator import operator_bp
from app.reviews import reviews_bp
from scripts.sql_exec import iter_statements, load_env

ROOT = Path(__file__).resolve().parents[1]


class FakeCursor:
    def __init__(self, *, user=None, operator=None, rows=None, owns_review=True):
        self.user = user
        self.operator = operator
        self.rows = rows or []
        self.owns_review = owns_review
        self.calls = []
        self.statement = ""
        self.rowcount = 0

    def execute(self, statement, params=None):
        self.statement = statement
        self.calls.append((statement, params))
        if statement.startswith("DELETE FROM Review"):
            self.rowcount = 1

    def fetchone(self):
        if "FROM StationOperator" in self.statement and "WHERE user_id" in self.statement:
            return self.operator
        if "SELECT review_id" in self.statement:
            return {"review_id": 88} if self.owns_review else None
        return self.user

    def fetchall(self):
        if "WHERE so.operator_id = %s" in self.statement:
            return self.rows
        return []

    def close(self):
        pass


class FakeConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor

    def cursor(self, **kwargs):
        return self.fake_cursor

    def commit(self):
        pass

    def rollback(self):
        pass

    def is_connected(self):
        return True

    def close(self):
        pass


class OperatorReviewFeatureTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(ROOT / "templates"))
        self.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.app.register_blueprint(auth_bp)
        self.app.register_blueprint(operator_bp)
        self.app.register_blueprint(reviews_bp)

    @staticmethod
    def signed_in_user_cursor():
        return FakeCursor(
            user={
                "user_id": 7,
                "first_name": "Test",
                "last_name": "Operator",
                "email": "operator@example.test",
                "role": "operator",
                "is_active": True,
            }
        )

    @staticmethod
    def signed_in_driver_cursor():
        # Reviews are written by drivers (role 'user') only.
        return FakeCursor(
            user={
                "user_id": 7,
                "first_name": "Test",
                "last_name": "Driver",
                "email": "driver@example.test",
                "role": "user",
                "is_active": True,
            }
        )

    def test_operator_dashboard_is_scoped_to_signed_in_operator(self):
        auth_cursor = self.signed_in_user_cursor()
        operator_cursor = FakeCursor(
            operator={"operator_id": 12, "company_name": "Test Enerji"}
        )
        dashboard_cursor = FakeCursor(
            rows=[{
                "station_id": 3,
                "station_name": "Test station",
                "session_count": 2,
                "total_kwh": 18,
                "avg_rating": 4.5,
            }]
        )

        with (
            patch("app.auth.get_connection", return_value=FakeConnection(auth_cursor)),
            patch(
                "app.operator_stations.get_connection",
                return_value=FakeConnection(operator_cursor),
            ),
            patch(
                "app.operator.get_connection",
                return_value=FakeConnection(dashboard_cursor),
            ),
            self.app.test_client() as client,
        ):
            with client.session_transaction() as state:
                state["auth_user_id"] = 7
            response = client.get("/operator/dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Test station", response.data)
        query, params = dashboard_cursor.calls[-1]
        self.assertIn("WHERE so.operator_id = %s", query)
        self.assertEqual(params, (12,))

    def test_user_cannot_edit_another_users_review(self):
        auth_cursor = self.signed_in_driver_cursor()
        review_cursor = FakeCursor(owns_review=False)

        with (
            patch("app.auth.get_connection", return_value=FakeConnection(auth_cursor)),
            patch(
                "app.reviews.get_connection",
                return_value=FakeConnection(review_cursor),
            ),
            self.app.test_client() as client,
        ):
            with client.session_transaction() as state:
                state["auth_user_id"] = 7
            response = client.post(
                "/reviews",
                data={"review_id": "88", "rating": "5", "comment": "forbidden"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("bu yorumu düzenleme yetkiniz yok".encode(), response.data)
        self.assertFalse(any("UPDATE Review" in sql for sql, _ in review_cursor.calls))


class RealMySQLOperatorReviewIntegrationTests(unittest.TestCase):
    """Exercise the review and operator flow against an explicitly isolated MySQL DB."""

    @classmethod
    def setUpClass(cls):
        test_database = os.environ.get("MYSQL_TEST_DATABASE", "").strip()
        if not test_database:
            raise unittest.SkipTest("Set MYSQL_TEST_DATABASE to run real-MySQL tests.")
        if not re.fullmatch(r"[A-Za-z0-9_]+", test_database):
            raise RuntimeError("MYSQL_TEST_DATABASE must contain only letters, digits, and underscores.")
        if "test" not in test_database.lower():
            raise RuntimeError("MYSQL_TEST_DATABASE must be a dedicated database with 'test' in its name.")

        cls.settings = load_env(ROOT / ".env")
        application_database = cls.settings.get("MYSQL_DATABASE", "abroad")
        if test_database.lower() == application_database.lower():
            raise RuntimeError("MYSQL_TEST_DATABASE must differ from MYSQL_DATABASE.")
        cls.test_database = test_database

        connection = cls._connect()
        try:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = %s AND table_name IN "
                "('User', 'StationOperator', 'ChargingStation', 'ChargingPoint', "
                "'Vehicle', 'PaymentMethod', 'Reservation', 'ChargingSession', "
                "'Payment', 'Review')",
                (test_database,),
            )
            table_count = cursor.fetchone()[0]
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.triggers "
                "WHERE trigger_schema = %s AND trigger_name IN "
                "('trg_operator_role', 'trg_operator_role_bu', 'trg_review_bi', 'trg_review_bu')",
                (test_database,),
            )
            trigger_count = cursor.fetchone()[0]
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.routines "
                "WHERE routine_schema = %s AND routine_name IN "
                "('sp_create_reservation', 'sp_assert_reservation_refs', "
                "'sp_assert_payment_owner')",
                (test_database,),
            )
            routine_count = cursor.fetchone()[0]
            cursor.close()
        finally:
            connection.close()

        if table_count != 10 or trigger_count != 4 or routine_count != 3:
            raise RuntimeError(
                "MYSQL_TEST_DATABASE must already contain the ABROAD schema, triggers, "
                "and procedures; the integration tests never initialize or rebuild it."
            )

    @classmethod
    def _connect(cls):
        connection = mysql.connector.connect(
            host=cls.settings.get("MYSQL_HOST", "localhost"),
            port=int(cls.settings.get("MYSQL_PORT", "3306")),
            user=cls.settings["MYSQL_USER"],
            password=cls.settings.get("MYSQL_PASSWORD", ""),
            database=cls.test_database,
            charset="utf8mb4",
        )
        cursor = connection.cursor()
        try:
            cursor.execute("SET NAMES utf8mb4 COLLATE utf8mb4_turkish_ci")
            cursor.execute("SET time_zone = '+03:00'")
        finally:
            cursor.close()
        return connection

    def setUp(self):
        self.user_ids = []
        self.operator_id = None
        self.station_ids = []
        self.point_ids = []
        self._seed_fixtures()

    def tearDown(self):
        if self.user_ids or self.operator_id is not None:
            self._cleanup_fixtures()

    def _seed_fixtures(self):
        self.nonce = uuid.uuid4().hex[:12]
        self.city = f"ITEST{self.nonce[:8]}"
        connection = self._connect()
        cursor = connection.cursor()
        try:
            cursor.execute(
                "INSERT INTO `User` (first_name, last_name, email, password_hash, role) "
                "VALUES ('Integration', 'Operator', %s, 'not-used', 'operator')",
                (f"operator-{self.nonce}@example.test",),
            )
            self.operator_user_id = cursor.lastrowid
            cursor.execute(
                "INSERT INTO StationOperator (user_id, company_name, tax_no, contact_phone) "
                "VALUES (%s, %s, %s, %s)",
                (
                    self.operator_user_id,
                    f"Test Operator {self.nonce}",
                    str(int(self.nonce, 16) % 100000000000).zfill(11),
                    "12345678901",
                ),
            )
            self.operator_id = cursor.lastrowid

            coordinate = int(self.nonce[:6], 16)
            latitude = 35 + (coordinate % 100000) / 1000000
            longitude = 30 + ((coordinate // 3) % 100000) / 1000000
            for index in range(2):
                cursor.execute(
                    "INSERT INTO ChargingStation "
                    "(operator_id, name, address, city, district, latitude, longitude, "
                    "open_time, close_time, status) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, '00:00:00', '23:59:59', 'active')",
                    (
                        self.operator_id,
                        f"Review Integration {self.nonce}-{index}",
                        "Test address",
                        self.city,
                        "Test district",
                        latitude + index * 0.001,
                        longitude + index * 0.001,
                    ),
                )
                station_id = cursor.lastrowid
                self.station_ids.append(station_id)
                cursor.execute(
                    "INSERT INTO ChargingPoint "
                    "(station_id, point_no, connector_type, power_kw, price_per_kwh, status) "
                    "VALUES (%s, 'A1', 'CCS2', 150, 2.50, 'operational')",
                    (station_id,),
                )
                self.point_ids.append(cursor.lastrowid)

            cursor.execute(
                "INSERT INTO `User` (first_name, last_name, email, password_hash, role) "
                "VALUES ('Integration', 'Driver', %s, 'not-used', 'user')",
                (f"driver-{self.nonce}@example.test",),
            )
            self.driver_id = cursor.lastrowid
            self.user_ids.append(self.driver_id)
            cursor.execute(
                "INSERT INTO Vehicle "
                "(user_id, plate, make, model, battery_kwh, connector_type) "
                "VALUES (%s, %s, 'Test', 'EV', 75, 'CCS2')",
                (self.driver_id, f"T{self.nonce[:10].upper()}"),
            )
            self.vehicle_id = cursor.lastrowid
            cursor.execute(
                "INSERT INTO PaymentMethod "
                "(user_id, type, label, masked_ref, is_default) "
                "VALUES (%s, 'credit_card', 'Test card', '**** **** **** 0042', TRUE)",
                (self.driver_id,),
            )
            self.method_id = cursor.lastrowid

            # Four eligible reviews make the fifth (route-created) review qualify for Q-07.
            for index in range(4):
                cursor.execute(
                    "INSERT INTO `User` (first_name, last_name, email, password_hash, role) "
                    "VALUES ('Integration', 'Reviewer', %s, 'not-used', 'user')",
                    (f"reviewer-{index}-{self.nonce}@example.test",),
                )
                reviewer_id = cursor.lastrowid
                self.user_ids.append(reviewer_id)
                cursor.execute(
                    "INSERT INTO Vehicle "
                    "(user_id, plate, make, model, battery_kwh, connector_type) "
                    "VALUES (%s, %s, 'Test', 'EV', 75, 'CCS2')",
                    (reviewer_id, f"R{index}{self.nonce[:9].upper()}"),
                )
                reviewer_vehicle_id = cursor.lastrowid
                cursor.execute(
                    "INSERT INTO Reservation "
                    "(user_id, vehicle_id, point_id, start_time, end_time, status) "
                    "VALUES (%s, %s, %s, TIMESTAMP(CURDATE(), '10:00:00'), "
                    "TIMESTAMP(CURDATE(), '11:00:00'), 'completed')",
                    (reviewer_id, reviewer_vehicle_id, self.point_ids[0]),
                )
                reservation_id = cursor.lastrowid
                cursor.execute(
                    "INSERT INTO ChargingSession "
                    "(reservation_id, start_time, end_time, energy_kwh, cost, status) "
                    "VALUES (%s, TIMESTAMP(CURDATE(), '10:05:00'), "
                    "TIMESTAMP(CURDATE(), '10:15:00'), 5, 12.50, 'completed')",
                    (reservation_id,),
                )
                cursor.execute(
                    "INSERT INTO Review (user_id, station_id, rating, comment) "
                    "VALUES (%s, %s, 2, 'Q-07 fixture')",
                    (reviewer_id, self.station_ids[0]),
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def _cleanup_fixtures(self):
        connection = self._connect()
        cursor = connection.cursor()
        try:
            user_ids = [*self.user_ids]
            if self.operator_user_id is not None:
                user_ids.append(self.operator_user_id)
            if not user_ids:
                return
            placeholders = ", ".join(["%s"] * len(user_ids))
            cursor.execute(
                "DELETE p FROM Payment AS p "
                "JOIN ChargingSession AS cs ON cs.session_id = p.session_id "
                "JOIN Reservation AS r ON r.reservation_id = cs.reservation_id "
                f"WHERE r.user_id IN ({placeholders})",
                tuple(user_ids),
            )
            if self.station_ids:
                station_placeholders = ", ".join(["%s"] * len(self.station_ids))
                cursor.execute(
                    f"DELETE FROM Review WHERE station_id IN ({station_placeholders})",
                    tuple(self.station_ids),
                )
            cursor.execute(
                "DELETE cs FROM ChargingSession AS cs "
                "JOIN Reservation AS r ON r.reservation_id = cs.reservation_id "
                f"WHERE r.user_id IN ({placeholders})",
                tuple(user_ids),
            )
            cursor.execute(
                f"DELETE FROM Reservation WHERE user_id IN ({placeholders})",
                tuple(user_ids),
            )
            cursor.execute(
                f"DELETE FROM Vehicle WHERE user_id IN ({placeholders})",
                tuple(user_ids),
            )
            cursor.execute(
                f"DELETE FROM PaymentMethod WHERE user_id IN ({placeholders})",
                tuple(user_ids),
            )
            if self.station_ids:
                station_placeholders = ", ".join(["%s"] * len(self.station_ids))
                cursor.execute(
                    f"DELETE FROM ChargingStation WHERE station_id IN ({station_placeholders})",
                    tuple(self.station_ids),
                )
            if self.operator_id is not None:
                cursor.execute(
                    "DELETE FROM StationOperator WHERE operator_id = %s",
                    (self.operator_id,),
                )
            cursor.execute(
                f"DELETE FROM `User` WHERE user_id IN ({placeholders})",
                tuple(user_ids),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def _expect_mysql_error(self, statement, params, errno):
        connection = self._connect()
        cursor = connection.cursor()
        try:
            with self.assertRaises(mysql.connector.Error) as raised:
                cursor.execute(statement, params)
            self.assertEqual(raised.exception.errno, errno)
            connection.rollback()
        finally:
            cursor.close()
            connection.close()

    def _dashboard(self, client, average):
        with client.session_transaction() as state:
            state["auth_user_id"] = self.operator_user_id
        response = client.get("/operator/dashboard")
        self.assertEqual(response.status_code, 200)
        self.assertRegex(response.data.decode(), rf"<td>{re.escape(average)}</td>")

    def _sign_in(self, client, user_id):
        with client.session_transaction() as state:
            state["auth_user_id"] = user_id

    def test_mysql_triggers_reports_and_complete_driver_review_flow(self):
        self._expect_mysql_error(
            "INSERT INTO StationOperator (user_id, company_name, tax_no, contact_phone) "
            "VALUES (%s, 'Invalid operator', '12345678902', '12345678901')",
            (self.driver_id,),
            1644,
        )
        self._expect_mysql_error(
            "UPDATE StationOperator SET user_id = %s WHERE operator_id = %s",
            (self.driver_id, self.operator_id),
            1644,
        )
        self._expect_mysql_error(
            "INSERT INTO Review (user_id, station_id, rating, comment) "
            "VALUES (%s, %s, 5, 'before charging')",
            (self.driver_id, self.station_ids[0]),
            1644,
        )

        app = create_app()
        app.config.update(TESTING=True)
        with (
            patch("app.auth.get_connection", side_effect=self._connect),
            patch("app.operator_stations.get_connection", side_effect=self._connect),
            patch("app.operator.get_connection", side_effect=self._connect),
            patch("app.reservations.get_connection", side_effect=self._connect),
            patch("app.charging_sessions.get_connection", side_effect=self._connect),
            patch("app.payments.get_connection", side_effect=self._connect),
            patch("app.reviews.get_connection", side_effect=self._connect),
            app.test_client() as client,
        ):
            with client.session_transaction() as state:
                state["auth_user_id"] = self.driver_id

            connection = self._connect()
            cursor = connection.cursor()
            try:
                cursor.execute("SELECT NOW()")
                now = cursor.fetchone()[0].replace(microsecond=0)
            finally:
                cursor.close()
                connection.close()
            start = now - timedelta(minutes=5)
            end = now + timedelta(minutes=30)
            response = client.post(
                "/reservations",
                data={
                    "vehicle_id": str(self.vehicle_id),
                    "point_id": str(self.point_ids[0]),
                    "day": start.date().isoformat(),
                    "start": start.strftime("%H:%M"),
                    "end": end.strftime("%H:%M"),
                },
            )
            self.assertEqual(response.status_code, 302)

            connection = self._connect()
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SELECT reservation_id, status FROM Reservation "
                    "WHERE user_id = %s AND point_id = %s",
                    (self.driver_id, self.point_ids[0]),
                )
                reservation_id, reservation_status = cursor.fetchone()
            finally:
                cursor.close()
                connection.close()
            self.assertEqual(reservation_status, "confirmed")

            response = client.post(f"/reservations/{reservation_id}/start")
            self.assertEqual(response.status_code, 302)
            connection = self._connect()
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SELECT session_id, status FROM ChargingSession WHERE reservation_id = %s",
                    (reservation_id,),
                )
                session_id, session_status = cursor.fetchone()
            finally:
                cursor.close()
                connection.close()
            self.assertEqual(session_status, "active")

            time.sleep(1.05)
            response = client.post(
                f"/sessions/{session_id}/finish",
                data={"energy_kwh": "8"},
            )
            self.assertEqual(response.status_code, 302)
            connection = self._connect()
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SELECT status, energy_kwh, cost FROM ChargingSession "
                    "WHERE session_id = %s",
                    (session_id,),
                )
                session_status, energy_kwh, cost = cursor.fetchone()
            finally:
                cursor.close()
                connection.close()
            self.assertEqual(session_status, "completed")
            self.assertEqual(float(energy_kwh), 8.0)
            self.assertEqual(float(cost), 20.0)

            response = client.post(
                "/payments",
                data={"session_id": str(session_id), "method_id": str(self.method_id)},
            )
            self.assertEqual(response.status_code, 302)
            connection = self._connect()
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SELECT status, amount FROM Payment WHERE session_id = %s",
                    (session_id,),
                )
                payment_status, payment_amount = cursor.fetchone()
            finally:
                cursor.close()
                connection.close()
            self.assertEqual(payment_status, "completed")
            self.assertEqual(float(payment_amount), 20.0)

            self._dashboard(client, "2.00")
            self._sign_in(client, self.driver_id)
            response = client.post(
                "/reviews",
                data={
                    "station_id": str(self.station_ids[0]),
                    "rating": "5",
                    "comment": "Created through the review page",
                },
            )
            self.assertEqual(response.status_code, 302)
            connection = self._connect()
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SELECT review_id, rating FROM Review "
                    "WHERE user_id = %s AND station_id = %s",
                    (self.driver_id, self.station_ids[0]),
                )
                review_id, rating = cursor.fetchone()
            finally:
                cursor.close()
                connection.close()
            self.assertEqual(rating, 5)
            self._dashboard(client, "2.60")

            self._expect_mysql_error(
                "INSERT INTO Review (user_id, station_id, rating, comment) "
                "VALUES (%s, %s, 4, 'duplicate')",
                (self.driver_id, self.station_ids[0]),
                1062,
            )
            self._expect_mysql_error(
                "UPDATE Review SET station_id = %s WHERE review_id = %s",
                (self.station_ids[1], review_id),
                1644,
            )

            self._sign_in(client, self.driver_id)
            response = client.post(
                "/reviews",
                data={
                    "review_id": str(review_id),
                    "rating": "1",
                    "comment": "Edited through the review page",
                },
            )
            self.assertEqual(response.status_code, 302)
            self._sign_in(client, self.driver_id)
            self._dashboard(client, "1.80")

            connection = self._connect()
            cursor = connection.cursor(dictionary=True)
            try:
                query = iter_statements(
                    (ROOT / "sql" / "queries" / "q07_top_stations.sql").read_text(
                        encoding="utf-8"
                    )
                )[0]
                cursor.execute(query)
                q07_rows = cursor.fetchall()
            finally:
                cursor.close()
                connection.close()
            station_rows = [
                row for row in q07_rows if row["station_id"] == self.station_ids[0]
            ]
            self.assertEqual(len(station_rows), 1)
            self.assertEqual(station_rows[0]["review_count"], 5)
            self.assertEqual(station_rows[0]["city_rank"], 1)

            self._sign_in(client, self.driver_id)
            response = client.post(
                "/reviews",
                data={"action": "delete", "review_id": str(review_id)},
            )
            self.assertEqual(response.status_code, 302)
            self._dashboard(client, "2.00")

            connection = self._connect()
            cursor = connection.cursor()
            try:
                cursor.execute(
                    "SELECT COUNT(*) FROM Review WHERE station_id = %s",
                    (self.station_ids[0],),
                )
                review_count = cursor.fetchone()[0]
                cursor.execute(
                    "SELECT COUNT(*) FROM Reservation "
                    "WHERE user_id = %s AND status = 'completed'",
                    (self.driver_id,),
                )
                completed_reservations = cursor.fetchone()[0]
            finally:
                cursor.close()
                connection.close()
            self.assertEqual(review_count, 4)
            self.assertEqual(completed_reservations, 1)

            connection = self._connect()
            cursor = connection.cursor(dictionary=True)
            try:
                cursor.execute(query)
                q07_rows_after_delete = cursor.fetchall()
            finally:
                cursor.close()
                connection.close()
            self.assertNotIn(
                self.station_ids[0],
                {row["station_id"] for row in q07_rows_after_delete},
            )


if __name__ == "__main__":
    unittest.main()
