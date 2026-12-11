"""Report routes for Q-03 and Q-04.

GET /reports/peak-hours runs sql/queries/q03_peak_hours.sql.
GET /reports/cancel-rate runs sql/queries/q04_cancel_rate.sql.
The pages run the files as they are, so the page and the query stay the same.
"""

from flask import Blueprint, render_template

from app.db import get_connection
from app.reservations import load_statements

reports_bp = Blueprint("reports", __name__)


def _first_code_line(statement: str) -> str:
    """Return the first line of a statement that is not a comment.

    Input: one statement from load_statements. The file header comment is
    still attached to the first statement.
    Output: that line without leading spaces, or an empty string.
    """
    for line in statement.splitlines():
        line = line.strip()
        if line and not line.startswith("--"):
            return line
    return ""


def run_query_file(name: str) -> tuple[list[dict], str | None]:
    """Run the one SELECT of a query file.

    Input: file name in sql/queries, for example q03_peak_hours.sql.
    Output: (rows, error). rows are dictionaries. error is None on success.
    """
    statements = [
        statement
        for statement in load_statements(name)
        if _first_code_line(statement).upper().startswith(("SELECT", "WITH"))
    ]
    if len(statements) != 1:
        raise RuntimeError(f"{name} must contain one SELECT")
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(statements[0])
            return cursor.fetchall(), None
        finally:
            cursor.close()
    except Exception as exc:
        return [], str(exc)
    finally:
        if connection is not None:
            connection.close()


@reports_bp.get("/reports/peak-hours")
def peak_hours():
    """Show the three busiest start hours of each station (Q-03).

    Input: none.
    Output: rendered page grouped by station, or the page with a database error.
    """
    rows, error = run_query_file("q03_peak_hours.sql")
    stations: dict[int, dict] = {}
    for row in rows:
        station = stations.setdefault(
            row["station_id"], {"name": row["station_name"], "hours": []}
        )
        station["hours"].append(row)
    return render_template(
        "report_peak_hours.html", stations=list(stations.values()), error=error
    )


@reports_bp.get("/reports/cancel-rate")
def cancel_rate():
    """Show drivers who cancel or miss more than 30 percent of bookings (Q-04).

    Input: none.
    Output: rendered page, or the page with a database error.
    """
    rows, error = run_query_file("q04_cancel_rate.sql")
    return render_template("report_cancel_rate.html", rows=rows, error=error)


@reports_bp.get("/reports/top-stations")
def top_stations():
    """Show the top five stations by city with at least five reviews (Q-07)."""
    rows, error = run_query_file("q07_top_stations.sql")
    return render_template("report_top_stations.html", rows=rows, error=error)
