"""Station search route (FR-03).

GET /stations/search filters stations by city, district and a keyword.
The keyword is matched with the FULLTEXT index on name and address.
The SQL lives in sql/queries/flask_search_stations.sql.
"""

import re
from pathlib import Path

from flask import Blueprint, render_template, request

from app.db import get_connection
from scripts.sql_exec import iter_statements

ROOT = Path(__file__).resolve().parents[1]
SEARCH_SQL = ROOT / "sql" / "queries" / "flask_search_stations.sql"

station_search_bp = Blueprint("station_search", __name__)


def _search_sql() -> str:
    """Load the search query.

    Input: none. Reads sql/queries/flask_search_stations.sql.
    Output: the SELECT text without a trailing semicolon.
    """
    statements = iter_statements(SEARCH_SQL.read_text(encoding="utf-8"))
    if len(statements) != 1:
        raise RuntimeError("flask_search_stations.sql must contain one statement")
    return statements[0]


def _boolean_terms(keyword: str) -> str | None:
    """Turn the typed keyword into a FULLTEXT BOOLEAN MODE string.

    Input: free text from the search box, for example 'kadı rıhtım'.
    Output: '+kadı* +rıhtım*', or None when the text has no word.
    + makes every word required. * also matches longer words, so 'kadı' finds 'Kadıköy'.
    Only letters and digits are kept, so typed operators cannot change the search.
    """
    words = re.findall(r"\w+", keyword)
    if not words:
        return None
    return " ".join(f"+{word}*" for word in words)


@station_search_bp.get("/stations/search")
def search_stations():
    """Search stations by city, district and keyword.

    Input: optional query parameters city, district and q.
    Output: rendered search page, or the same page with a database error.
    """
    city = request.args.get("city", "").strip() or None
    district = request.args.get("district", "").strip() or None
    keyword = request.args.get("q", "").strip()
    terms = _boolean_terms(keyword)
    rows = []
    cities = []
    districts = []
    error = None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            # Cities for the first filter. Input: none. Output: city names.
            cursor.execute(
                "SELECT DISTINCT city FROM ChargingStation "
                "WHERE status <> 'closed' ORDER BY city"
            )
            cities = [row["city"] for row in cursor.fetchall()]
            # Districts of the chosen city, or all districts when no city is chosen.
            cursor.execute(
                "SELECT DISTINCT district FROM ChargingStation "
                "WHERE status <> 'closed' AND (%s IS NULL OR city = %s) "
                "ORDER BY district",
                (city, city),
            )
            districts = [row["district"] for row in cursor.fetchall()]
            # Each filter value is sent twice: once for IS NULL, once for the comparison.
            cursor.execute(
                _search_sql(),
                (city, city, district, district, terms, terms),
            )
            rows = cursor.fetchall()
        finally:
            cursor.close()
    except Exception as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()

    return render_template(
        "station_search.html",
        rows=rows,
        cities=cities,
        districts=districts,
        city=city or "",
        district=district or "",
        q=keyword,
        error=error,
    )
