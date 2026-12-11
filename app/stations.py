"""Station list route.

GET /stations runs parameterized raw SQL from one file: a page of stations
and their count. The SQL file is the meeting requirement for a query
executed through Flask.
"""

from pathlib import Path

from flask import Blueprint, render_template, request

from app.db import get_connection
from app.reservations import read_int
from scripts.sql_exec import iter_statements

ROOT = Path(__file__).resolve().parents[1]
STATION_SQL = ROOT / "sql" / "queries" / "flask_list_stations.sql"

# Stations shown on one page.
PAGE_SIZE = 25

stations_bp = Blueprint("stations", __name__)


def _station_sql() -> tuple[str, str]:
    """Load the station queries.

    Input: none. Reads sql/queries/flask_list_stations.sql.
    Output: (page query, count query) without trailing semicolons.
    """
    statements = iter_statements(STATION_SQL.read_text(encoding="utf-8"))
    if len(statements) != 2:
        raise RuntimeError("flask_list_stations.sql must contain two statements")
    return statements[0], statements[1]


@stations_bp.get("/")
@stations_bp.get("/stations")
def list_stations():
    """Show one page of active stations, optionally filtered by city.

    Input: optional query parameters city and page.
    Output: rendered stations page, or the same page with a database error.
    """
    city = request.args.get("city", "").strip() or None
    page = read_int(request.args.get("page")) or 1
    rows = []
    cities = []
    total = 0
    error = None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            # Distinct cities for the filter. Input: none. Output: city names.
            cursor.execute(
                "SELECT DISTINCT city FROM ChargingStation "
                "WHERE status = 'active' ORDER BY city"
            )
            cities = [row["city"] for row in cursor.fetchall()]
            # Station list. Both city placeholders receive the same value.
            list_sql, count_sql = _station_sql()
            cursor.execute(count_sql, (city, city))
            total = cursor.fetchone()["total"]
            cursor.execute(list_sql, (city, city, PAGE_SIZE, (page - 1) * PAGE_SIZE))
            rows = cursor.fetchall()
        finally:
            cursor.close()
    except Exception as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()

    return render_template(
        "stations.html",
        rows=rows,
        cities=cities,
        city=city or "",
        page=page,
        pages=max(1, -(-total // PAGE_SIZE)),
        total=total,
        error=error,
    )
