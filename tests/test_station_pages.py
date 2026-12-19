"""Tests for the station search, available points, utilization and operator pages
(FR-03, FR-04, FR-10, FR-11).

The validation tests need no database. The route tests run against the local
MySQL server from .env on the sql/seed_large data: the class rebuilds the abroad
database before and after, so the data is the same when the tests finish. The
rows each test needs are chosen with SQL, so the tests do not depend on ids.
Run: python -m unittest discover -s tests -t . -v
"""

from __future__ import annotations

import re
import sys
import unittest
from datetime import date, time, timedelta
from html import unescape
from decimal import Decimal
from pathlib import Path

from markupsafe import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.available_points import _read_slot  # noqa: E402
from app.operator_stations import read_decimal, read_station_form  # noqa: E402
from app.station_search import _boolean_terms  # noqa: E402
from tests.booking import book_free_hour  # noqa: E402

STATION_FORM = {
    "name": "Maslak Şarj Üssü",
    "address": "Büyükdere Cad. No:255",
    "city": "İstanbul",
    "district": "Sarıyer",
    "latitude": "41,109513",
    "longitude": "29.021047",
    "open_time": "00:00",
    "close_time": "23:59",
    "point_no_1": "M1",
    "connector_type_1": "CCS2",
    "power_kw_1": "180",
    "price_per_kwh_1": "11.90",
    "point_no_2": "M2",
    "connector_type_2": "Type2",
    "power_kw_2": "22",
    "price_per_kwh_2": "6.40",
}


class ValidationTests(unittest.TestCase):
    """Form parsing that runs before any SQL is sent."""

    def test_keyword_becomes_required_prefix_terms(self) -> None:
        """Every word is required and also matches longer words.

        Input: typed keywords.
        Output: assertions on the BOOLEAN MODE string.
        """
        self.assertEqual(_boolean_terms("kadı rıhtım"), "+kadı* +rıhtım*")
        self.assertEqual(_boolean_terms("'; DROP TABLE x"), "+DROP* +TABLE* +x*")
        self.assertIsNone(_boolean_terms('"+-*'))

    def test_slot_must_end_after_it_starts(self) -> None:
        """A slot is one day with end after start.

        Input: date and time strings.
        Output: assertions on the parsed slot or the error.
        """
        start, end = _read_slot("2026-12-28", "10:00", "11:00")
        self.assertEqual((start.hour, end.hour), (10, 11))
        with self.assertRaises(ValueError):
            _read_slot("2026-12-28", "13:00", "12:00")
        with self.assertRaises(ValueError):
            _read_slot("abc", "10:00", "11:00")

    def test_decimal_accepts_comma_and_checks_range(self) -> None:
        """Comma is read as a decimal point; NaN and out-of-range values are refused.

        Input: number strings.
        Output: assertions on the Decimal or None.
        """
        self.assertEqual(read_decimal("41,5", Decimal("-90"), Decimal("90")), Decimal("41.5"))
        self.assertIsNone(read_decimal("95", Decimal("-90"), Decimal("90")))
        self.assertIsNone(read_decimal("NaN", Decimal("0"), Decimal("400")))

    def test_station_form_is_checked_before_insert(self) -> None:
        """A valid form gives two points; empty and repeated points are refused.

        Input: station forms.
        Output: assertions on the parsed values and the error texts.
        """
        station, points, errors = read_station_form(STATION_FORM)
        self.assertEqual(errors, [])
        self.assertEqual(len(points), 2)
        self.assertEqual(station["latitude"], Decimal("41.109513"))
        self.assertEqual(station["close_time"], time(23, 59, 59))

        empty = {k: v for k, v in STATION_FORM.items() if not k[-2:] in ("_1", "_2")}
        self.assertTrue(any("En az bir" in text for text in read_station_form(empty)[2]))

        repeated = dict(STATION_FORM, point_no_2="m1")
        self.assertTrue(any("iki kez" in text for text in read_station_form(repeated)[2]))


