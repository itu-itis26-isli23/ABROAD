"""Static policy compliance, template integrity, and live CRUD rollback checks.

Verifies mandatory BBF 302E constraints:
- Python + Flask with raw parameterized SQL only (zero ORM, zero SQLite imports).
- No dynamic string formatting (f-strings, %, .format) passed to cursor.execute().
- .env is ignored by git and not tracked.
- All 16 blueprints are registered and all 33 Jinja2 templates parse cleanly.
- All 5 sql/crud/*.sql scripts execute cleanly and leave table row counts unchanged.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from app.db import get_connection  # noqa: E402
from scripts.sql_exec import iter_statements  # noqa: E402

FORBIDDEN_MODULES = {
    "sqlalchemy",
    "peewee",
    "django",
    "sqlite3",
    "sqlmodel",
    "tortoise",
    "pony",
}

EXPECTED_BLUEPRINTS = {
    "stations",
    "station_search",
    "available_points",
    "payments",
    "payment_reports",
    "utilization",
    "reservations",
    "charging_sessions",
    "reports",
    "auth",
    "profile",
    "vehicles",
    "admin",
    "operator_stations",
    "operator",
    "reviews",
}

TABLES = (
    "User",
    "StationOperator",
    "ChargingStation",
    "ChargingPoint",
    "Vehicle",
    "PaymentMethod",
    "Reservation",
    "ChargingSession",
    "Payment",
    "Review",
)


class StaticComplianceTests(unittest.TestCase):
    """Offline checks over source code, git hygiene, blueprints, and templates."""

    def test_no_orm_or_sqlite_imports(self) -> None:
        """No file under app/ or scripts/ imports an ORM or SQLite module."""
        violations: list[str] = []
        for folder in (ROOT / "app", ROOT / "scripts"):
            for path in sorted(folder.rglob("*.py")):
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            top = alias.name.split(".")[0].lower()
                            if top in FORBIDDEN_MODULES:
                                violations.append(f"{path.relative_to(ROOT)}:{node.lineno} import {alias.name}")
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        top = node.module.split(".")[0].lower()
                        if top in FORBIDDEN_MODULES:
                            violations.append(f"{path.relative_to(ROOT)}:{node.lineno} from {node.module}")
        self.assertEqual(violations, [], "\n".join(violations))

    def test_no_dynamic_sql_formatting_in_app(self) -> None:
        """No cursor.execute() call in app/ builds SQL with f-strings, %, or .format()."""
        violations: list[str] = []
        for path in sorted((ROOT / "app").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "execute"
                    and node.args
                ):
                    first = node.args[0]
                    if isinstance(first, ast.JoinedStr):
                        violations.append(f"{path.relative_to(ROOT)}:{node.lineno} f-string in execute()")
                    elif isinstance(first, ast.BinOp) and isinstance(first.op, ast.Mod):
                        violations.append(f"{path.relative_to(ROOT)}:{node.lineno} % format in execute()")
                    elif (
                        isinstance(first, ast.Call)
                        and isinstance(first.func, ast.Attribute)
                        and first.func.attr == "format"
                    ):
                        violations.append(f"{path.relative_to(ROOT)}:{node.lineno} .format() in execute()")
        self.assertEqual(violations, [], "\n".join(violations))

    def test_env_not_tracked_and_gitignored(self) -> None:
        """Local .env credentials stay untracked and excluded by .gitignore."""
        gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        ignored_entries = {line.strip() for line in gitignore if line.strip() and not line.strip().startswith("#")}
        self.assertIn(".env", ignored_entries)
        tracked = subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines()
        self.assertNotIn(".env", tracked)

    def test_all_blueprints_and_templates_valid(self) -> None:
        """All 16 Flask blueprints are registered and all 33 Jinja2 templates parse cleanly."""
        app = create_app()
        self.assertEqual(set(app.blueprints.keys()), EXPECTED_BLUEPRINTS)
        templates = sorted((ROOT / "templates").glob("*.html"))
        self.assertEqual(len(templates), 33)
        for path in templates:
            source = path.read_text(encoding="utf-8")
            app.jinja_env.parse(source, name=path.name)


class CrudScriptRollbackTests(unittest.TestCase):
    """Live execution of all 5 teammate sql/crud/*.sql scripts with ROLLBACK verification."""

    @staticmethod
    def _counts(cursor) -> dict[str, int]:
        counts: dict[str, int] = {}
        for table in TABLES:
            cursor.execute(f"SELECT COUNT(*) FROM `{table}`")
            counts[table] = int(cursor.fetchone()[0])
        return counts

    def test_all_five_crud_scripts_execute_and_rollback_cleanly(self) -> None:
        """Each standalone CRUD demo runs cleanly and leaves every table count unchanged."""
        expected_files = [
            "emin_station_point.sql",
            "eymen_operator_review.sql",
            "mert_payment.sql",
            "tufan_user_vehicle.sql",
            "tuna_reservation_session.sql",
        ]
        crud_dir = ROOT / "sql" / "crud"
        self.assertEqual(sorted(p.name for p in crud_dir.glob("*.sql")), expected_files)

        conn = get_connection()
        try:
            cur = conn.cursor()
            try:
                before = self._counts(cur)
                for name in expected_files:
                    sql_text = (crud_dir / name).read_text(encoding="utf-8")
                    statements = iter_statements(sql_text)
                    self.assertGreaterEqual(len(statements), 2, name)
                    for stmt in statements:
                        cur.execute(stmt)
                        if cur.with_rows:
                            cur.fetchall()
                        while cur.nextset():
                            if cur.with_rows:
                                cur.fetchall()
                    after = self._counts(cur)
                    self.assertEqual(after, before, f"Row counts changed after {name}")
            finally:
                cur.close()
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
