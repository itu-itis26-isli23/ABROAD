"""Tests for the station search, available points and operator station forms
(FR-03, FR-04, FR-11).

These validation tests need no database: they check the form parsing that runs
before any SQL is sent.
Run: python -m unittest discover -s tests -t . -v
"""

from __future__ import annotations

import sys
import unittest
from datetime import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.available_points import _read_slot  # noqa: E402
from app.operator_stations import read_decimal, read_station_form  # noqa: E402
from app.station_search import _boolean_terms  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