class StationPageTests(unittest.TestCase):
    """Search, availability, utilization and operator pages on the seed_large data."""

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

    def setUp(self) -> None:
        """Start every test with a fresh, signed-out client.

        Input: none.
        Output: none.
        """
        self.client = self.app.test_client()

    # ------------------------------------------------------------ helpers

    def query(self, sql: str, params: tuple = ()):
        """Read rows straight from MySQL to choose test rows and confirm what the routes wrote.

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

    def operator_email(self, operator_id: int) -> str:
        """Find the account of an operator.

        Input: operator_id.
        Output: e-mail of the operator account.
        """
        return self.first(
            "SELECT u.email FROM StationOperator AS o JOIN `User` AS u ON u.user_id = o.user_id "
            "WHERE o.operator_id = %s",
            (operator_id,),
        )[0]

    def login(self, email: str, client=None) -> None:
        """Sign in with the shared sample password.

        Input: e-mail and an optional test client.
        Output: none. Fails the test when the login is refused.
        """
        response = (client or self.client).post("/login", data={"email": email, "password": "Test1234!"})
        self.assertEqual(response.status_code, 302)

    def page(self, path: str) -> str:
        """GET a page, follow redirects and return its HTML.

        Input: path.
        Output: decoded response body.
        """
        return self.client.get(path, follow_redirects=True).get_data(as_text=True)

    def post(self, path: str, data: dict | None = None, client=None) -> str:
        """POST a form, follow redirects and return the HTML.

        Input: path, form data and an optional test client.
        Output: decoded response body.
        """
        response = (client or self.client).post(path, data=data or {}, follow_redirects=True)
        return response.get_data(as_text=True)

    def new_station(self, name: str, latitude: str) -> int:
        """Create a two-point station as the signed-in operator through the form.

        Input: station name and a latitude that no other station uses.
        Output: the new station_id.
        """
        form = dict(STATION_FORM, name=name, latitude=latitude, longitude="29.371937")
        self.assertEqual(self.client.post("/operator/stations", data=form).status_code, 302)
        return self.first("SELECT station_id FROM ChargingStation WHERE name = %s", (name,))[0]

    # ------------------------------------------------------------ public pages

    def test_search_uses_fulltext_prefix(self) -> None:
        """'shar' finds the same active stations as MATCH ... AGAINST ('+shar*').

        Input: GET /stations/search?q=shar.
        Output: assertions on the result count.
        """
        expected = self.query(
            "SELECT COUNT(*) FROM ChargingStation WHERE status = 'active' "
            "AND MATCH (name, address) AGAINST ('+shar*' IN BOOLEAN MODE)"
        )[0][0]
        self.assertGreater(expected, 0)
        self.assertIn(f"{expected} istasyon bulundu.", self.page("/stations/search?q=shar"))

    def test_search_lists_active_stations_with_connectors(self) -> None:
        """A station under maintenance is not listed; an active one shows its socket types.

        Input: GET /stations/search?city=<city of a maintenance station>.
        Output: assertions on the listed stations and the connector column.
        """
        city, hidden = self.first(
            "SELECT m.city, m.name FROM ChargingStation AS m WHERE m.status = 'maintenance' "
            "AND NOT EXISTS (SELECT 1 FROM ChargingStation AS a WHERE a.status = 'active' "
            "AND a.city = m.city AND a.name = m.name) ORDER BY m.station_id"
        )
        shown, connectors = self.first(
            "SELECT s.name, GROUP_CONCAT(DISTINCT p.connector_type ORDER BY p.connector_type SEPARATOR ', ') "
            "FROM ChargingStation AS s JOIN ChargingPoint AS p ON p.station_id = s.station_id "
            "WHERE s.status = 'active' AND s.city = %s GROUP BY s.station_id, s.name ORDER BY s.station_id",
            (city,),
        )
        count = self.query(
            "SELECT COUNT(*) FROM ChargingStation WHERE status = 'active' AND city = %s", (city,)
        )[0][0]
        html = self.page(f"/stations/search?city={city}")
        self.assertIn(f"{count} istasyon bulundu.", html)
        self.assertIn(str(escape(shown)), html)
        self.assertNotIn(str(escape(hidden)), html)
        self.assertIn(f"<td>{escape(connectors)}</td>", html)

    def test_available_points_skip_overlapping_booking(self) -> None:
        """A point booked for a slot is hidden for that slot and shown for a free slot.

        Input: GET /points/available for the booked slot and for a free one-hour slot.
        Output: assertions on the station and point in the table.
        """
        # The point is booked 10:00-11:00 by the test itself, so the case works on any day.
        booking = book_free_hour(
            "LOCATE('&', s.name) = 0 AND (SELECT COUNT(*) FROM ChargingStation AS t "
            "WHERE t.city = s.city AND t.name = s.name) = 1"
        )
        if booking is None:
            self.skipTest("the data has no free point and vehicle for a booking")
        city, station, point_no, connector = self.first(
            "SELECT s.city, s.name, p.point_no, p.connector_type FROM ChargingPoint AS p "
            "JOIN ChargingStation AS s ON s.station_id = p.station_id WHERE p.point_id = %s",
            (booking["point_id"],),
        )
        cell = re.compile(rf"<td>{re.escape(str(escape(station)))}</td>\s*<td>{re.escape(point_no)}</td>")
        base = f"/points/available?city={city}&connector={connector}&day={booking['day']}"
        self.assertIsNone(cell.search(self.page(f"{base}&start=10:00&end=11:00")))
        self.assertIsNotNone(cell.search(self.page(f"{base}&start=11:00&end=12:00")))

    def test_available_point_opens_a_filled_booking_form(self) -> None:
        """The 'Rezerve et' link of a Q-01 row opens the booking form with that point, day and slot.

        Input: GET /points/available as a driver for a slot 30 days ahead, then the link of the first row.
        Output: assertions on the link and on the chosen city, point, day and hours of the form.
        """
        email = self.first("SELECT email FROM `User` WHERE role = 'user' AND is_active = 1 ORDER BY user_id")[0]
        self.login(email)
        day = (date.today() + timedelta(days=30)).isoformat()
        html = self.page(f"/points/available?city=İstanbul&connector=CCS2&day={day}&start=12:00&end=13:00")
        link = re.search(r'<a href="(/reservations\?point_id=(\d+)[^"]*)">Rezerve et</a>', html)
        self.assertIsNotNone(link)
        point_id = int(link.group(2))
        city = self.first(
            "SELECT s.city FROM ChargingPoint AS p JOIN ChargingStation AS s ON s.station_id = p.station_id "
            "WHERE p.point_id = %s",
            (point_id,),
        )[0]
        form = self.page(unescape(link.group(1)))
        self.assertRegex(form, rf'<option value="{point_id}"\s+selected>')
        self.assertIn(f'<option value="{escape(city)}" selected>', form)
        self.assertIn(f'name="day" type="date" value="{day}"', form)
        self.assertIn('name="start" type="time" value="12:00"', form)

    def test_utilization_filters_by_operator(self) -> None:
        """The operator filter lists the operator's active stations and skips those under maintenance.

        Input: GET /reports/utilization?operator=<id> as an admin, for an operator with both kinds of station.
        Output: assertions on the listed stations.
        """
        operator_id, hidden = self.first(
            "SELECT m.operator_id, m.name FROM ChargingStation AS m WHERE m.status = 'maintenance' "
            "AND NOT EXISTS (SELECT 1 FROM ChargingStation AS a WHERE a.status = 'active' "
            "AND a.operator_id = m.operator_id AND a.name = m.name) ORDER BY m.operator_id DESC"
        )
        shown = self.first(
            "SELECT name FROM ChargingStation WHERE status = 'active' AND operator_id = %s "
            "ORDER BY station_id",
            (operator_id,),
        )[0]
        self.login(self.first("SELECT email FROM `User` WHERE role = 'admin' AND is_active ORDER BY user_id")[0])
        html = self.page(f"/reports/utilization?operator={operator_id}&days=365")
        self.assertIn(str(escape(shown)), html)
        self.assertNotIn(str(escape(hidden)), html)

    # ------------------------------------------------------------ operator pages

    def test_operator_pages_need_operator_role(self) -> None:
        """Visitors go to login; drivers and admins get 403.

        Input: GET /operator/stations as three kinds of visitor.
        Output: assertions on the status codes.
        """
        response = self.client.get("/operator/stations")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])
        for role in ("user", "admin"):
            email = self.first(
                "SELECT email FROM `User` WHERE role = %s AND is_active ORDER BY user_id", (role,)
            )[0]
            self.client = self.app.test_client()
            self.login(email)
            self.assertEqual(self.client.get("/operator/stations").status_code, 403)

    def test_station_is_saved_with_points_for_signed_in_operator(self) -> None:
        """The station gets the operator of the account, not the operator_id typed into the form.

        Input: POST /operator/stations as operator 1 with operator_id=2 in the form.
        Output: assertions on the new rows.
        """
        self.login(self.operator_email(1))
        form = dict(STATION_FORM, name="Test Üssü", latitude="41.204511", longitude="29.204511", operator_id="2")
        self.assertEqual(self.client.post("/operator/stations", data=form).status_code, 302)
        rows = self.query(
            "SELECT s.operator_id, COUNT(p.point_id) FROM ChargingStation AS s "
            "JOIN ChargingPoint AS p ON p.station_id = s.station_id "
            "WHERE s.name = %s GROUP BY s.station_id",
            ("Test Üssü",),
        )
        self.assertEqual(rows, [(1, 2)])

    def test_rejected_point_rolls_back_the_station(self) -> None:
        """MySQL rejects the second point, so the station and the first point disappear too.

        Input: create_station inside a transaction with power_kw 500 on the second point.
        Output: assertions on the error and on the rows after ROLLBACK.
        """
        import mysql.connector

        from app.db import get_connection
        from app.operator_stations import create_station

        station = {
            "name": "Rollback Testi", "address": "Test Sok.", "city": "Ankara",
            "district": "Çankaya", "latitude": Decimal("39.901937"), "longitude": Decimal("32.851937"),
            "open_time": time(8), "close_time": time(22),
        }
        points = [
            {"point_no": "T1", "connector_type": "CCS2", "power_kw": Decimal("50"), "price_per_kwh": Decimal("8")},
            {"point_no": "T2", "connector_type": "CCS2", "power_kw": Decimal("500"), "price_per_kwh": Decimal("8")},
        ]
        connection = get_connection()
        cursor = connection.cursor()
        connection.start_transaction()
        with self.assertRaises(mysql.connector.Error) as caught:
            create_station(cursor, 1, station, points)
        connection.rollback()
        cursor.close()
        connection.close()
        self.assertEqual(caught.exception.errno, 3819)
        self.assertEqual(
            self.query("SELECT COUNT(*) FROM ChargingStation WHERE name = 'Rollback Testi'"), [(0,)]
        )

    def test_last_point_cannot_be_deleted(self) -> None:
        """A new station has M1 and M2 without bookings: M1 goes, M2 stays.

        Input: two delete requests as the station's operator.
        Output: assertions on the messages and rows.
        """
        self.login(self.operator_email(1))
        station_id = self.new_station("Son Nokta Testi", "41.301937")
        m1, m2 = (
            self.first("SELECT point_id FROM ChargingPoint WHERE station_id = %s AND point_no = %s", (station_id, no))[0]
            for no in ("M1", "M2")
        )
        self.assertIn("M1 silindi.", self.post(f"/operator/stations/{station_id}/points/{m1}/delete"))
        html = self.post(f"/operator/stations/{station_id}/points/{m2}/delete")
        self.assertIn("son noktası, silinemez", html)
        self.assertEqual(
            self.query("SELECT point_no FROM ChargingPoint WHERE station_id = %s", (station_id,)), [("M2",)]
        )

    def test_point_with_reservations_is_kept(self) -> None:
        """A point with booking history is kept by fk_res_point (1451).

        Input: delete request for such a point as its operator.
        Output: assertions on the message and the row.
        """
        station_id, point_id = self.first(
            "SELECT s.station_id, p.point_id FROM ChargingPoint AS p "
            "JOIN ChargingStation AS s ON s.station_id = p.station_id "
            "WHERE s.operator_id = 1 AND EXISTS (SELECT 1 FROM Reservation AS r WHERE r.point_id = p.point_id) "
            "AND (SELECT COUNT(*) FROM ChargingPoint AS q WHERE q.station_id = s.station_id) > 1 "
            "ORDER BY p.point_id"
        )
        self.login(self.operator_email(1))
        html = self.post(f"/operator/stations/{station_id}/points/{point_id}/delete")
        self.assertIn("rezervasyon geçmişi var", html)
        self.assertEqual(self.query("SELECT COUNT(*) FROM ChargingPoint WHERE point_id = %s", (point_id,)), [(1,)])

    def test_operator_cannot_change_another_operators_point(self) -> None:
        """Operator 1 cannot update a point of operator 2, through either station id.

        Input: update requests through the other operator's station and through an own station.
        Output: assertions on the unchanged price and status.
        """
        other_station, point_id = self.first(
            "SELECT s.station_id, p.point_id FROM ChargingPoint AS p "
            "JOIN ChargingStation AS s ON s.station_id = p.station_id WHERE s.operator_id = 2 ORDER BY p.point_id"
        )
        own_station = self.first("SELECT station_id FROM ChargingStation WHERE operator_id = 1 ORDER BY station_id")[0]
        self.login(self.operator_email(1))
        sql = "SELECT price_per_kwh, status FROM ChargingPoint WHERE point_id = %s"
        before = self.query(sql, (point_id,))
        for station_id in (other_station, own_station):
            self.client.post(
                f"/operator/stations/{station_id}/points/{point_id}",
                data={"price_per_kwh": "1", "status": "maintenance"},
            )
        self.assertEqual(before, self.query(sql, (point_id,)))

    def test_edit_keeps_upcoming_bookings_inside(self) -> None:
        """Name, address and hours are saved together; nothing changes when a booking would fall outside.

        Input: edits as operator 1 on a booked and on a free station, and one with an empty name.
        Output: assertions on the messages and the stored name, address and hours.
        """
        # A booking 10:00-11:00 made by the test; new hours from 11:00 would leave it outside.
        booking = book_free_hour("s.operator_id = 1")
        if booking is None:
            self.skipTest("operator 1 has no free point for a booking")
        booked, opens = booking["station_id"], "11:00"
        closes = self.first(
            "SELECT IF(close_time = '23:59:59', '23:59', TIME_FORMAT(close_time, '%H:%i')) "
            "FROM ChargingStation WHERE station_id = %s",
            (booked,),
        )[0]
        free = self.first(
            "SELECT s.station_id FROM ChargingStation AS s WHERE s.operator_id = 1 "
            "AND NOT EXISTS (SELECT 1 FROM Reservation AS r JOIN ChargingPoint AS p ON p.point_id = r.point_id "
            "  WHERE p.station_id = s.station_id AND r.status IN ('confirmed', 'in_progress') "
            "  AND r.end_time > NOW()) ORDER BY s.station_id"
        )[0]
        sql = (
            "SELECT name, address, CAST(open_time AS CHAR), CAST(close_time AS CHAR) "
            "FROM ChargingStation WHERE station_id = %s"
        )
        self.login(self.operator_email(1))

        before = self.query(sql, (booked,))
        name, address = before[0][:2]
        form = {"name": f"{name} Yeni", "address": address, "open_time": opens, "close_time": closes}
        html = self.post(f"/operator/stations/{booked}/edit", form)
        self.assertIn("yeni saatlerin dışında kalıyor, hiçbir bilgi değişmedi", html)
        self.assertEqual(self.query(sql, (booked,)), before)

        original = self.query(sql, (free,))[0]
        form = {"name": "", "address": original[1], "open_time": "09:00", "close_time": "21:00"}
        html = self.post(f"/operator/stations/{free}/edit", form)
        self.assertIn("İstasyon adı 1–100 karakter olmalı.", html)
        self.assertEqual(self.query(sql, (free,)), [original])

        form = {"name": "Deneme Üssü", "address": "Deneme Cad. No:1", "open_time": "09:00", "close_time": "21:00"}
        html = self.post(f"/operator/stations/{free}/edit", form)
        self.assertIn("Deneme Üssü kaydedildi. Açık: 09:00–21:00.", html)
        self.assertEqual(self.query(sql, (free,)), [("Deneme Üssü", "Deneme Cad. No:1", "09:00:00", "21:00:00")])
        form = {"name": original[0], "address": original[1], "open_time": original[2][:5], "close_time": original[3][:5]}
        self.post(f"/operator/stations/{free}/edit", form)
        self.assertEqual(self.query(sql, (free,)), [original])

    def test_station_delete_needs_no_booking_history(self) -> None:
        """A new station is deleted with its points; a station with bookings is kept (1451).

        Input: delete requests as operator 1, and as operator 2 for operator 1's station.
        Output: assertions on the messages and rows.
        """
        self.login(self.operator_email(1))
        station_id = self.new_station("Silinecek Üs", "41.401937")

        other = self.app.test_client()
        self.login(self.operator_email(2), other)
        self.post(f"/operator/stations/{station_id}/delete", client=other)
        self.assertEqual(
            self.query("SELECT COUNT(*) FROM ChargingStation WHERE station_id = %s", (station_id,)), [(1,)]
        )

        booked = self.first(
            "SELECT s.station_id FROM ChargingStation AS s WHERE s.operator_id = 1 AND EXISTS ("
            "SELECT 1 FROM Reservation AS r JOIN ChargingPoint AS p ON p.point_id = r.point_id "
            "WHERE p.station_id = s.station_id) ORDER BY s.station_id"
        )[0]
        html = self.post(f"/operator/stations/{booked}/delete")
        self.assertIn("rezervasyon geçmişi var, istasyon silinemez", html)
        self.assertEqual(self.query("SELECT COUNT(*) FROM ChargingStation WHERE station_id = %s", (booked,)), [(1,)])

        html = self.post(f"/operator/stations/{station_id}/delete")
        self.assertIn("Silinecek Üs noktalarıyla birlikte silindi.", html)
        self.assertEqual(
            self.query("SELECT COUNT(*) FROM ChargingPoint WHERE station_id = %s", (station_id,)), [(0,)]
        )


if __name__ == "__main__":
    unittest.main()
