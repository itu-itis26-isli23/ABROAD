"""Checks for the SQL splitter. No database is required."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.sql_exec import iter_statements


def test_split_keeps_text_and_drops_comments() -> None:
    """Split three statements and ignore a comment-only tail.

    Input: a short script with a quoted semicolon and a line comment.
    Output: none. Raises AssertionError when the split is wrong.
    """
    script = """
    -- header
    INSERT INTO t (note) VALUES ('a;b');
    INSERT INTO t (note) VALUES ('c');
    -- trailing note
    """
    statements = iter_statements(script)
    assert len(statements) == 2
    assert "'a;b'" in statements[0]
    assert "'c'" in statements[1]


def test_seed_large_files_parse() -> None:
    """Check that only sql/seed_large exists and all 11 SQL files parse.

    Input: none.
    Output: none. Raises AssertionError if old seed remains or files fail to parse.
    """
    assert not (ROOT / "sql" / "seed").exists()
    expected = [
        "01_user.sql",
        "02_station_operator.sql",
        "03_charging_station.sql",
        "04_charging_point.sql",
        "05_vehicle.sql",
        "06_payment_method.sql",
        "07_reservation.sql",
        "08_charging_session.sql",
        "09_payment.sql",
        "10_review.sql",
        "11_status_updates.sql",
    ]
    seed_dir = ROOT / "sql" / "seed_large"
    files = sorted(seed_dir.glob("*.sql"))
    assert [path.name for path in files] == expected
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert len(iter_statements(text)) >= 1, path.name
    users_text = (seed_dir / "01_user.sql").read_text(encoding="utf-8")
    assert "egenur.bilgin@abroad.test" in users_text
    assert "isin.duran@abroad.test" in users_text


if __name__ == "__main__":
    test_split_keeps_text_and_drops_comments()
    test_seed_large_files_parse()
    print("sql split and seed_large checks passed")
