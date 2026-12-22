"""Read-only analytical accuracy, reconciliation, RBAC, and latency SLA tests (Q-01..Q-10, NFR-02, NFR-05)."""

from __future__ import annotations

import statistics
import sys
import time
import unittest
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from app.db import get_connection  # noqa: E402
from scripts.sql_exec import iter_statements  # noqa: E402

QUERIES_DIR = ROOT / "sql" / "queries"
QUERY_FILES = {
    "Q-01": "q01_available_points.sql",
    "Q-02": "q02_utilization.sql",
    "Q-03": "q03_peak_hours.sql",
    "Q-04": "q04_cancel_rate.sql",
    "Q-05": "q05_monthly_revenue.sql",
    "Q-06": "q06_payment_share.sql",
    "Q-07": "q07_top_stations.sql",
    "Q-08": "q08_operator_dashboard.sql",
    "Q-09": "q09_vehicle_activity.sql",
    "Q-10": "q10_dormant_users.sql",
}


def _run_query_file(conn, filename: str) -> tuple[list[tuple], float]:
    """Execute all statements in a query SQL file, returning final rows and SELECT time in ms."""
    sql_text = (QUERIES_DIR / filename).read_text(encoding="utf-8")
    statements = iter_statements(sql_text)
    cur = conn.cursor()
    rows: list[tuple] = []
    elapsed_ms = 0.0
    try:
        for stmt in statements:
            t0 = time.perf_counter()
            cur.execute(stmt)
            if cur.with_rows:
                rows = cur.fetchall()
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
            while cur.nextset():
                if cur.with_rows:
                    cur.fetchall()
    finally:
        cur.close()
    return rows, elapsed_ms


