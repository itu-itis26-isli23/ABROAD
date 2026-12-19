"""Create the ABROAD database, load the schema, routines, seed_large data and events.

Reads connection settings from .env in the repository root. The script drops
the ten project tables and recreates them. It does not touch other databases.
Loads the public-data dataset in sql/seed_large.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.sql_exec import load_env, load_sql_file


def connect(settings: dict[str, str]):
    """Open a MySQL connection without selecting the application database.

    Input: settings from .env. MYSQL_HOST, MYSQL_PORT, MYSQL_USER, MYSQL_PASSWORD.
    Output: a mysql.connector connection. The caller closes it.
    """
    import mysql.connector

    return mysql.connector.connect(
        host=settings.get("MYSQL_HOST", "localhost"),
        port=int(settings.get("MYSQL_PORT", "3306")),
        user=settings["MYSQL_USER"],
        password=settings.get("MYSQL_PASSWORD", ""),
        autocommit=True,
    )


def drop_events(connection, database: str) -> None:
    """Drop the events of the database before its tables are rebuilt.

    Input: connection and database name.
    Output: none. An old event that fires between the reservation and session
    files of the seed would mark rows no_show by mistake.
    """
    cursor = connection.cursor()
    try:
        cursor.execute(
            "SELECT event_name FROM information_schema.events WHERE event_schema = %s",
            (database,),
        )
        for (name,) in cursor.fetchall():
            cursor.execute(f"DROP EVENT IF EXISTS `{name}`")
    finally:
        cursor.close()


def enable_event_scheduler(connection) -> None:
    """Make sure the server runs scheduled events.

    Input: connection.
    Output: none. MySQL 8 starts with event_scheduler = ON. When it is off and
    the account may not change it, the load goes on and a note is printed.
    """
    import mysql.connector

    cursor = connection.cursor()
    try:
        cursor.execute("SELECT @@GLOBAL.event_scheduler")
        (state,) = cursor.fetchone()
        if str(state).upper() in ("ON", "1"):
            return
        try:
            cursor.execute("SET GLOBAL event_scheduler = ON")
        except mysql.connector.Error as exc:
            print(f"Note: event_scheduler is {state}, the no_show event will not run: {exc}")
    finally:
        cursor.close()


def main() -> None:
    """Rebuild the abroad database from the SQL files.

    Input: none. Uses .env and loads sql/seed_large.
    Output: none. Prints the table count and load time when the load finishes.
    """
    started = time.perf_counter()
    settings = load_env(ROOT / ".env")
    database = settings.get("MYSQL_DATABASE", "abroad")
    connection = connect(settings)
    try:
        cursor = connection.cursor()
        # Session clock is Turkey time so TIMESTAMP seed values stay on the meeting dates.
        cursor.execute("SET NAMES utf8mb4 COLLATE utf8mb4_turkish_ci")
        cursor.execute("SET time_zone = '+03:00'")
        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS `{database}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_turkish_ci"
        )
        cursor.execute(f"USE `{database}`")
        cursor.close()

        drop_events(connection, database)

        sql_root = ROOT / "sql"
        for path in sorted((sql_root / "schema").glob("*.sql")):
            load_sql_file(connection, path)
        for path in sorted((sql_root / "procedures").glob("*.sql")):
            load_sql_file(connection, path, routine=True)
        for path in sorted((sql_root / "triggers").glob("*.sql")):
            load_sql_file(connection, path, routine=True)
        for path in sorted((sql_root / "seed_large").glob("*.sql")):
            load_sql_file(connection, path)
        # Events come last, so none of them fires on half-loaded data.
        enable_event_scheduler(connection)
        for path in sorted((sql_root / "events").glob("*.sql")):
            load_sql_file(connection, path, routine=True)

        cursor = connection.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = %s",
            (database,),
        )
        (count,) = cursor.fetchone()
        cursor.close()
    finally:
        connection.close()
    print(f"Loaded database {database} with {count} tables "
          f"({time.perf_counter() - started:.1f} s).")


if __name__ == "__main__":
    main()
