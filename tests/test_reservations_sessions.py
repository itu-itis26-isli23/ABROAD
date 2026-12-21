"""Unit, lifecycle, and multi-threaded concurrency tests for reservations & sessions (FR-05, FR-06, NFR-03)."""

from __future__ import annotations

import sys
import threading
import unittest
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import mysql.connector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.charging_sessions import read_energy  # noqa: E402
from app.reservations import read_int, read_page, read_slot  # noqa: E402


class ReservationValidationTests(unittest.TestCase):
    """Offline parsing checks for reservation and charging session forms."""

    def test_read_slot_int_page_and_energy(self) -> None:
        start, end = read_slot("2027-01-15", "10:00", "11:30")
        self.assertEqual(start, datetime(2027, 1, 15, 10, 0))
        self.assertEqual(end, datetime(2027, 1, 15, 11, 30))
        with self.assertRaises(ValueError):
            read_slot("2027-01-15", "12:00", "12:00")
        with self.assertRaises(ValueError):
            read_slot("bad-date", "10:00", "11:00")

        self.assertEqual(read_int("42"), 42)
        self.assertIsNone(read_int("0"))
        self.assertIsNone(read_int("-5"))
        self.assertIsNone(read_int("abc"))
        self.assertEqual(read_page("3"), 3)
        self.assertEqual(read_page("0"), 1)
        self.assertEqual(read_page(None), 1)

        self.assertEqual(read_energy("25,5"), Decimal("25.500"))
        self.assertEqual(read_energy("12.345"), Decimal("12.345"))
        self.assertIsNone(read_energy("0"))
        self.assertIsNone(read_energy("-3"))
        self.assertIsNone(read_energy("abc"))
        self.assertIsNone(read_energy("NaN"))


