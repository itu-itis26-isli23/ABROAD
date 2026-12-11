"""Station utilization report route (FR-10).

GET /reports/utilization runs the SELECT of sql/queries/q02_utilization.sql.
The form sets @days and @operator_id, the variables that the file uses,
so the report page and Q-02 share one query.
Operators and admins only. An operator always sees the own stations; an admin
may choose one operator or all of them.
"""

from pathlib import Path

from flask import Blueprint, g, render_template, request

from app.db import get_connection
from app.report_access import chosen_operator, select_text, staff_required
from scripts.sql_exec import iter_statements

ROOT = Path(__file__).resolve().parents[1]
Q02_SQL = ROOT / "sql" / "queries" / "q02_utilization.sql"

# Report periods offered in the form, in days. 30 is the Q-02 default.
PERIODS = (7, 30, 90, 365)

utilization_bp = Blueprint("utilization", __name__)


def _q02_select() -> str:
    """Load the SELECT of Q-02.

    Input: none. Reads sql/queries/q02_utilization.sql.
    Output: the only SELECT statement of the file. The SET lines with default
    values are skipped, because the route sets the same variables from the form.
    """
    statements = [
        statement
        for statement in iter_statements(Q02_SQL.read_text(encoding="utf-8"))
        if statement.lstrip().upper().startswith("SELECT")
    ]
    if len(statements) != 1:
        raise RuntimeError("q02_utilization.sql must contain one SELECT")
    return statements[0]


@utilization_bp.get("/reports/utilization")
@staff_required
def utilization_report():
    """Show the utilization of active stations for one period.

    Input: optional query parameters operator (operator_id, empty for all;
    admins only, an operator always gets the own operator_id) and days (one
    of PERIODS, 30 by default).
    Output: rendered report with the Q-02 rows and a total line, a form
    message, or a database error.
    """
    days_text = request.args.get("days", "30")
    operator_text = request.args.get("operator", "").strip()
    message = None
    days = 30
    # Check the form in Python first, so a bad value never reaches MySQL.
    if days_text.isdigit() and int(days_text) in PERIODS:
        days = int(days_text)
    else:
        message = "Listeden bir dönem seç."
    operator_id = chosen_operator(operator_text)
    if g.operator is None and operator_text and operator_id is None:
        message = "Listeden bir operatör seç."

    rows = []
    operators = []
    error = None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            # Operators for the filter. Input: none. Output: id and company name.
            cursor.execute(
                "SELECT operator_id, company_name FROM StationOperator "
                "ORDER BY company_name"
            )
            operators = cursor.fetchall()
            if message is None:
                # Same variables as the SET lines of Q-02, filled from the form.
                cursor.execute(
                    "SET @days = %s, @operator_id = %s",
                    (days, operator_id),
                )
                cursor.execute(_q02_select())
                rows = cursor.fetchall()
        finally:
            cursor.close()
    except Exception as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()

    # Total line: all used minutes over all available minutes of the listed stations.
    total_used = sum(row["used_minutes"] for row in rows)
    total_available = sum(row["available_minutes"] for row in rows)
    total_pct = round(100 * total_used / total_available, 2) if total_available else None
    operator_name = next(
        (op["company_name"] for op in operators if op["operator_id"] == operator_id),
        "Tüm operatörler" if operator_id is None else "Bilinmeyen operatör",
    )

    return render_template(
        "utilization.html",
        rows=rows,
        operators=operators if g.operator is None else [],
        periods=PERIODS,
        days=days,
        operator_id=operator_id,
        operator_name=operator_name,
        total_used=total_used,
        total_available=total_available,
        total_pct=total_pct,
        message=message,
        error=error,
        sql=select_text("q02_utilization.sql"),
        sql_file="sql/queries/q02_utilization.sql",
    )
