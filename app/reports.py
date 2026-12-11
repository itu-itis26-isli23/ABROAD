"""Report routes for Q-03, Q-04 and Q-07.

GET /reports/peak-hours runs sql/queries/q03_peak_hours.sql (operators and admins).
GET /reports/cancel-rate runs sql/queries/q04_cancel_rate.sql (admins).
GET /reports/top-stations runs sql/queries/q07_top_stations.sql (everyone).
The pages run the files as they are, so the page and the query stay the same.
"""

from flask import Blueprint, g, render_template, request

from app.auth import admin_required
from app.db import get_connection, load_statements
from app.report_access import chosen_operator, operators, select_text, staff_required
from app.reservations import read_int

# Stations shown on one page of Q-03.
PEAK_PAGE_SIZE = 25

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


def station_ids_of(operator_id: int) -> set[int]:
    """Find the stations of one operator, to keep only its rows of a report.

    Input: operator_id.
    Output: set of station_id values.
    """
    connection = get_connection()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute("SELECT station_id FROM ChargingStation WHERE operator_id = %s", (operator_id,))
            return {station_id for (station_id,) in cursor.fetchall()}
        finally:
            cursor.close()
    finally:
        connection.close()


@reports_bp.get("/reports/peak-hours")
@staff_required
def peak_hours():
    """Show the three busiest start hours of each station (Q-03).

    Input: optional query parameters operator (admins only; an operator always
    sees the own stations) and page.
    Output: rendered page grouped by station, 25 stations a page, or the page
    with a database error.
    """
    operator_id = chosen_operator(request.args.get("operator"))
    page = read_int(request.args.get("page")) or 1
    rows, error = run_query_file("q03_peak_hours.sql")
    owned = station_ids_of(operator_id) if operator_id is not None and not error else None
    stations: dict[int, dict] = {}
    for row in rows:
        if owned is not None and row["station_id"] not in owned:
            continue
        station = stations.setdefault(
            row["station_id"], {"name": row["station_name"], "hours": []}
        )
        station["hours"].append(row)
    listed = list(stations.values())
    pages = max(1, -(-len(listed) // PEAK_PAGE_SIZE))
    return render_template(
        "report_peak_hours.html",
        stations=listed[(page - 1) * PEAK_PAGE_SIZE: page * PEAK_PAGE_SIZE],
        station_count=len(listed),
        page=page,
        pages=pages,
        operators=operators() if g.operator is None and not error else [],
        operator_id=operator_id,
        sql=select_text("q03_peak_hours.sql"),
        sql_file="sql/queries/q03_peak_hours.sql",
        error=error,
    )


@reports_bp.get("/reports/cancel-rate")
@admin_required
def cancel_rate():
    """Show drivers who cancel or miss more than 30 percent of bookings (Q-04).

    Input: none. Admins only, because the list names drivers (FR-12).
    Output: rendered page, or the page with a database error.
    """
    rows, error = run_query_file("q04_cancel_rate.sql")
    return render_template(
        "report_cancel_rate.html", rows=rows, error=error,
        sql=select_text("q04_cancel_rate.sql"), sql_file="sql/queries/q04_cancel_rate.sql",
    )


@reports_bp.get("/reports/top-stations")
def top_stations():
    """Show the top five stations by city with at least five reviews (Q-07).

    Input: none. The ranking is public.
    Output: rendered page, or the page with a database error.
    """
    rows, error = run_query_file("q07_top_stations.sql")
    return render_template(
        "report_top_stations.html", rows=rows, error=error,
        sql=select_text("q07_top_stations.sql"), sql_file="sql/queries/q07_top_stations.sql",
    )
