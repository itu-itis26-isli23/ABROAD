"""Payment analytics routes: Q-05 and Q-06 (FR-07, FR-08, FR-10).

GET /reports/monthly-revenue  runs sql/queries/q05_monthly_revenue.sql
GET /reports/payment-share    runs sql/queries/q06_payment_share.sql

The page runs the SELECT of the same file that is run in the mysql client,
so the web page and the query file always show the same result.
"""

from decimal import Decimal
from pathlib import Path

from flask import Blueprint, render_template

from app.db import get_connection
from scripts.sql_exec import iter_statements

ROOT = Path(__file__).resolve().parents[1]
Q05_SQL = ROOT / "sql" / "queries" / "q05_monthly_revenue.sql"
Q06_SQL = ROOT / "sql" / "queries" / "q06_payment_share.sql"

payment_reports_bp = Blueprint("payment_reports", __name__)


def _select_of(path: Path) -> str:
    """Load the only SELECT of a query file.

    Input: path of a sql/queries file.
    Output: the SELECT text. The SET NAMES line is skipped; app.db sets it.
    """
    statements = [
        statement
        for statement in iter_statements(path.read_text(encoding="utf-8"))
        if statement.lstrip().upper().startswith("SELECT")
    ]
    if len(statements) != 1:
        raise RuntimeError(f"{path.name} must contain one SELECT")
    return statements[0]


def _rows(path: Path) -> tuple[list[dict], str | None]:
    """Run the SELECT of a query file.

    Input: path of a sql/queries file.
    Output: (rows, error text or None).
    """
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(_select_of(path))
            return cursor.fetchall(), None
        finally:
            cursor.close()
    except Exception as exc:
        return [], str(exc)
    finally:
        if connection is not None:
            connection.close()


@payment_reports_bp.get("/reports/monthly-revenue")
def monthly_revenue():
    """Q-05: completed revenue per operator and month.

    Input: none.
    Output: rendered payment_reports.html with the Q-05 rows and their total.
    """
    rows, error = _rows(Q05_SQL)
    total = sum((row["revenue_try"] for row in rows), Decimal("0"))
    return render_template(
        "payment_reports.html", report="q05", rows=rows, total=total, error=error,
        sql=_select_of(Q05_SQL),
    )


@payment_reports_bp.get("/reports/payment-share")
def payment_share():
    """Q-06: share of completed payments per method type.

    Input: none.
    Output: rendered payment_reports.html with the Q-06 rows and their totals.
    """
    rows, error = _rows(Q06_SQL)
    total = sum((row["revenue_try"] for row in rows), Decimal("0"))
    return render_template(
        "payment_reports.html", report="q06", rows=rows, total=total, error=error,
        sql=_select_of(Q06_SQL),
    )
