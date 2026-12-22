"""Checks for the SQL splitter. No database is required."""

from __future__ import annotations

import re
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


def test_all_sql_directories_parse() -> None:
    """Verify schema, triggers, procedures, events, queries, and CRUD SQL files.

    Input: none.
    Output: none. Raises AssertionError when any folder count or syntax check fails.
    """
    schema_files = sorted((ROOT / "sql" / "schema").glob("*.sql"))
    expected_schema = [
        "00_drop.sql",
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
    ]
    assert [p.name for p in schema_files] == expected_schema, schema_files
    for path in schema_files:
        assert len(iter_statements(path.read_text(encoding="utf-8"))) >= 1, path.name

    trigger_files = sorted((ROOT / "sql" / "triggers").glob("*.sql"))
    assert len(trigger_files) == 9, trigger_files
    for path in trigger_files:
        text = path.read_text(encoding="utf-8")
        assert re.search(r"CREATE\s+TRIGGER\s+`?\w+`?", text, re.IGNORECASE), path.name

    proc_files = sorted((ROOT / "sql" / "procedures").glob("*.sql"))
    assert len(proc_files) == 3, proc_files
    for path in proc_files:
        text = path.read_text(encoding="utf-8")
        assert re.search(r"CREATE\s+PROCEDURE\s+`?\w+`?", text, re.IGNORECASE), path.name

    event_files = sorted((ROOT / "sql" / "events").glob("*.sql"))
    assert [p.name for p in event_files] == ["01_no_show_event.sql"], event_files
    event_text = event_files[0].read_text(encoding="utf-8")
    assert re.search(r"CREATE\s+EVENT\s+`?ev_reservation_no_show`?", event_text, re.IGNORECASE)

    query_files = sorted((ROOT / "sql" / "queries").glob("*.sql"))
    assert len(query_files) == 28, len(query_files)
    for path in query_files:
        assert len(iter_statements(path.read_text(encoding="utf-8"))) >= 1, path.name

    crud_expected = [
        "emin_station_point.sql",
        "eymen_operator_review.sql",
        "mert_payment.sql",
        "tufan_user_vehicle.sql",
        "tuna_reservation_session.sql",
    ]
    crud_files = sorted((ROOT / "sql" / "crud").glob("*.sql"))
    assert [p.name for p in crud_files] == crud_expected, crud_files
    for path in crud_files:
        text = path.read_text(encoding="utf-8")
        stmts = iter_statements(text)
        assert len(stmts) >= 2, path.name
        upper = text.upper()
        assert "START TRANSACTION" in upper, path.name
        assert "ROLLBACK" in upper, path.name


if __name__ == "__main__":
    test_split_keeps_text_and_drops_comments()
    test_seed_large_files_parse()
    test_all_sql_directories_parse()
    print("sql split and seed_large checks passed (all 7 SQL directories verified)")