class AnalyticsAndPerformanceTests(unittest.TestCase):
    """Verify Q-01..Q-10 mathematical correctness, cross-query reconciliation, RBAC, and <500 ms SLA."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = create_app()
        cls.app.testing = True

    def setUp(self) -> None:
        self.conn = get_connection()
        self.cur = self.conn.cursor()

    def tearDown(self) -> None:
        self.cur.close()
        self.conn.close()

    def test_q01_through_q10_sql_accuracy_and_reconciliation(self) -> None:
        # Q-01: compatible connectors, active stations, rating desc (NULLs last)
        q01, _ = _run_query_file(self.conn, QUERY_FILES["Q-01"])
        self.assertGreater(len(q01), 0)
        for row in q01:
            self.assertEqual(row[2], "İstanbul")
            self.assertIn(row[4], ("CCS2", "Type2"))

        # Q-02: utilization in [0, 100]
        q02, _ = _run_query_file(self.conn, QUERY_FILES["Q-02"])
        self.assertGreater(len(q02), 0)
        for row in q02:
            pct = row[4]
            if pct is not None:
                self.assertGreaterEqual(pct, Decimal("0"))
                self.assertLessEqual(pct, Decimal("100"))

        # Q-03: max 3 ranked hours per station, non-increasing counts
        q03, _ = _run_query_file(self.conn, QUERY_FILES["Q-03"])
        self.assertGreater(len(q03), 0)
        by_station: dict[int, list[tuple]] = defaultdict(list)
        for row in q03:
            by_station[row[0]].append(row)
        for sid, srows in by_station.items():
            self.assertLessEqual(len(srows), 3, f"station {sid} has >3 peak hours")
            counts = [r[3] for r in srows]
            self.assertEqual(counts, sorted(counts, reverse=True))

        # Q-04: >=5 total bookings and bad_rate > 0.30
        q04, _ = _run_query_file(self.conn, QUERY_FILES["Q-04"])
        self.assertGreater(len(q04), 0)
        for row in q04:
            total, bad = row[3], row[4]
            self.assertGreaterEqual(total, 5)
            self.assertGreater(bad / total, 0.30)

        # Q-05 & Q-06 EXACT cross-query revenue reconciliation
        q05, _ = _run_query_file(self.conn, QUERY_FILES["Q-05"])
        q06, _ = _run_query_file(self.conn, QUERY_FILES["Q-06"])
        q05_total = sum((row[3] for row in q05), Decimal("0.00"))
        q06_total = sum((row[2] for row in q06), Decimal("0.00"))
        q06_pct_sum = sum((row[3] for row in q06), Decimal("0.00"))
        self.assertEqual(q05_total, q06_total)
        self.assertEqual(len(q06), 3)
        self.assertAlmostEqual(float(q06_pct_sum), 100.0, delta=0.05)

        # Q-07: >=5 reviews and city_rank <= 5
        q07, _ = _run_query_file(self.conn, QUERY_FILES["Q-07"])
        self.assertGreater(len(q07), 0)
        for row in q07:
            self.assertGreaterEqual(row[4], 5)
            self.assertLessEqual(row[5], 5)

        # Q-08: zero row multiplication vs independent aggregates for operator 1
        q08, _ = _run_query_file(self.conn, QUERY_FILES["Q-08"])
        q08_sessions = sum(int(r[2]) for r in q08)
        q08_kwh = sum((r[3] for r in q08), Decimal("0"))
        self.cur.execute(
            "SELECT COUNT(*), COALESCE(SUM(cs.energy_kwh), 0) "
            "FROM ChargingSession cs "
            "JOIN Reservation r ON r.reservation_id = cs.reservation_id "
            "JOIN ChargingPoint cp ON cp.point_id = r.point_id "
            "JOIN ChargingStation s ON s.station_id = cp.station_id "
            "WHERE s.operator_id = 1 AND cs.status = 'completed'"
        )
        ref_sessions, ref_kwh = self.cur.fetchone()
        self.assertEqual(q08_sessions, int(ref_sessions))
        self.assertEqual(q08_kwh, ref_kwh)

        # Q-09: matches independent ChargingSession sum for driver 38
        q09, _ = _run_query_file(self.conn, QUERY_FILES["Q-09"])
        self.assertEqual(len(q09), 2)
        q09_kwh = sum((r[4] for r in q09), Decimal("0"))
        self.cur.execute(
            "SELECT COALESCE(SUM(cs.energy_kwh), 0) FROM ChargingSession cs "
            "JOIN Reservation r ON r.reservation_id = cs.reservation_id "
            "WHERE r.user_id = 38 AND cs.status = 'completed'"
        )
        self.assertEqual(q09_kwh, self.cur.fetchone()[0])

        # Q-10: active drivers with zero reservations in last 90 days + enriched activity columns
        q10, _ = _run_query_file(self.conn, QUERY_FILES["Q-10"])
        self.assertGreater(len(q10), 0)
        for row in q10:
            uid = row[0]
            vehicle_count, lifetime_bookings, last_booking_at, days_inactive = row[5], row[6], row[7], row[8]
            lifetime_kwh, lifetime_spent_try, segment, seg_rank = row[9], row[10], row[11], row[12]
            self.assertGreaterEqual(vehicle_count, 0)
            self.assertGreaterEqual(lifetime_bookings, 0)
            self.assertIn(segment, ("Never booked", "90+ days inactive"))
            self.assertGreaterEqual(seg_rank, 1)
            self.assertGreaterEqual(lifetime_kwh, Decimal("0"))
            self.assertGreaterEqual(lifetime_spent_try, Decimal("0"))
            if lifetime_bookings == 0:
                self.assertIsNone(last_booking_at)
                self.assertEqual(segment, "Never booked")
            else:
                self.assertIsNotNone(last_booking_at)
                self.assertGreaterEqual(days_inactive, 90)
                self.assertEqual(segment, "90+ days inactive")
            self.cur.execute(
                "SELECT role, is_active FROM `User` WHERE user_id = %s", (uid,)
            )
            role, is_active = self.cur.fetchone()
            self.assertEqual((role, is_active), ("user", 1))
            self.cur.execute(
                "SELECT COUNT(*) FROM Reservation WHERE user_id = %s AND start_time >= NOW() - INTERVAL 90 DAY",
                (uid,),
            )
            self.assertEqual(int(self.cur.fetchone()[0]), 0)

    def test_all_report_endpoints_rbac_and_operator_isolation(self) -> None:
        """Verify HTTP status matrix and operator tenant isolation across report routes."""
        client = self.app.test_client()

        # Public reports
        for url in ("/points/available", "/reports/top-stations"):
            self.assertEqual(client.get(url).status_code, 200, url)

        # Operator 1 (Sharz.net) cannot tamper ?operator_id=2 to see another company's rows
        client.post("/login", data={"email": "ozokcu.akar@abroad.test", "password": "Test1234!"})
        self.cur.execute("SELECT name FROM ChargingStation WHERE operator_id = 2 AND status = 'active' LIMIT 1")
        other_station = self.cur.fetchone()[0]
        self.cur.execute("SELECT company_name FROM StationOperator WHERE operator_id = 2")
        other_company = self.cur.fetchone()[0]

        util_html = client.get("/reports/utilization?operator_id=2").get_data(as_text=True)
        self.assertNotIn(other_station, util_html)
        peak_html = client.get("/reports/peak-hours?operator_id=2").get_data(as_text=True)
        self.assertNotIn(other_station, peak_html)
        rev_html = client.get("/reports/monthly-revenue?operator_id=2").get_data(as_text=True)
        self.assertNotIn(other_company, rev_html)
        self.assertEqual(client.get("/operator/dashboard").status_code, 200)
        self.assertEqual(client.get("/reports/cancel-rate").status_code, 403)
        self.assertEqual(client.get("/reports/dormant-users").status_code, 403)
        client.post("/logout")

        # Admin sees all reports HTTP 200
        client.post("/login", data={"email": "isin.duran@abroad.test", "password": "Test1234!"})
        for url in (
            "/reports/utilization",
            "/reports/peak-hours",
            "/reports/cancel-rate",
            "/reports/monthly-revenue",
            "/reports/payment-share",
            "/reports/top-stations",
            "/reports/dormant-users",
        ):
            self.assertEqual(client.get(url).status_code, 200, url)

    def test_nfr02_nfr05_query_latency_under_500ms(self) -> None:
        """Warm median latency for every Q-01..Q-10 query stays under 500 ms on 111,710 rows."""
        timings: dict[str, float] = {}
        for qid, fname in QUERY_FILES.items():
            _run_query_file(self.conn, fname)  # warm-up
            samples = [_run_query_file(self.conn, fname)[1] for _ in range(3)]
            med = statistics.median(samples)
            timings[qid] = round(med, 1)
            self.assertLess(med, 500.0, f"{qid} exceeded 500 ms SLA: {med:.1f} ms")
        print("\n[NFR Latency Median ms]", timings)


if __name__ == "__main__":
    unittest.main()
