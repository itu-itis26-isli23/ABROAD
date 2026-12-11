"""Focused tests for operator analytics and review ownership."""

import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

from app.auth import auth_bp
from app.operator import operator_bp
from app.reviews import reviews_bp

ROOT = Path(__file__).resolve().parents[1]


class FakeCursor:
    def __init__(self, *, user=None, operator=None, rows=None, owns_review=True):
        self.user = user
        self.operator = operator
        self.rows = rows or []
        self.owns_review = owns_review
        self.calls = []
        self.statement = ""
        self.rowcount = 0

    def execute(self, statement, params=None):
        self.statement = statement
        self.calls.append((statement, params))
        if statement.startswith("DELETE FROM Review"):
            self.rowcount = 1

    def fetchone(self):
        if "FROM StationOperator" in self.statement and "WHERE user_id" in self.statement:
            return self.operator
        if "SELECT review_id" in self.statement:
            return {"review_id": 88} if self.owns_review else None
        return self.user

    def fetchall(self):
        if "WHERE so.operator_id = %s" in self.statement:
            return self.rows
        return []

    def close(self):
        pass


class FakeConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor

    def cursor(self, **kwargs):
        return self.fake_cursor

    def commit(self):
        pass

    def rollback(self):
        pass

    def is_connected(self):
        return True

    def close(self):
        pass


class OperatorReviewFeatureTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(ROOT / "templates"))
        self.app.config.update(TESTING=True, SECRET_KEY="test-secret")
        self.app.register_blueprint(auth_bp)
        self.app.register_blueprint(operator_bp)
        self.app.register_blueprint(reviews_bp)

    @staticmethod
    def signed_in_user_cursor():
        return FakeCursor(
            user={
                "user_id": 7,
                "first_name": "Test",
                "last_name": "Operator",
                "email": "operator@example.test",
                "role": "operator",
                "is_active": True,
            }
        )

    @staticmethod
    def signed_in_driver_cursor():
        # Reviews are written by drivers (role 'user') only.
        return FakeCursor(
            user={
                "user_id": 7,
                "first_name": "Test",
                "last_name": "Driver",
                "email": "driver@example.test",
                "role": "user",
                "is_active": True,
            }
        )

    def test_operator_dashboard_is_scoped_to_signed_in_operator(self):
        auth_cursor = self.signed_in_user_cursor()
        operator_cursor = FakeCursor(
            operator={"operator_id": 12, "company_name": "Test Enerji"}
        )
        dashboard_cursor = FakeCursor(
            rows=[{
                "station_id": 3,
                "station_name": "Test station",
                "session_count": 2,
                "total_kwh": 18,
                "avg_rating": 4.5,
            }]
        )

        with (
            patch("app.auth.get_connection", return_value=FakeConnection(auth_cursor)),
            patch(
                "app.operator_stations.get_connection",
                return_value=FakeConnection(operator_cursor),
            ),
            patch(
                "app.operator.get_connection",
                return_value=FakeConnection(dashboard_cursor),
            ),
            self.app.test_client() as client,
        ):
            with client.session_transaction() as state:
                state["auth_user_id"] = 7
            response = client.get("/operator/dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Test station", response.data)
        query, params = dashboard_cursor.calls[-1]
        self.assertIn("WHERE so.operator_id = %s", query)
        self.assertEqual(params, (12,))

    def test_user_cannot_edit_another_users_review(self):
        auth_cursor = self.signed_in_driver_cursor()
        review_cursor = FakeCursor(owns_review=False)

        with (
            patch("app.auth.get_connection", return_value=FakeConnection(auth_cursor)),
            patch(
                "app.reviews.get_connection",
                return_value=FakeConnection(review_cursor),
            ),
            self.app.test_client() as client,
        ):
            with client.session_transaction() as state:
                state["auth_user_id"] = 7
            response = client.post(
                "/reviews",
                data={"review_id": "88", "rating": "5", "comment": "forbidden"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("bu yorumu düzenleme yetkiniz yok".encode(), response.data)
        self.assertFalse(any("UPDATE Review" in sql for sql, _ in review_cursor.calls))


if __name__ == "__main__":
    unittest.main()
