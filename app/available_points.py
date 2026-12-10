"""Available points route (FR-04).

GET /points/available runs the SELECT of sql/queries/q01_available_points.sql.
The form values are bound to the session variables that the file uses
(@city, @connector, @slot_start, @slot_end), so the page and Q-01 share one query.
"""

from datetime import date, datetime, time
from pathlib import Path

from flask import Blueprint, render_template, request

from app.db import get_connection
from scripts.sql_exec import iter_statements

ROOT = Path(__file__).resolve().parents[1]
Q01_SQL = ROOT / "sql" / "queries" / "q01_available_points.sql"

# Vehicle connectors offered in the form. They match chk_point_connector.
CONNECTORS = ("CCS2", "Type2", "CHAdeMO", "CCS1", "Type1", "GBT")

available_points_bp = Blueprint("available_points", __name__)


def _q01_select() -> str:
    """Load the SELECT of Q-01.

    Input: none. Reads sql/queries/q01_available_points.sql.
    Output: the only SELECT statement of the file. The SET lines with sample
    values are skipped, because the route sets the same variables from the form.
    """
    statements = [
        statement
        for statement in iter_statements(Q01_SQL.read_text(encoding="utf-8"))
        if statement.lstrip().upper().startswith("SELECT")
    ]
    if len(statements) != 1:
        raise RuntimeError("q01_available_points.sql must contain one SELECT")
    return statements[0]


def _read_slot(day_text: str, start_text: str, end_text: str) -> tuple[datetime, datetime]:
    """Build the time slot from the form fields.

    Input: day as 2026-12-28, start and end as 12:00 and 13:00.
    Output: (slot_start, slot_end) on the same day.
    Raises ValueError with a Turkish message when a field is missing or wrong.
    """
    try:
        day = date.fromisoformat(day_text)
        start = time.fromisoformat(start_text)
        end = time.fromisoformat(end_text)
    except ValueError:
        raise ValueError("Tarih ve iki saati de seç.") from None
    if end <= start:
        raise ValueError("Bitiş saati başlangıç saatinden sonra olmalı.")
    return datetime.combine(day, start), datetime.combine(day, end)


@available_points_bp.get("/points/available")
def available_points():
    """Show operational points that are free for the whole time slot.

    Input: query parameters city, connector, day, start and end. Before the
    form is sent the page shows only the form.
    Output: rendered page with the Q-01 rows, a form message, or a database error.
    """
    form = {
        "city": request.args.get("city", "").strip(),
        "connector": request.args.get("connector", "CCS2"),
        "day": request.args.get("day", date.today().isoformat()),
        "start": request.args.get("start", "12:00"),
        "end": request.args.get("end", "13:00"),
    }
    submitted = "day" in request.args
    slot = None
    message = None
    if submitted:
        # Check the form in Python first, so a bad value never reaches MySQL.
        if not form["city"]:
            message = "Şehir seç."
        elif form["connector"] not in CONNECTORS:
            message = "Listeden bir soket türü seç."
        else:
            try:
                slot = _read_slot(form["day"], form["start"], form["end"])
            except ValueError as exc:
                message = str(exc)

    rows = []
    cities = []
    error = None
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            # Cities with an active station. Input: none. Output: city names.
            cursor.execute(
                "SELECT DISTINCT city FROM ChargingStation "
                "WHERE status = 'active' ORDER BY city"
            )
            cities = [row["city"] for row in cursor.fetchall()]
            if slot is not None:
                # Same variables as the SET lines of Q-01, filled from the form.
                cursor.execute(
                    "SET @city = %s, @connector = %s, @slot_start = %s, @slot_end = %s",
                    (
                        form["city"],
                        form["connector"],
                        slot[0].strftime("%Y-%m-%d %H:%M:%S"),
                        slot[1].strftime("%Y-%m-%d %H:%M:%S"),
                    ),
                )
                cursor.execute(_q01_select())
                rows = cursor.fetchall()
        finally:
            cursor.close()
    except Exception as exc:
        error = str(exc)
    finally:
        if connection is not None:
            connection.close()

    slot_label = None
    if slot is not None:
        slot_label = f"{slot[0]:%d.%m.%Y %H:%M}–{slot[1]:%H:%M}"

    return render_template(
        "available_points.html",
        rows=rows,
        cities=cities,
        connectors=CONNECTORS,
        form=form,
        submitted=submitted,
        slot_label=slot_label,
        message=message,
        error=error,
    )
