"""Access rules and shared helpers of the analytical report pages (FR-10, FR-12).

Who sees which report, following the Milestone 2 CRUD table:
  Q-02, Q-03, Q-05, Q-06   operators and admins; an operator sees only the own company
  Q-04, Q-10              admins only (account follow-up, FR-12)
  Q-07                    everyone (public station ranking)
  Q-08                    the signed-in operator (app/operator.py)
"""

from __future__ import annotations

from functools import wraps

import mysql.connector
from flask import g, render_template

from app.auth import roles_required
from app.db import get_connection, load_statements
from app.operator_stations import load_operator


def staff_required(view):
    """Allow signed-in operators and admins, and load the operator of an operator account.

    Input: a view function.
    Output: the wrapped view. g.operator is the operator row (operator_id and
    company_name) of an operator account, None for an admin. An operator
    account without a company profile gets the operator 403 page.
    """
    @wraps(view)
    @roles_required("operator", "admin")
    def wrapped(*args, **kwargs):
        g.operator = None
        if g.current_user["role"] == "operator":
            try:
                g.operator = load_operator(g.current_user["user_id"])
            except mysql.connector.Error as exc:
                return render_template("operator_forbidden.html", error=str(exc)), 503
            if g.operator is None:
                return render_template("operator_forbidden.html", error=None), 403
        return view(*args, **kwargs)
    return wrapped


def operators() -> list[dict]:
    """List the operators for the admin filter of a report.

    Input: none.
    Output: operator_id and company_name of every operator, by name.
    """
    connection = get_connection()
    try:
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute("SELECT operator_id, company_name FROM StationOperator ORDER BY company_name")
            return cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()


def chosen_operator(text: str | None) -> int | None:
    """Decide whose rows a report shows.

    Input: the operator field of the report form (admins only).
    Output: the operator_id of a signed-in operator, whatever the form says;
    for an admin the chosen operator_id, or None for all operators.
    """
    if g.get("operator") is not None:
        return g.operator["operator_id"]
    text = (text or "").strip()
    return int(text) if text.isdigit() else None


def select_text(name: str) -> str:
    """Return the SELECT (or WITH) statement of a query file, for the "SQL" box of a page.

    Input: file name in sql/queries.
    Output: the statement text without the file header comment.
    """
    for statement in load_statements(name):
        lines = [line for line in statement.splitlines() if not line.strip().startswith("--")]
        text = "\n".join(lines).strip()
        if text.upper().startswith(("SELECT", "WITH")):
            return text
    return ""
