"""Flask application for the ABROAD charging-station demo.

The package builds the app, registers the station routes, and leaves SQL in
the sql/queries directory. No ORM is used.
"""

import sys
from pathlib import Path

from flask import Flask, request, url_for

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.sql_exec import load_env


def create_app() -> Flask:
    """Build the Flask app.

    Input: none. Reads FLASK_SECRET_KEY from the root .env file.
    Output: a Flask instance with the station blueprints registered.
    """
    settings = load_env(ROOT / ".env")
    app = Flask(__name__, template_folder=str(ROOT / "templates"))
    # load_env returns KEY=VALUE strings. A missing key keeps the local demo key.
    app.config["SECRET_KEY"] = settings.get("FLASK_SECRET_KEY", "dev-change-me")
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    from app.admin import admin_bp
    from app.auth import auth_bp
    from app.available_points import available_points_bp
    from app.payment_reports import payment_reports_bp
    from app.payments import payments_bp
    from app.profile import profile_bp
    from app.charging_sessions import charging_sessions_bp
    from app.operator_stations import operator_stations_bp
    from app.operator import operator_bp
    from app.reviews import reviews_bp
    from app.reports import reports_bp
    from app.reservations import reservations_bp
    from app.station_search import station_search_bp
    from app.stations import stations_bp
    from app.utilization import utilization_bp
    from app.vehicles import vehicles_bp

    # Register the routes. Each blueprint reads its raw SQL from disk.
    app.register_blueprint(stations_bp)
    app.register_blueprint(station_search_bp)
    app.register_blueprint(available_points_bp)
    app.register_blueprint(payments_bp)
    app.register_blueprint(payment_reports_bp)
    app.register_blueprint(utilization_bp)
    app.register_blueprint(reservations_bp)
    app.register_blueprint(charging_sessions_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(vehicles_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(operator_stations_bp)
    app.register_blueprint(operator_bp)
    app.register_blueprint(reviews_bp)

    @app.get("/favicon.ico")
    def favicon():
        """Answer the browser's default icon request; base.html carries the icon inline.

        Input: none.
        Output: empty HTTP 204 response, so no 404 appears in the console.
        """
        return "", 204

    @app.template_global()
    def page_url(page: int) -> str:
        """Build the URL of the current page with another page number.

        Input: the page number.
        Output: the same path with the other query parameters kept.
        """
        args = request.args.to_dict()
        args["page"] = page
        return url_for(request.endpoint, **(request.view_args or {}), **args)

    @app.template_global()
    def page_window(page: int, pages: int, around: int = 2) -> list[int | None]:
        """Choose the page links to show: the first, the last and a few around the current one.

        Input: current page, number of pages, links on each side of the current page.
        Output: page numbers in order; None marks a gap shown as an ellipsis.
        """
        shown = sorted({1, pages, *range(max(1, page - around), min(pages, page + around) + 1)})
        window: list[int | None] = []
        for number in shown:
            if window and number - window[-1] > 1:
                window.append(None)
            window.append(number)
        return window

    return app
