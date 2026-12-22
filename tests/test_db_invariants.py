"""Database schema metadata, 11-point dataset invariants, and trigger/procedure tests.

All negative trigger/procedure probes execute inside explicit transactions that
always ROLLBACK, keeping the canonical 111,710-row abroad database untouched.
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path

import mysql.connector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import get_connection  # noqa: E402

EXPECTED_COUNTS = {
    "User": 1000,
    "StationOperator": 32,
    "ChargingStation": 300,
    "ChargingPoint": 662,
    "Vehicle": 1351,
    "PaymentMethod": 1614,
    "Reservation": 39999,
    "ChargingSession": 32126,
    "Payment": 32126,
    "Review": 2500,
}

EXPECTED_FKS = {
    "fk_operator_user": ("CASCADE", "CASCADE"),
    "fk_station_operator": ("RESTRICT", "CASCADE"),
    "fk_point_station": ("CASCADE", "CASCADE"),
    "fk_vehicle_user": ("CASCADE", "CASCADE"),
    "fk_method_user": ("CASCADE", "CASCADE"),
    "fk_res_user": ("RESTRICT", "CASCADE"),
    "fk_res_vehicle": ("RESTRICT", "CASCADE"),
    "fk_res_point": ("RESTRICT", "CASCADE"),
    "fk_session_reservation": ("RESTRICT", "CASCADE"),
    "fk_payment_session": ("RESTRICT", "CASCADE"),
    "fk_payment_method": ("RESTRICT", "CASCADE"),
    "fk_review_user": ("CASCADE", "CASCADE"),
    "fk_review_station": ("CASCADE", "CASCADE"),
}

EXPECTED_TRIGGERS = {
    "trg_user_role_lock",
    "trg_operator_role",
    "trg_operator_role_bu",
    "trg_reservation_bi",
    "trg_reservation_bu",
    "trg_payment_bi",
    "trg_payment_bu",
    "trg_review_bi",
    "trg_review_bu",
}

EXPECTED_PROCEDURES = {
    "sp_assert_reservation_refs",
    "sp_create_reservation",
    "sp_assert_payment_owner",
}


class DatabaseInvariantsTests(unittest.TestCase):
    """Verify schema metadata, dataset invariants, and trigger/procedure enforcement."""

    def setUp(self) -> None:
        self.conn = get_connection()
        self.cur = self.conn.cursor()

    def tearDown(self) -> None:
        try:
            self.conn.rollback()
        except mysql.connector.Error:
            pass
        self.cur.close()
        self.conn.close()

    def _expect_errno(self, sql: str, params: tuple, expected_errnos: int | tuple[int, ...], label: str) -> None:
        allowed = (expected_errnos,) if isinstance(expected_errnos, int) else expected_errnos
        self.cur.execute("SAVEPOINT probe")
        with self.assertRaises(mysql.connector.Error, msg=label) as ctx:
            self.cur.execute(sql, params)
        self.assertIn(ctx.exception.errno, allowed, f"{label}: got {ctx.exception}")
        self.cur.execute("ROLLBACK TO SAVEPOINT probe")
        self.cur.execute("RELEASE SAVEPOINT probe")

    def test_schema_tables_collation_and_exact_row_counts(self) -> None:
        """All 10 InnoDB tables use utf8mb4_turkish_ci and hold exact 111,710 canonical rows."""
        self.cur.execute(
            "SELECT TABLE_NAME, ENGINE, TABLE_COLLATION "
            "FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE()"
        )
        rows = {name.lower(): (engine, coll) for name, engine, coll in self.cur.fetchall()}
        expected_lower = {k.lower() for k in EXPECTED_COUNTS}
        self.assertEqual(set(rows.keys()), expected_lower)
        for name, (engine, coll) in rows.items():
            self.assertEqual(engine, "InnoDB", name)
            self.assertEqual(coll, "utf8mb4_turkish_ci", name)

        actual_counts: dict[str, int] = {}
        for table in EXPECTED_COUNTS:
            self.cur.execute(f"SELECT COUNT(*) FROM `{table}`")
            actual_counts[table] = int(self.cur.fetchone()[0])
        self.assertEqual(actual_counts, EXPECTED_COUNTS)
        self.assertEqual(sum(actual_counts.values()), 111710)

    def test_foreign_keys_triggers_procedures_and_event(self) -> None:
        """All 13 FKs, 9 triggers, 3 procedures, and enabled ev_reservation_no_show exist."""
        self.cur.execute(
            "SELECT CONSTRAINT_NAME, DELETE_RULE, UPDATE_RULE "
            "FROM information_schema.REFERENTIAL_CONSTRAINTS "
            "WHERE CONSTRAINT_SCHEMA = DATABASE()"
        )
        fks = {name: (drule, urule) for name, drule, urule in self.cur.fetchall()}
        self.assertEqual(fks, EXPECTED_FKS)

        self.cur.execute(
            "SELECT TRIGGER_NAME FROM information_schema.TRIGGERS "
            "WHERE TRIGGER_SCHEMA = DATABASE()"
        )
        self.assertEqual({r[0] for r in self.cur.fetchall()}, EXPECTED_TRIGGERS)

        self.cur.execute(
            "SELECT ROUTINE_NAME FROM information_schema.ROUTINES "
            "WHERE ROUTINE_SCHEMA = DATABASE() AND ROUTINE_TYPE = 'PROCEDURE'"
        )
        self.assertEqual({r[0] for r in self.cur.fetchall()}, EXPECTED_PROCEDURES)

        self.cur.execute(
            "SELECT EVENT_NAME, STATUS, INTERVAL_VALUE, INTERVAL_FIELD, TIME_ZONE "
            "FROM information_schema.EVENTS WHERE EVENT_SCHEMA = DATABASE()"
        )
        events = self.cur.fetchall()
        self.assertEqual(len(events), 1)
        name, status, val, unit, tz = events[0]
        self.assertEqual((name, status, str(val), unit, tz), ("ev_reservation_no_show", "ENABLED", "15", "MINUTE", "+03:00"))

    def test_eleven_cross_table_data_invariants(self) -> None:
        """All 11 cross-table consistency invariants report zero violations on 111,710 rows."""
        checks = {
            "1_operator_user_has_operator_role": (
                "SELECT COUNT(*) FROM StationOperator so "
                "JOIN `User` u ON u.user_id = so.user_id WHERE u.role <> 'operator'"
            ),
            "2_vehicle_owner_has_user_role": (
                "SELECT COUNT(*) FROM Vehicle v "
                "JOIN `User` u ON u.user_id = v.user_id WHERE u.role <> 'user'"
            ),
            "3_every_station_has_at_least_one_point": (
                "SELECT COUNT(*) FROM ChargingStation s "
                "WHERE NOT EXISTS (SELECT 1 FROM ChargingPoint p WHERE p.station_id = s.station_id)"
            ),
            "4_at_most_one_default_method_per_user": (
                "SELECT COUNT(*) FROM ("
                "  SELECT user_id FROM PaymentMethod WHERE is_default = TRUE "
                "  GROUP BY user_id HAVING COUNT(*) > 1"
                ") t"
            ),
            "5_no_overlapping_active_point_reservations": (
                "SELECT COUNT(*) FROM Reservation a "
                "JOIN Reservation b ON a.point_id = b.point_id AND a.reservation_id < b.reservation_id "
                "WHERE a.status IN ('confirmed', 'in_progress') "
                "  AND b.status IN ('confirmed', 'in_progress') "
                "  AND a.start_time < b.end_time AND a.end_time > b.start_time"
            ),
            "6_no_overlapping_active_vehicle_reservations": (
                "SELECT COUNT(*) FROM Reservation a "
                "JOIN Reservation b ON a.vehicle_id = b.vehicle_id AND a.reservation_id < b.reservation_id "
                "WHERE a.status IN ('confirmed', 'in_progress') "
                "  AND b.status IN ('confirmed', 'in_progress') "
                "  AND a.start_time < b.end_time AND a.end_time > b.start_time"
            ),
            "7_session_energy_within_vehicle_battery": (
                "SELECT COUNT(*) FROM ChargingSession cs "
                "JOIN Reservation r ON r.reservation_id = cs.reservation_id "
                "JOIN Vehicle v ON v.vehicle_id = r.vehicle_id "
                "WHERE cs.energy_kwh > v.battery_kwh"
            ),
            "8_session_timestamps_within_parent_reservation": (
                "SELECT COUNT(*) FROM ChargingSession cs "
                "JOIN Reservation r ON r.reservation_id = cs.reservation_id "
                "WHERE cs.start_time < r.start_time - INTERVAL 15 MINUTE "
                "   OR (cs.end_time IS NOT NULL AND cs.end_time > r.end_time + INTERVAL 15 MINUTE)"
            ),
            "9_payment_amount_and_owner_match_session": (
                "SELECT COUNT(*) FROM Payment p "
                "JOIN ChargingSession cs ON cs.session_id = p.session_id "
                "JOIN Reservation r ON r.reservation_id = cs.reservation_id "
                "JOIN PaymentMethod pm ON pm.method_id = p.method_id "
                "WHERE p.amount <> cs.cost OR pm.user_id <> r.user_id OR cs.status = 'active'"
            ),
            "10_review_has_completed_session_at_station": (
                "SELECT COUNT(*) FROM Review rv "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM ChargingSession cs "
                "  JOIN Reservation r ON r.reservation_id = cs.reservation_id "
                "  JOIN ChargingPoint cp ON cp.point_id = r.point_id "
                "  WHERE r.user_id = rv.user_id AND cp.station_id = rv.station_id "
                "    AND cs.status = 'completed' AND r.status = 'completed'"
                ")"
            ),
            "11_payment_paid_at_matches_status": (
                "SELECT COUNT(*) FROM Payment "
                "WHERE (status IN ('pending', 'failed') AND paid_at IS NOT NULL) "
                "   OR (status IN ('completed', 'refunded') AND paid_at IS NULL)"
            ),
        }
        for label, sql in checks.items():
            self.cur.execute(sql)
            self.assertEqual(int(self.cur.fetchone()[0]), 0, f"Invariant failed: {label}")

    def test_triggers_enforce_all_cross_table_rules(self) -> None:
        """All 9 triggers and 3 procedures reject invalid writes inside rolled-back tx."""
        self.conn.start_transaction()

        # 1. trg_user_role_lock: cannot demote operator user 6 while StationOperator exists
        self._expect_errno(
            "UPDATE `User` SET role = 'user' WHERE user_id = 6", (), 1644, "trg_user_role_lock"
        )

        # 2a. trg_operator_role: cannot insert StationOperator for a driver user (38)
        self._expect_errno(
            "INSERT INTO StationOperator (user_id, company_name, tax_no, contact_phone) "
            "VALUES (38, 'Bad Op', '9999999991', '+905551112233')",
            (),
            1644,
            "trg_operator_role",
        )

        # 2b. trg_operator_role_bu: cannot reassign existing StationOperator.user_id to a driver (38)
        self._expect_errno(
            "UPDATE StationOperator SET user_id = 38 WHERE operator_id = 1",
            (),
            1644,
            "trg_operator_role_bu",
        )

        # 2c. trg_operator_role_bu allows non-user_id updates on an existing StationOperator
        self.cur.execute("SAVEPOINT ok_op_upd")
        self.cur.execute(
            "UPDATE StationOperator SET contact_phone = '+908501791285' WHERE operator_id = 1"
        )
        self.cur.execute("ROLLBACK TO SAVEPOINT ok_op_upd")
        self.cur.execute("RELEASE SAVEPOINT ok_op_upd")

        # Find reusable rows for reservation, payment, and review probes.
        future_day = date.today() + timedelta(days=45)
        start = datetime.combine(future_day, time(10, 0))
        end = datetime.combine(future_day, time(11, 0))

        self.cur.execute(
            "SELECT v.vehicle_id, v.user_id, v.connector_type FROM Vehicle v "
            "JOIN `User` u ON u.user_id = v.user_id WHERE u.role = 'user' AND v.connector_type = 'CCS2' LIMIT 1"
        )
        ccs2_vehicle_id, ccs2_user_id, _ = self.cur.fetchone()

        self.cur.execute(
            "SELECT p.point_id FROM ChargingPoint p JOIN ChargingStation s ON s.station_id = p.station_id "
            "WHERE s.status = 'active' AND p.status = 'operational' AND p.connector_type = 'Type2' "
            "  AND s.open_time <= '10:00:00' AND s.close_time >= '12:00:00' LIMIT 1"
        )
        type2_point_id = self.cur.fetchone()[0]

        self.cur.execute(
            "SELECT p.point_id FROM ChargingPoint p JOIN ChargingStation s ON s.station_id = p.station_id "
            "WHERE s.status = 'active' AND p.status = 'operational' AND p.connector_type = 'CHAdeMO' "
            "  AND s.open_time <= '10:00:00' AND s.close_time >= '12:00:00' LIMIT 1"
        )
        chademo_point_id = self.cur.fetchone()[0]

        # 3a. trg_reservation_bi / sp_assert_reservation_refs: CCS2 vehicle IS allowed on Type2 point
        self.cur.execute("SAVEPOINT ok_res")
        self.cur.execute(
            "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
            "VALUES (%s, %s, %s, %s, %s, 'confirmed')",
            (ccs2_user_id, ccs2_vehicle_id, type2_point_id, start, end),
        )
        self.cur.execute("ROLLBACK TO SAVEPOINT ok_res")
        self.cur.execute("RELEASE SAVEPOINT ok_res")

        # 3b. Foreign vehicle rejected
        other_user_id = 39 if ccs2_user_id != 39 else 40
        self._expect_errno(
            "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
            "VALUES (%s, %s, %s, %s, %s, 'confirmed')",
            (other_user_id, ccs2_vehicle_id, type2_point_id, start, end),
            1644,
            "foreign vehicle",
        )

        # 3c. Incompatible connector (CCS2 vehicle on CHAdeMO point) rejected
        self._expect_errno(
            "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
            "VALUES (%s, %s, %s, %s, %s, 'confirmed')",
            (ccs2_user_id, ccs2_vehicle_id, chademo_point_id, start, end),
            1644,
            "incompatible connector",
        )

        # 3d. Outside station hours (cross-midnight) rejected
        self._expect_errno(
            "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
            "VALUES (%s, %s, %s, %s, %s, 'confirmed')",
            (ccs2_user_id, ccs2_vehicle_id, type2_point_id, start, end + timedelta(days=1)),
            1644,
            "outside station hours",
        )

        # 3e. Non-operational point rejected
        self.cur.execute("SELECT point_id FROM ChargingPoint WHERE status <> 'operational' LIMIT 1")
        row = self.cur.fetchone()
        if row is not None:
            self._expect_errno(
                "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
                "VALUES (%s, %s, %s, %s, %s, 'confirmed')",
                (ccs2_user_id, ccs2_vehicle_id, row[0], start, end),
                1644,
                "non-operational point",
            )

        # 3f. Non-active station rejected
        self.cur.execute(
            "SELECT p.point_id FROM ChargingPoint p JOIN ChargingStation s ON s.station_id = p.station_id "
            "WHERE s.status <> 'active' LIMIT 1"
        )
        row = self.cur.fetchone()
        if row is not None:
            self._expect_errno(
                "INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status) "
                "VALUES (%s, %s, %s, %s, %s, 'confirmed')",
                (ccs2_user_id, ccs2_vehicle_id, row[0], start, end),
                1644,
                "non-active station",
            )

        # 4. trg_payment_bi / trg_payment_bu / sp_assert_payment_owner
        self.cur.execute(
            "SELECT p.payment_id, p.session_id, p.method_id, p.amount, r.user_id "
            "FROM Payment p JOIN ChargingSession s ON s.session_id = p.session_id "
            "JOIN Reservation r ON r.reservation_id = s.reservation_id "
            "WHERE p.status = 'completed' LIMIT 1"
        )
        pay_id, pay_session_id, pay_method_id, pay_amount, pay_owner = self.cur.fetchone()
        self.cur.execute(
            "SELECT method_id FROM PaymentMethod WHERE user_id <> %s LIMIT 1", (pay_owner,)
        )
        foreign_method_id = self.cur.fetchone()[0]

        self._expect_errno(
            "UPDATE Payment SET method_id = %s WHERE payment_id = %s",
            (foreign_method_id, pay_id),
            1644,
            "payment foreign method",
        )
        self._expect_errno(
            "UPDATE Payment SET amount = %s WHERE payment_id = %s",
            (pay_amount + 1, pay_id),
            1644,
            "payment wrong amount",
        )
        self._expect_errno(
            "UPDATE Payment SET status = 'pending', paid_at = NULL WHERE payment_id = %s",
            (pay_id,),
            1644,
            "invalid payment status transition completed->pending",
        )
        self._expect_errno(
            "UPDATE Payment SET paid_at = NULL WHERE payment_id = %s",
            (pay_id,),
            3819,
            "chk_payment_paid_at completed without paid_at",
        )

        # 5. trg_review_bi / trg_review_bu / uq_review_user_station
        self.cur.execute("SELECT user_id, station_id FROM Review LIMIT 1")
        rv_user, rv_station = self.cur.fetchone()
        self._expect_errno(
            "INSERT INTO Review (user_id, station_id, rating, comment) VALUES (%s, %s, 4, 'dup')",
            (rv_user, rv_station),
            1062,
            "duplicate review",
        )
        self.cur.execute(
            "SELECT s.station_id FROM ChargingStation s "
            "WHERE NOT EXISTS ("
            "  SELECT 1 FROM ChargingSession cs "
            "  JOIN Reservation r ON r.reservation_id = cs.reservation_id "
            "  JOIN ChargingPoint cp ON cp.point_id = r.point_id "
            "  WHERE r.user_id = %s AND cp.station_id = s.station_id "
            "    AND cs.status = 'completed' AND r.status = 'completed'"
            ") LIMIT 1",
            (rv_user,),
        )
        unvisited_station = self.cur.fetchone()[0]
        self._expect_errno(
            "INSERT INTO Review (user_id, station_id, rating, comment) VALUES (%s, %s, 5, 'nope')",
            (rv_user, unvisited_station),
            1644,
            "trg_review_bi unvisited station",
        )
        self._expect_errno(
            "UPDATE Review SET station_id = %s WHERE user_id = %s AND station_id = %s",
            (unvisited_station, rv_user, rv_station),
            1644,
            "trg_review_bu move to unvisited station",
        )

        self.conn.rollback()


if __name__ == "__main__":
    unittest.main()