class ReservationSessionWorkflowTests(unittest.TestCase):
    """Live Flask reservation/session lifecycle and multi-threaded FOR UPDATE race tests."""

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

    def _login(self, email: str, password: str = "Test1234!"):
        return self.client.post("/login", data={"email": email, "password": password})

    def test_create_reservation_valid_and_rejections(self) -> None:
        """Create valid booking; reject past, inverted, incompatible, same-point, and same-vehicle overlaps."""
        self._login("egenur.bilgin@abroad.test")
        cars = self._query(
            "SELECT vehicle_id, connector_type FROM Vehicle WHERE user_id = 38 ORDER BY vehicle_id"
        )
        self.assertGreaterEqual(len(cars), 2)
        car1, conn1 = cars[0]
        car2, _ = cars[1]

        free_points = self._query(
            "SELECT p.point_id, s.city FROM ChargingPoint p "
            "JOIN ChargingStation s ON s.station_id = p.station_id "
            "WHERE s.status = 'active' AND p.status = 'operational' "
            "  AND p.connector_type = %s "
            "  AND s.open_time <= '10:00:00' AND s.close_time >= '14:00:00' "
            "ORDER BY p.point_id LIMIT 2",
            (conn1,),
        )
        pt1, city1 = free_points[0]
        pt2 = free_points[1][0]
        future_day = (date.today() + timedelta(days=40)).isoformat()

        # 1. Valid future booking
        ok = self.client.post(
            "/reservations",
            data={"city": city1, "point_id": str(pt1), "vehicle_id": str(car1),
                  "day": future_day, "start": "11:00", "end": "12:00"},
            follow_redirects=True,
        )
        self.assertIn("açıldı", ok.get_data(as_text=True))

        # 2. Past slot rejected
        past_day = (date.today() - timedelta(days=5)).isoformat()
        past = self.client.post(
            "/reservations",
            data={"city": city1, "point_id": str(pt1), "vehicle_id": str(car1),
                  "day": past_day, "start": "11:00", "end": "12:00"},
            follow_redirects=True,
        )
        self.assertIn("Geçmiş", past.get_data(as_text=True))

        # 3. Same point overlap (different vehicle) rejected
        pt_overlap = self.client.post(
            "/reservations",
            data={"city": city1, "point_id": str(pt1), "vehicle_id": str(car2),
                  "day": future_day, "start": "11:30", "end": "12:30"},
            follow_redirects=True,
        )
        self.assertIn("dolu", pt_overlap.get_data(as_text=True))

        # 4. Same vehicle overlap (different point) rejected
        vh_overlap = self.client.post(
            "/reservations",
            data={"city": city1, "point_id": str(pt2), "vehicle_id": str(car1),
                  "day": future_day, "start": "11:30", "end": "12:30"},
            follow_redirects=True,
        )
        self.assertIn("başka bir rezervasyonu var", vh_overlap.get_data(as_text=True))

        # 5. Incompatible connector rejected
        bad_pt = self._query(
            "SELECT p.point_id, s.city FROM ChargingPoint p "
            "JOIN ChargingStation s ON s.station_id = p.station_id "
            "WHERE s.status = 'active' AND p.status = 'operational' "
            "  AND p.connector_type = 'CHAdeMO' AND s.open_time <= '10:00:00' AND s.close_time >= '14:00:00' "
            "LIMIT 1"
        )
        if bad_pt and conn1 != "CHAdeMO":
            incompat = self.client.post(
                "/reservations",
                data={"city": bad_pt[0][1], "point_id": str(bad_pt[0][0]), "vehicle_id": str(car1),
                      "day": future_day, "start": "12:30", "end": "13:30"},
                follow_redirects=True,
            )
            self.assertIn("soketi bu noktaya uymuyor", incompat.get_data(as_text=True))

    def test_cancel_start_window_and_finish_cost_calculation(self) -> None:
        """Cancel own upcoming booking; block early start; start in 15m window; validate energy & cost."""
        from app.db import get_connection

        # Create a confirmed booking 35 days ahead for cancel test, and one starting in 5 min for session test.
        self._login("egenur.bilgin@abroad.test")
        car_id, conn_type, battery_kwh = self._query(
            "SELECT vehicle_id, connector_type, battery_kwh FROM Vehicle WHERE user_id = 38 ORDER BY vehicle_id LIMIT 1"
        )[0]
        pt_id, price_per_kwh = self._query(
            "SELECT p.point_id, p.price_per_kwh FROM ChargingPoint p "
            "JOIN ChargingStation s ON s.station_id = p.station_id "
            "WHERE s.status = 'active' AND p.status = 'operational' AND p.connector_type = %s "
            "  AND s.open_time = '00:00:00' AND s.close_time = '23:59:59' LIMIT 1",
            (conn_type,),
        )[0]

        conn = get_connection()
        try:
            cur = conn.cursor()
            try:
                far_day = date.today() + timedelta(days=35)
                cur.execute(
                    "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
                    "VALUES (38, %s, %s, %s, %s, 'confirmed')",
                    (car_id, pt_id, datetime.combine(far_day, time(10, 0)), datetime.combine(far_day, time(11, 0))),
                )
                far_res_id = cur.lastrowid

                # Window booking starting ~5 minutes from now (or safely inside current hour on 24h station).
                cur.execute(
                    "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
                    "VALUES (38, %s, %s, DATE_ADD(NOW(), INTERVAL 2 MINUTE), DATE_ADD(NOW(), INTERVAL 50 MINUTE), 'confirmed')",
                    (car_id, pt_id),
                )
                now_res_id = cur.lastrowid
                conn.commit()
            finally:
                cur.close()
        finally:
            conn.close()

        # Starting far booking (>15m early) must fail
        early = self.client.post(f"/reservations/{far_res_id}/start", follow_redirects=True)
        self.assertIn("15 dakika", early.get_data(as_text=True))

        # Another driver cannot cancel Egenur's booking
        self.client.post("/logout")
        self._login("nili.durmus@abroad.test")
        other_cancel = self.client.post(f"/reservations/{far_res_id}/cancel", follow_redirects=True)
        self.assertIn("Yalnızca henüz başlamamış", other_cancel.get_data(as_text=True))
        self.assertEqual(self._query("SELECT status FROM Reservation WHERE reservation_id = %s", (far_res_id,))[0][0], "confirmed")
        self.client.post("/logout")

        # Egenur cancels own far booking
        self._login("egenur.bilgin@abroad.test")
        self.client.post(f"/reservations/{far_res_id}/cancel")
        self.assertEqual(self._query("SELECT status FROM Reservation WHERE reservation_id = %s", (far_res_id,))[0][0], "cancelled")

        # Start window booking -> creates active session & marks reservation in_progress
        started = self.client.post(f"/reservations/{now_res_id}/start", follow_redirects=True)
        self.assertIn("başladı", started.get_data(as_text=True))
        sess_id, sess_status = self._query(
            "SELECT session_id, status FROM ChargingSession WHERE reservation_id = %s", (now_res_id,)
        )[0]
        self.assertEqual(sess_status, "active")
        self.assertEqual(self._query("SELECT status FROM Reservation WHERE reservation_id = %s", (now_res_id,))[0][0], "in_progress")

        # Backdate session start by 5 minutes so chk_session_time (end_time > start_time) always passes instantaneously.
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE ChargingSession SET start_time = DATE_SUB(NOW(), INTERVAL 5 MINUTE) WHERE session_id = %s", (sess_id,))
            conn.commit()
            cur.close()
        finally:
            conn.close()

        # Invalid kWh rejected (0, >battery)
        bad_zero = self.client.post(f"/sessions/{sess_id}/finish", data={"energy_kwh": "0"}, follow_redirects=True)
        self.assertIn("kWh", bad_zero.get_data(as_text=True))
        over = battery_kwh + Decimal("10.00")
        bad_over = self.client.post(f"/sessions/{sess_id}/finish", data={"energy_kwh": str(over)}, follow_redirects=True)
        self.assertIn("batarya kapasitesini", bad_over.get_data(as_text=True))

        # Valid finish computes exact cost = ROUND(energy * price_per_kwh, 2) (MySQL ROUND_HALF_UP)
        energy = Decimal("15.500")
        expected_cost = (energy * price_per_kwh).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        ok_fin = self.client.post(f"/sessions/{sess_id}/finish", data={"energy_kwh": "15,5"}, follow_redirects=True)
        self.assertIn("bitti", ok_fin.get_data(as_text=True))
        st_final, cost_final, en_final = self._query(
            "SELECT status, cost, energy_kwh FROM ChargingSession WHERE session_id = %s", (sess_id,)
        )[0]
        self.assertEqual((st_final, en_final, cost_final), ("completed", energy, expected_cost))
        self.assertEqual(self._query("SELECT status FROM Reservation WHERE reservation_id = %s", (now_res_id,))[0][0], "completed")

    def test_concurrent_sp_create_reservation_prevents_double_booking(self) -> None:
        """Multi-threaded FOR UPDATE race: exactly 1 succeeds, 0 deadlocks, 1 row committed (NFR-03)."""
        from app.db import get_connection

        race_day = date.today() + timedelta(days=50)
        start_pt = datetime.combine(race_day, time(10, 0))
        end_pt = datetime.combine(race_day, time(11, 0))

        # Race 1: 8 distinct CCS2 vehicles racing for the exact SAME charging point & slot.
        target_point = self._query(
            "SELECT p.point_id FROM ChargingPoint p JOIN ChargingStation s ON s.station_id = p.station_id "
            "WHERE s.status = 'active' AND p.status = 'operational' AND p.connector_type = 'CCS2' "
            "  AND s.open_time <= '10:00:00' AND s.close_time >= '12:00:00' LIMIT 1"
        )[0][0]
        eight_vehicles = self._query(
            "SELECT v.user_id, v.vehicle_id FROM Vehicle v "
            "JOIN `User` u ON u.user_id = v.user_id "
            "WHERE u.role = 'user' AND v.connector_type = 'CCS2' "
            "ORDER BY v.vehicle_id LIMIT 8"
        )
        self.assertEqual(len(eight_vehicles), 8)

        barrier1 = threading.Barrier(8)
        results1: list[tuple[str, int | None]] = []
        lock1 = threading.Lock()

        def worker_same_point(uid: int, vid: int) -> None:
            conn = get_connection()
            try:
                conn.start_transaction()
                cur = conn.cursor()
                barrier1.wait()
                try:
                    cur.execute("CALL sp_create_reservation(%s, %s, %s, %s, %s)", (uid, vid, target_point, start_pt, end_pt))
                    conn.commit()
                    with lock1:
                        results1.append(("ok", None))
                except mysql.connector.Error as exc:
                    conn.rollback()
                    with lock1:
                        results1.append(("err", exc.errno))
                finally:
                    cur.close()
            finally:
                conn.close()

        threads1 = [threading.Thread(target=worker_same_point, args=(u, v)) for u, v in eight_vehicles]
        for t in threads1:
            t.start()
        for t in threads1:
            t.join()

        oks1 = [r for r in results1 if r[0] == "ok"]
        errs1 = [r[1] for r in results1 if r[0] == "err"]
        self.assertEqual(len(oks1), 1, results1)
        self.assertEqual(errs1, [1644] * 7, results1)
        self.assertEqual(
            self._query(
                "SELECT COUNT(*) FROM Reservation WHERE point_id = %s AND start_time = %s AND status = 'confirmed'",
                (target_point, start_pt),
            )[0][0],
            1,
        )

        # Race 2: 6 distinct free CCS2 points raced simultaneously by the exact SAME vehicle & slot.
        start_vh = datetime.combine(race_day + timedelta(days=1), time(10, 0))
        end_vh = datetime.combine(race_day + timedelta(days=1), time(11, 0))
        uid2, vid2 = eight_vehicles[0]
        six_points = [
            r[0]
            for r in self._query(
                "SELECT p.point_id FROM ChargingPoint p JOIN ChargingStation s ON s.station_id = p.station_id "
                "WHERE s.status = 'active' AND p.status = 'operational' AND p.connector_type = 'CCS2' "
                "  AND s.open_time <= '10:00:00' AND s.close_time >= '12:00:00' "
                "ORDER BY p.point_id LIMIT 6"
            )
        ]
        self.assertEqual(len(six_points), 6)

        barrier2 = threading.Barrier(6)
        results2: list[tuple[str, int | None]] = []
        lock2 = threading.Lock()

        def worker_same_vehicle(pid: int) -> None:
            conn = get_connection()
            try:
                conn.start_transaction()
                cur = conn.cursor()
                barrier2.wait()
                try:
                    cur.execute("CALL sp_create_reservation(%s, %s, %s, %s, %s)", (uid2, vid2, pid, start_vh, end_vh))
                    conn.commit()
                    with lock2:
                        results2.append(("ok", None))
                except mysql.connector.Error as exc:
                    conn.rollback()
                    with lock2:
                        results2.append(("err", exc.errno))
                finally:
                    cur.close()
            finally:
                conn.close()

        threads2 = [threading.Thread(target=worker_same_vehicle, args=(p,)) for p in six_points]
        for t in threads2:
            t.start()
        for t in threads2:
            t.join()

        oks2 = [r for r in results2 if r[0] == "ok"]
        errs2 = [r[1] for r in results2 if r[0] == "err"]
        self.assertEqual(len(oks2), 1, results2)
        self.assertEqual(errs2, [1644] * 5, results2)
        self.assertEqual(
            self._query(
                "SELECT COUNT(*) FROM Reservation WHERE vehicle_id = %s AND start_time = %s AND status = 'confirmed'",
                (vid2, start_vh),
            )[0][0],
            1,
        )


if __name__ == "__main__":
    unittest.main()
