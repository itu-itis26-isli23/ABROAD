"""Niche cross-actor concurrency races, boundary transitions, and security/fuzz tests.

Tests real simultaneous Flask + MySQL contention using threading.Barrier:
- Adjacent half-open slots [10:00, 11:00) & [11:00, 12:00) and cancel-vs-rebook hand-off.
- Operator shrinking opening hours vs driver booking the excluded hour simultaneously.
- Operator deleting a point/station vs driver booking it simultaneously, plus last-point double-delete.
- Driver changing vehicle connector vs simultaneous booking on that vehicle.
- Wallet double-spend, same-session double-pay, concurrent invoice numbering,
  admin double-refund, and concurrent default-method toggling.
- Session double-start and double-finish races.
- Mid-flight deactivation/role change, open redirect payloads, cookie/security headers,
  SQLi/XSS/Turkish Unicode fuzzing, and extreme query/URL parameter fuzzing.
"""

from __future__ import annotations

import html
import sys
import threading
import unittest
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.auth import safe_next  # noqa: E402


class NicheRacesAndSecurityTests(unittest.TestCase):
    """High-contention cross-actor races, boundary checks, and security hardening tests."""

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

    def _new_client(self, email: str | None = None, password: str = "Test1234!"):
        client = self.app.test_client()
        if email:
            resp = client.post("/login", data={"email": email, "password": password})
            self.assertEqual(resp.status_code, 302, f"Login failed for {email}: {resp.status_code}")
        return client

    def _new_station(self, operator_id: int, lat_offset: float, open_t: str = "06:00:00", close_t: str = "22:00:00", point_count: int = 2) -> tuple[int, list[int]]:
        sid = self._exec(
            "INSERT INTO ChargingStation (operator_id, name, address, city, district, latitude, longitude, open_time, close_time, status) "
            "VALUES (%s, %s, %s, 'İstanbul', 'Kadıköy', %s, %s, %s, %s, 'active')",
            (operator_id, f"Race Station {lat_offset:.4f}", "Moda Caddesi No 10", 40.980000 + lat_offset, 29.020000 + lat_offset, open_t, close_t),
        )
        point_ids: list[int] = []
        for idx in range(1, point_count + 1):
            pid = self._exec(
                "INSERT INTO ChargingPoint (station_id, point_no, connector_type, power_kw, price_per_kwh, status) "
                "VALUES (%s, %s, 'CCS2', 50.00, 10.00, 'operational')",
                (sid, f"R{idx}"),
            )
            point_ids.append(pid)
        return sid, point_ids

    def _drivers_with_ccs2(self, count: int) -> list[tuple[int, str, int]]:
        rows = self._query(
            "SELECT u.user_id, u.email, MIN(v.vehicle_id) "
            "FROM `User` u JOIN Vehicle v ON v.user_id = u.user_id "
            "WHERE u.role = 'user' AND u.is_active = 1 AND v.connector_type = 'CCS2' "
            "GROUP BY u.user_id, u.email "
            "ORDER BY u.user_id LIMIT %s",
            (count,),
        )
        self.assertEqual(len(rows), count)
        return rows

    def _make_unpaid_session(self, user_id: int, vehicle_id: int, point_id: int, day: date, cost: Decimal) -> int:
        start_dt = datetime.combine(day, time(10, 0))
        end_dt = datetime.combine(day, time(11, 0))
        res_id = self._exec(
            "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
            "VALUES (%s, %s, %s, %s, %s, 'completed')",
            (user_id, vehicle_id, point_id, start_dt, end_dt),
        )
        return self._exec(
            "INSERT INTO ChargingSession (reservation_id, start_time, end_time, energy_kwh, cost, status) "
            "VALUES (%s, %s, %s, 8.000, %s, 'completed')",
            (res_id, start_dt + timedelta(minutes=1), start_dt + timedelta(minutes=31), cost),
        )

    def _ensure_method(self, user_id: int, method_type: str, masked_ref: str, label: str) -> int:
        rows = self._query(
            "SELECT method_id FROM PaymentMethod WHERE user_id = %s AND type = %s AND masked_ref = %s",
            (user_id, method_type, masked_ref),
        )
        if rows:
            return rows[0][0]
        return self._exec(
            "INSERT INTO PaymentMethod (user_id, type, label, masked_ref, is_default) "
            "VALUES (%s, %s, %s, %s, FALSE)",
            (user_id, method_type, label, masked_ref),
        )

    # ---------------------------------------------------------------- 1. Adjacent slots & cancel-vs-rebook hand-off

    def test_touching_adjacent_slots_and_cancel_vs_rebook_handoff(self) -> None:
        drivers = self._drivers_with_ccs2(2)
        (u1, e1, v1), (u2, e2, v2) = drivers
        sid, [pid] = self._new_station(1, 0.0011, point_count=1)
        day_str = (date.today() + timedelta(days=60)).isoformat()

        c1 = self._new_client(e1)
        # Adjacent half-open slots [10:00, 11:00) and [11:00, 12:00) MUST both succeed
        r1 = c1.post("/reservations", data={"city": "İstanbul", "point_id": pid, "vehicle_id": v1, "day": day_str, "start": "10:00", "end": "11:00"}, follow_redirects=True)
        self.assertIn("açıldı", r1.get_data(as_text=True))
        r2 = c1.post("/reservations", data={"city": "İstanbul", "point_id": pid, "vehicle_id": v1, "day": day_str, "start": "11:00", "end": "12:00"}, follow_redirects=True)
        self.assertIn("açıldı", r2.get_data(as_text=True))
        # Overlapping by 1 minute [10:59, 12:00) MUST fail
        r3 = c1.post("/reservations", data={"city": "İstanbul", "point_id": pid, "vehicle_id": v1, "day": day_str, "start": "10:59", "end": "12:00"}, follow_redirects=True)
        self.assertNotIn("açıldı", r3.get_data(as_text=True))

        # 5 rounds of simultaneous Driver A cancel vs Driver B rebook on the exact same slot
        for rnd in range(5):
            slot_day = (date.today() + timedelta(days=61 + rnd)).isoformat()
            start_dt = datetime.combine(date.today() + timedelta(days=61 + rnd), time(10, 0))
            end_dt = datetime.combine(date.today() + timedelta(days=61 + rnd), time(11, 0))
            res_a = self._exec(
                "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
                "VALUES (%s, %s, %s, %s, %s, 'confirmed')",
                (u1, v1, pid, start_dt, end_dt),
            )
            ca = self._new_client(e1)
            cb = self._new_client(e2)
            barrier = threading.Barrier(2)
            statuses: dict[str, int] = {}

            def cancel_a():
                barrier.wait()
                statuses["cancel"] = ca.post(f"/reservations/{res_a}/cancel", follow_redirects=True).status_code

            def book_b():
                barrier.wait()
                statuses["book"] = cb.post(
                    "/reservations",
                    data={"city": "İstanbul", "point_id": pid, "vehicle_id": v2, "day": slot_day, "start": "10:00", "end": "11:00"},
                    follow_redirects=True,
                ).status_code

            t1 = threading.Thread(target=cancel_a)
            t2 = threading.Thread(target=book_b)
            t1.start(); t2.start(); t1.join(); t2.join()

            self.assertEqual(statuses["cancel"], 200)
            self.assertEqual(statuses["book"], 200)
            active_rows = self._query(
                "SELECT reservation_id, user_id FROM Reservation "
                "WHERE point_id = %s AND start_time = %s AND status IN ('confirmed', 'in_progress')",
                (pid, start_dt),
            )
            self.assertLessEqual(len(active_rows), 1, f"Double-booking in round {rnd}: {active_rows}")
            if active_rows and active_rows[0][1] == u2:
                st_a = self._query("SELECT status FROM Reservation WHERE reservation_id = %s", (res_a,))[0][0]
                self.assertEqual(st_a, "cancelled")

    # ---------------------------------------------------------------- 2. Station hours shrink vs simultaneous booking

    def test_station_hours_shrink_vs_simultaneous_booking_race(self) -> None:
        _, e1, v1 = self._drivers_with_ccs2(1)[0]
        for rnd in range(5):
            sid, [pid] = self._new_station(1, 0.0020 + rnd * 0.0002, open_t="06:00:00", close_t="22:00:00", point_count=1)
            day_str = (date.today() + timedelta(days=70 + rnd)).isoformat()
            start_dt = datetime.combine(date.today() + timedelta(days=70 + rnd), time(8, 0))
            op_client = self._new_client("ozokcu.akar@abroad.test")
            dr_client = self._new_client(e1)
            barrier = threading.Barrier(2)
            codes: dict[str, int] = {}

            def shrink_hours():
                barrier.wait()
                codes["op"] = op_client.post(
                    f"/operator/stations/{sid}/edit",
                    data={"name": f"Shrunk {rnd}", "address": "Moda Cad 10", "open_time": "10:00", "close_time": "12:00"},
                    follow_redirects=True,
                ).status_code

            def book_early():
                barrier.wait()
                codes["dr"] = dr_client.post(
                    "/reservations",
                    data={"city": "İstanbul", "point_id": pid, "vehicle_id": v1, "day": day_str, "start": "08:00", "end": "09:00"},
                    follow_redirects=True,
                ).status_code

            t1 = threading.Thread(target=shrink_hours)
            t2 = threading.Thread(target=book_early)
            t1.start(); t2.start(); t1.join(); t2.join()

            self.assertEqual(codes, {"op": 200, "dr": 200})
            open_time = self._query("SELECT open_time FROM ChargingStation WHERE station_id = %s", (sid,))[0][0]
            early_count = self._query(
                "SELECT COUNT(*) FROM Reservation WHERE point_id = %s AND start_time = %s AND status IN ('confirmed', 'in_progress')",
                (pid, start_dt),
            )[0][0]
            self.assertFalse(
                open_time == timedelta(hours=10) and early_count > 0,
                f"Race violation round {rnd}: open_time={open_time}, early_count={early_count}",
            )

    # ---------------------------------------------------------------- 3. Delete point/station vs booking & last-point double-delete

    def test_operator_delete_point_station_vs_booking_and_last_point_race(self) -> None:
        _, e1, v1 = self._drivers_with_ccs2(1)[0]

        # Race A: delete point P1 vs book P1
        sid_a, [p1, _p2] = self._new_station(1, 0.0040, point_count=2)
        day_a = (date.today() + timedelta(days=80)).isoformat()
        op_a = self._new_client("ozokcu.akar@abroad.test")
        dr_a = self._new_client(e1)
        ba = threading.Barrier(2)
        codes_a: dict[str, int] = {}

        def del_p1():
            ba.wait()
            codes_a["op"] = op_a.post(f"/operator/stations/{sid_a}/points/{p1}/delete", follow_redirects=True).status_code

        def book_p1():
            ba.wait()
            codes_a["dr"] = dr_a.post(
                "/reservations",
                data={"city": "İstanbul", "point_id": p1, "vehicle_id": v1, "day": day_a, "start": "10:00", "end": "11:00"},
                follow_redirects=True,
            ).status_code

        t1 = threading.Thread(target=del_p1)
        t2 = threading.Thread(target=book_p1)
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(codes_a, {"op": 200, "dr": 200})
        p1_exists = self._query("SELECT COUNT(*) FROM ChargingPoint WHERE point_id = %s", (p1,))[0][0]
        p1_res = self._query("SELECT COUNT(*) FROM Reservation WHERE point_id = %s", (p1,))[0][0]
        self.assertTrue((p1_exists == 0 and p1_res == 0) or (p1_exists == 1 and p1_res == 1), (p1_exists, p1_res))

        # Race B: two operator threads simultaneously delete Q1 and Q2 -> EXACTLY 1 survives!
        sid_b, [q1, q2] = self._new_station(1, 0.0042, point_count=2)
        op_b1 = self._new_client("ozokcu.akar@abroad.test")
        op_b2 = self._new_client("ozokcu.akar@abroad.test")
        bb = threading.Barrier(2)
        codes_b: list[int] = []
        lb = threading.Lock()

        def del_q(client, qid):
            bb.wait()
            code = client.post(f"/operator/stations/{sid_b}/points/{qid}/delete", follow_redirects=True).status_code
            with lb:
                codes_b.append(code)

        t1 = threading.Thread(target=del_q, args=(op_b1, q1))
        t2 = threading.Thread(target=del_q, args=(op_b2, q2))
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(codes_b, [200, 200])
        surviving = self._query("SELECT COUNT(*) FROM ChargingPoint WHERE station_id = %s", (sid_b,))[0][0]
        self.assertEqual(surviving, 1, f"Last-point guard violated: {surviving} points left")

        # Race C: delete entire station vs book its point R1
        sid_c, [r1] = self._new_station(1, 0.0044, point_count=1)
        day_c = (date.today() + timedelta(days=81)).isoformat()
        op_c = self._new_client("ozokcu.akar@abroad.test")
        dr_c = self._new_client(e1)
        bc = threading.Barrier(2)
        codes_c: dict[str, int] = {}

        def del_station():
            bc.wait()
            codes_c["op"] = op_c.post(f"/operator/stations/{sid_c}/delete", follow_redirects=True).status_code

        def book_r1():
            bc.wait()
            codes_c["dr"] = dr_c.post(
                "/reservations",
                data={"city": "İstanbul", "point_id": r1, "vehicle_id": v1, "day": day_c, "start": "10:00", "end": "11:00"},
                follow_redirects=True,
            ).status_code

        t1 = threading.Thread(target=del_station)
        t2 = threading.Thread(target=book_r1)
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(codes_c, {"op": 200, "dr": 200})
        st_exists = self._query("SELECT COUNT(*) FROM ChargingStation WHERE station_id = %s", (sid_c,))[0][0]
        r1_exists = self._query("SELECT COUNT(*) FROM ChargingPoint WHERE point_id = %s", (r1,))[0][0]
        r1_res = self._query("SELECT COUNT(*) FROM Reservation WHERE point_id = %s", (r1,))[0][0]
        self.assertTrue(
            (st_exists == 0 and r1_exists == 0 and r1_res == 0)
            or (st_exists == 1 and r1_exists == 1 and r1_res == 1),
            (st_exists, r1_exists, r1_res),
        )

    # ---------------------------------------------------------------- 4. Vehicle connector change vs booking

    def test_vehicle_connector_change_vs_simultaneous_booking_race(self) -> None:
        sid, [pid] = self._new_station(1, 0.0060, point_count=1)
        for rnd in range(4):
            email = f"race.veh.{rnd}@abroad.test"
            reg_c = self.app.test_client()
            reg_c.post("/register", data={"first_name": "Race", "last_name": "Driver", "email": email, "password": "Password123!", "password2": "Password123!"})
            uid = self._query("SELECT user_id FROM `User` WHERE email = %s", (email,))[0][0]
            vid = self._exec(
                "INSERT INTO Vehicle (user_id, plate, make, model, battery_kwh, connector_type) "
                "VALUES (%s, %s, 'Togg', 'T10X', 88.50, 'CCS2')",
                (uid, f"34RCV{rnd:02d}"),
            )
            day_str = (date.today() + timedelta(days=90 + rnd)).isoformat()
            c_edit = self._new_client(email, "Password123!")
            c_book = self._new_client(email, "Password123!")
            barrier = threading.Barrier(2)
            codes: dict[str, int] = {}

            def change_conn():
                barrier.wait()
                codes["edit"] = c_edit.post(
                    f"/vehicles/{vid}/edit",
                    data={"make": "Togg", "model": "T10X", "battery_kwh": "88.50", "connector_type": "CHAdeMO"},
                    follow_redirects=True,
                ).status_code

            def book_car():
                barrier.wait()
                codes["book"] = c_book.post(
                    "/reservations",
                    data={"city": "İstanbul", "point_id": pid, "vehicle_id": vid, "day": day_str, "start": "10:00", "end": "11:00"},
                    follow_redirects=True,
                ).status_code

            t1 = threading.Thread(target=change_conn)
            t2 = threading.Thread(target=book_car)
            t1.start(); t2.start(); t1.join(); t2.join()
            self.assertEqual(codes, {"edit": 200, "book": 200})

            conn_type = self._query("SELECT connector_type FROM Vehicle WHERE vehicle_id = %s", (vid,))[0][0]
            active_ccs = self._query(
                "SELECT COUNT(*) FROM Reservation WHERE vehicle_id = %s AND point_id = %s AND status IN ('confirmed', 'in_progress')",
                (vid, pid),
            )[0][0]
            self.assertFalse(
                conn_type == "CHAdeMO" and active_ccs > 0,
                f"Vehicle connector race violation round {rnd}: conn={conn_type}, active={active_ccs}",
            )

    # ---------------------------------------------------------------- 5. Payment concurrency races

    def test_wallet_double_spend_double_pay_invoice_seq_double_refund_and_default_races(self) -> None:
        drivers = self._drivers_with_ccs2(6)
        sid, [pid] = self._new_station(1, 0.0080, point_count=1)
        base_day = date(2024, 5, 1)

        # A. Wallet double-spend: 100 TL balance, 2 sessions of 80 TL each
        u0, e0, v0 = drivers[0]
        self._exec("UPDATE `User` SET balance = 100.00 WHERE user_id = %s", (u0,))
        w0 = self._ensure_method(u0, "wallet", "WALLET", "Race Wallet")
        s_a = self._make_unpaid_session(u0, v0, pid, base_day, Decimal("80.00"))
        s_b = self._make_unpaid_session(u0, v0, pid, base_day + timedelta(days=1), Decimal("80.00"))
        c_wa, c_wb = self._new_client(e0), self._new_client(e0)
        b_ds = threading.Barrier(2)
        codes_ds: list[int] = []
        lds = threading.Lock()

        def pay_w(client, sess_id):
            b_ds.wait()
            code = client.post("/payments", data={"session_id": sess_id, "method_id": w0}, follow_redirects=True).status_code
            with lds:
                codes_ds.append(code)

        t1 = threading.Thread(target=pay_w, args=(c_wa, s_a))
        t2 = threading.Thread(target=pay_w, args=(c_wb, s_b))
        t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(codes_ds, [200, 200])
        statuses_ds = sorted(r[0] for r in self._query("SELECT status FROM Payment WHERE session_id IN (%s, %s)", (s_a, s_b)))
        self.assertEqual(statuses_ds, ["completed", "failed"])
        self.assertEqual(self._query("SELECT balance FROM `User` WHERE user_id = %s", (u0,))[0][0], Decimal("20.00"))

        # B. Same-session 4-thread double-pay with card -> EXACTLY 1 Payment row
        u1, e1, v1 = drivers[1]
        card1 = self._ensure_method(u1, "credit_card", "**** **** **** 7771", "Race Card 1")
        s_dup = self._make_unpaid_session(u1, v1, pid, base_day + timedelta(days=2), Decimal("45.00"))
        clients_dup = [self._new_client(e1) for _ in range(4)]
        b_dup = threading.Barrier(4)
        codes_dup: list[int] = []
        ldup = threading.Lock()

        def pay_dup(client):
            b_dup.wait()
            code = client.post("/payments", data={"session_id": s_dup, "method_id": card1}, follow_redirects=True).status_code
            with ldup:
                codes_dup.append(code)

        ts = [threading.Thread(target=pay_dup, args=(c,)) for c in clients_dup]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(codes_dup, [200] * 4)
        self.assertEqual(self._query("SELECT COUNT(*) FROM Payment WHERE session_id = %s", (s_dup,))[0][0], 1)

        # C. 6 concurrent card payments -> 6 distinct INV-YYYY-NNNNNN invoice numbers
        inv_sessions: list[tuple[int, int, str]] = []
        for idx, (uid, email, vid) in enumerate(drivers):
            cid = self._ensure_method(uid, "credit_card", f"**** **** **** {8800 + idx}", f"Inv Card {idx}")
            sid_inv = self._make_unpaid_session(uid, vid, pid, base_day + timedelta(days=10 + idx), Decimal("30.00"))
            inv_sessions.append((sid_inv, cid, email))
        inv_clients = [self._new_client(email) for _, _, email in inv_sessions]
        b_inv = threading.Barrier(6)
        codes_inv: list[int] = []
        linv = threading.Lock()

        def pay_inv(client, sess_id, meth_id):
            b_inv.wait()
            code = client.post("/payments", data={"session_id": sess_id, "method_id": meth_id}, follow_redirects=True).status_code
            with linv:
                codes_inv.append(code)

        ts = [threading.Thread(target=pay_inv, args=(c, s, m)) for c, (s, m, _) in zip(inv_clients, inv_sessions)]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(codes_inv, [200] * 6)
        inv_nos = [r[0] for r in self._query(
            f"SELECT invoice_no FROM Payment WHERE session_id IN ({','.join(['%s'] * 6)})",
            tuple(s for s, _, _ in inv_sessions),
        )]
        self.assertEqual(len(inv_nos), 6)
        self.assertEqual(len(set(inv_nos)), 6, f"Duplicate invoice numbers: {inv_nos}")

        # D. Admin 4-thread concurrent double-refund on completed wallet payment -> credited EXACTLY ONCE
        completed_wallet_pay = self._query("SELECT payment_id, amount FROM Payment WHERE session_id IN (%s, %s) AND status = 'completed'", (s_a, s_b))[0]
        pay_ref_id, pay_ref_amt = completed_wallet_pay
        bal_before = self._query("SELECT balance FROM `User` WHERE user_id = %s", (u0,))[0][0]
        admin_clients = [self._new_client("isin.duran@abroad.test") for _ in range(4)]
        b_ref = threading.Barrier(4)
        codes_ref: list[int] = []
        lref = threading.Lock()

        def do_refund(client):
            b_ref.wait()
            code = client.post(f"/payments/{pay_ref_id}/refund", follow_redirects=True).status_code
            with lref:
                codes_ref.append(code)

        ts = [threading.Thread(target=do_refund, args=(c,)) for c in admin_clients]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(codes_ref, [200] * 4)
        self.assertEqual(self._query("SELECT status FROM Payment WHERE payment_id = %s", (pay_ref_id,))[0][0], "refunded")
        self.assertEqual(self._query("SELECT balance FROM `User` WHERE user_id = %s", (u0,))[0][0], bal_before + pay_ref_amt)

        # E. 4-thread concurrent default-method toggle -> EXACTLY 1 default remains
        m_a = self._ensure_method(u0, "debit_card", "**** **** **** 5501", "Def A")
        m_b = self._ensure_method(u0, "debit_card", "**** **** **** 5502", "Def B")
        def_clients = [self._new_client(e0) for _ in range(4)]
        b_def = threading.Barrier(4)
        codes_def: list[int] = []
        ldef = threading.Lock()

        def toggle_def(client, mid):
            b_def.wait()
            code = client.post(f"/payment-methods/{mid}/default", follow_redirects=True).status_code
            with ldef:
                codes_def.append(code)

        ts = [threading.Thread(target=toggle_def, args=(c, m_a if i % 2 == 0 else m_b)) for i, c in enumerate(def_clients)]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(codes_def, [200] * 4)
        def_count = self._query("SELECT COUNT(*) FROM PaymentMethod WHERE user_id = %s AND is_default = TRUE", (u0,))[0][0]
        self.assertEqual(def_count, 1)

    # ---------------------------------------------------------------- 6. Session double-start & double-finish

    def test_session_double_start_and_double_finish_races(self) -> None:
        u0, e0, v0 = self._drivers_with_ccs2(1)[0]
        _, [pid] = self._new_station(1, 0.0095, open_t="00:00:00", close_t="23:59:59", point_count=1)
        res_id = self._exec(
            "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
            "VALUES (%s, %s, %s, DATE_ADD(NOW(), INTERVAL 2 MINUTE), DATE_ADD(NOW(), INTERVAL 55 MINUTE), 'confirmed')",
            (u0, v0, pid),
        )
        start_clients = [self._new_client(e0) for _ in range(4)]
        b_start = threading.Barrier(4)
        codes_s: list[int] = []
        ls = threading.Lock()

        def do_start(client):
            b_start.wait()
            code = client.post(f"/reservations/{res_id}/start", follow_redirects=True).status_code
            with ls:
                codes_s.append(code)

        ts = [threading.Thread(target=do_start, args=(c,)) for c in start_clients]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(codes_s, [200] * 4)
        sessions = self._query("SELECT session_id, status FROM ChargingSession WHERE reservation_id = %s", (res_id,))
        self.assertEqual(len(sessions), 1)
        sess_id = sessions[0][0]

        self._exec("UPDATE ChargingSession SET start_time = DATE_SUB(NOW(), INTERVAL 5 MINUTE) WHERE session_id = %s", (sess_id,))
        fin_clients = [self._new_client(e0) for _ in range(4)]
        b_fin = threading.Barrier(4)
        codes_f: list[int] = []
        lf = threading.Lock()

        def do_finish(client):
            b_fin.wait()
            code = client.post(f"/sessions/{sess_id}/finish", data={"energy_kwh": "12.0"}, follow_redirects=True).status_code
            with lf:
                codes_f.append(code)

        ts = [threading.Thread(target=do_finish, args=(c,)) for c in fin_clients]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(codes_f, [200] * 4)
        st_f, en_f, cost_f = self._query("SELECT status, energy_kwh, cost FROM ChargingSession WHERE session_id = %s", (sess_id,))[0]
        self.assertEqual((st_f, en_f, cost_f), ("completed", Decimal("12.000"), Decimal("120.00")))

    # ---------------------------------------------------------------- 7. Security, session invalidation, XSS, SQLi & fuzzing

    def test_midflight_deactivation_role_change_headers_sqli_xss_and_fuzzing(self) -> None:
        # Open redirect hardening unit checks
        for bad in (
            "//evil.com",
            "/\\evil.com",
            "\\/evil.com",
            "https://evil.com",
            "javascript:alert(1)",
            "/ok\r\nSet-Cookie:x=1",
            "/ok\x00evil",
        ):
            self.assertIsNone(safe_next(bad), f"safe_next should reject {bad!r}")
        self.assertEqual(safe_next("/vehicles?page=2"), "/vehicles?page=2")

        # Security headers & cookie flags
        anon = self.app.test_client()
        login_page = anon.get("/login")
        self.assertEqual(login_page.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(login_page.headers.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertEqual(login_page.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin")

        bad_next = anon.post("/login", data={"email": "egenur.bilgin@abroad.test", "password": "Test1234!", "next": "/\\evil.com"})
        self.assertEqual(bad_next.status_code, 302)
        self.assertNotIn("evil.com", bad_next.headers["Location"])
        set_cookie = bad_next.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)

        # Mid-flight deactivation & role change on a fresh user
        fresh_email = "midflight.sec@abroad.test"
        driver_c = self.app.test_client()
        driver_c.post("/register", data={"first_name": "Sec", "last_name": "Test", "email": fresh_email, "password": "Password123!", "password2": "Password123!"})
        fresh_uid = self._query("SELECT user_id FROM `User` WHERE email = %s", (fresh_email,))[0][0]
        self.assertEqual(driver_c.get("/profile").status_code, 200)
        self.assertEqual(driver_c.get("/admin/users").status_code, 403)

        admin_c = self._new_client("isin.duran@abroad.test")
        # Promote to admin -> takes effect IMMEDIATELY without re-login
        admin_c.post(f"/admin/users/{fresh_uid}/role", data={"new_role": "admin"})
        self.assertEqual(driver_c.get("/admin/users").status_code, 200)
        # Demote back -> immediately HTTP 403
        admin_c.post(f"/admin/users/{fresh_uid}/role", data={"new_role": "user"})
        self.assertEqual(driver_c.get("/admin/users").status_code, 403)
        # Deactivate -> next request bounces to /login and writes nothing
        admin_c.post(f"/admin/users/{fresh_uid}/active", data={"set_active": "0"})
        for url in ("/profile", "/vehicles", "/reservations", "/wallet/top-up"):
            resp = driver_c.get(url) if url == "/profile" else driver_c.post(url, data={"amount": "100"})
            self.assertEqual(resp.status_code, 302, url)
            self.assertIn("/login", resp.headers["Location"], url)

        # SQLi, Stored XSS & Turkish Unicode fuzzing
        users_before = self._query("SELECT COUNT(*) FROM `User`")[0][0]
        payloads = [
            "' OR '1'='1",
            '"; DROP TABLE `User`; --',
            "<script>alert(1)</script>",
            "<img src=x onerror=alert(1)>",
            "%_\\",
            "ğüşiöçĞÜŞİÖÇ",
        ]
        egenur_c = self._new_client("egenur.bilgin@abroad.test")
        for p in payloads:
            self.assertEqual(egenur_c.get("/stations/search", query_string={"q": p}).status_code, 200)
            self.assertEqual(admin_c.get("/admin/users", query_string={"q": p}).status_code, 200)
            self.assertEqual(admin_c.get("/admin/reservations", query_string={"q": p}).status_code, 200)

        xss_label = "<script>alert(1)</script>"
        egenur_c.post("/payment-methods", data={"type": "credit_card", "label": xss_label, "last4": "1111"})
        pm_html = egenur_c.get("/payment-methods").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", pm_html)
        self.assertIn(html.escape(xss_label), pm_html)

        # All tables still intact after SQLi fuzzing
        self.assertEqual(self._query("SELECT COUNT(*) FROM `User`")[0][0], users_before)

        # Extreme query & URL parameter fuzzing -> zero 500s
        fuzz_urls = [
            "/stations?page=-1",
            "/stations?page=0",
            "/stations?page=999999",
            "/stations?page=abc",
            "/reports/utilization?days=-5",
            "/reports/utilization?days=99999",
            "/stations/999999/reviews",
            "/payments/999999/invoice",
            "/operator/stations/999999",
        ]
        op_c = self._new_client("ozokcu.akar@abroad.test")
        for url in fuzz_urls:
            client = op_c if url.startswith(("/reports/utilization", "/operator/")) else egenur_c
            code = client.get(url, follow_redirects=True).status_code
            self.assertLess(code, 500, f"5xx error on {url}: {code}")


if __name__ == "__main__":
    unittest.main()
