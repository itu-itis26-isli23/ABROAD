"""Tests for the no_show event (FR-05) and the admin reservation delete (FR-12).

They run against the local MySQL server from .env on the sql/seed_large data:
the class rebuilds the abroad database before and after. Rows are chosen with
SQL, so the tests do not depend on ids.
Run: python -m unittest discover -s tests -t . -v
"""

from __future__ import annotations

import re
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

EVENT = "ev_reservation_no_show"


class ReservationAdminTests(unittest.TestCase):
    """Event and admin delete on the seed_large data."""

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

    def run_sql(self, sql: str, params: tuple = ()):
        """Run one statement and commit.

        Input: SQL text and parameters.
        Output: the rows of a SELECT, otherwise the new AUTO_INCREMENT id.
        """
        from app.db import get_connection

        connection = get_connection()
        try:
            cursor = connection.cursor()
            cursor.execute(sql, params)
            result = cursor.fetchall() if cursor.with_rows else cursor.lastrowid
            connection.commit()
            cursor.close()
            return result
        finally:
            connection.close()

    def add_booking(self, start: str, end: str) -> int:
        """Copy the owner, vehicle and point of a valid booking into a new slot.

        Input: start and end as SQL expressions.
        Output: the new reservation_id.
        """
        return self.run_sql(
            "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time) "
            f"SELECT r.user_id, r.vehicle_id, r.point_id, {start}, {end} "
            "FROM Reservation AS r JOIN ChargingPoint AS p ON p.point_id = r.point_id "
            "JOIN ChargingStation AS s ON s.station_id = p.station_id "
            "WHERE p.status = 'operational' AND s.status = 'active' "
            "AND s.open_time <= '10:00' AND s.close_time >= '12:00' "
            "ORDER BY r.reservation_id LIMIT 1"
        )

    def status_of(self, reservation_id: int) -> list:
        """Read the status of one booking.

        Input: reservation_id.
        Output: list with one tuple, or an empty list when the row is gone.
        """
        return self.run_sql(
            "SELECT status FROM Reservation WHERE reservation_id = %s", (reservation_id,)
        )

    def client_for(self, role: str | None):
        """Sign in an active account of a role.

        Input: 'user', 'operator', 'admin' or None for a visitor.
        Output: a test client.
        """
        client = self.app.test_client()
        if role is not None:
            email = self.run_sql(
                "SELECT email FROM `User` WHERE role = %s AND is_active ORDER BY user_id LIMIT 1",
                (role,),
            )[0][0]
            response = client.post("/login", data={"email": email, "password": "Test1234!"})
            self.assertEqual(response.status_code, 302)
        return client

    # ------------------------------------------------------------ event

    def test_event_is_scheduled_every_15_minutes(self) -> None:
        """init_db.py leaves one enabled event on the Turkey clock.

        Input: information_schema.events.
        Output: assertions on the schedule.
        """
        rows = self.run_sql(
            "SELECT interval_value, interval_field, status, time_zone "
            "FROM information_schema.events "
            "WHERE event_schema = DATABASE() AND event_name = %s",
            (EVENT,),
        )
        self.assertEqual([tuple(str(v) for v in row) for row in rows],
                         [("15", "MINUTE", "ENABLED", "+03:00")])

    def test_event_marks_only_missed_bookings(self) -> None:
        """The scheduler changes a past confirmed booking without a session, nothing else.

        Input: a missed booking, a past one with a session and a future one. The
        event is moved to run every second, then back to its file definition.
        Output: assertions on the three statuses.
        """
        from app.db import get_connection
        from scripts.sql_exec import load_sql_file

        missed = self.add_booking("TIMESTAMP(CURDATE() - INTERVAL 2 DAY, '10:00')",
                                  "TIMESTAMP(CURDATE() - INTERVAL 2 DAY, '11:00')")
        future = self.add_booking("TIMESTAMP(CURDATE() + INTERVAL 60 DAY, '10:00')",
                                  "TIMESTAMP(CURDATE() + INTERVAL 60 DAY, '11:00')")
        charged = self.run_sql(
            "SELECT r.reservation_id FROM Reservation AS r "
            "JOIN ChargingSession AS cs ON cs.reservation_id = r.reservation_id "
            "WHERE r.end_time < NOW() ORDER BY r.reservation_id LIMIT 1"
        )[0][0]
        self.run_sql("UPDATE Reservation SET status = 'confirmed' WHERE reservation_id = %s", (charged,))
        self.assertEqual(self.status_of(missed), [("confirmed",)])
        try:
            self.run_sql(f"ALTER EVENT {EVENT} ON SCHEDULE EVERY 1 SECOND")
            deadline = time.monotonic() + 20
            while self.status_of(missed) == [("confirmed",)] and time.monotonic() < deadline:
                time.sleep(0.5)
        finally:
            connection = get_connection()
            try:
                load_sql_file(connection, ROOT / "sql" / "events" / "01_no_show_event.sql", routine=True)
            finally:
                connection.close()
        self.assertEqual(self.status_of(missed), [("no_show",)])
        self.assertEqual(self.status_of(charged), [("confirmed",)])
        self.assertEqual(self.status_of(future), [("confirmed",)])

    # ------------------------------------------------------------ admin delete

    def test_only_admin_opens_and_deletes(self) -> None:
        """Visitors go to /login, drivers and operators get 403, and no row is lost.

        Input: GET and POST requests for each role.
        Output: status codes and an unchanged booking.
        """
        booking = self.add_booking("TIMESTAMP(CURDATE() + INTERVAL 61 DAY, '10:00')",
                                   "TIMESTAMP(CURDATE() + INTERVAL 61 DAY, '11:00')")
        for role, code in ((None, 302), ("user", 403), ("operator", 403)):
            client = self.client_for(role)
            self.assertEqual(client.get("/admin/reservations").status_code, code, role)
            response = client.post(f"/admin/reservations/{booking}/delete")
            self.assertEqual(response.status_code, code, role)
        self.assertEqual(self.status_of(booking), [("confirmed",)])
        html = self.client_for("admin").get(f"/admin/reservations?id={booking}").get_data(as_text=True)
        self.assertIn(f'action="/admin/reservations/{booking}/delete"', html)

    def test_admin_deletes_a_booking_without_a_session(self) -> None:
        """The row is gone and a second delete says it was not found.

        Input: two POST requests for the same booking.
        Output: assertions on the table and the messages.
        """
        booking = self.add_booking("TIMESTAMP(CURDATE() + INTERVAL 62 DAY, '10:00')",
                                   "TIMESTAMP(CURDATE() + INTERVAL 62 DAY, '11:00')")
        client = self.client_for("admin")
        url = f"/admin/reservations/{booking}/delete"
        html = client.post(url, follow_redirects=True).get_data(as_text=True)
        self.assertIn(f"Rezervasyon #{booking} silindi.", html)
        self.assertEqual(self.status_of(booking), [])
        html = client.post(url, follow_redirects=True).get_data(as_text=True)
        self.assertIn(f"Rezervasyon #{booking} bulunamadı.", html)

    def test_booking_with_a_session_is_kept(self) -> None:
        """fk_session_reservation refuses the delete and the page explains it.

        Input: POST for a booking with a charging session.
        Output: the warning, and both rows still in place.
        """
        booking, session = self.run_sql(
            "SELECT reservation_id, session_id FROM ChargingSession ORDER BY session_id LIMIT 1"
        )[0]
        html = self.client_for("admin").post(
            f"/admin/reservations/{booking}/delete", follow_redirects=True
        ).get_data(as_text=True)
        self.assertIn("fk_session_reservation", html)
        self.assertEqual(len(self.status_of(booking)), 1)
        self.assertEqual(
            self.run_sql("SELECT reservation_id FROM ChargingSession WHERE session_id = %s", (session,)),
            [(booking,)],
        )

    def test_filters_narrow_the_list(self) -> None:
        """The status filter shows only that status; a literal % matches no e-mail.

        Input: GET requests with status, q and an unknown page text.
        Output: assertions on the page.
        """
        client = self.client_for("admin")
        html = client.get("/admin/reservations?status=no_show&page=x").get_data(as_text=True)
        body = html.split("<tbody>")[1].split("</tbody>")[0]
        self.assertEqual(set(re.findall(r"<td>(confirmed|in_progress|completed|cancelled|no_show)</td>", body)),
                         {"no_show"})
        html = client.get("/admin/reservations?q=%25").get_data(as_text=True)
        self.assertIn("Bu filtreye uyan rezervasyon yok.", html)


if __name__ == "__main__":
    unittest.main()
