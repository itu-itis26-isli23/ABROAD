"""Make an upcoming booking for the route tests.

The sample data has upcoming bookings only until 25 Dec 2026. Tests that need
one make their own through sp_create_reservation, 30 days after today, so they
run the same on any day. The test classes rebuild the database afterwards.
Owner: Muhammed Emin Adıyaman.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from app.db import get_connection

POINT_SQL = """
SELECT s.station_id, p.point_id, p.connector_type
FROM ChargingStation AS s
JOIN ChargingPoint AS p ON p.station_id = s.station_id
WHERE s.status = 'active'
  AND p.status = 'operational'
  AND s.open_time <= '10:00:00'
  AND s.close_time >= '12:00:00'
  AND NOT EXISTS (
    SELECT 1 FROM Reservation AS r
    WHERE r.point_id = p.point_id
      AND r.status IN ('confirmed', 'in_progress')
      AND r.start_time < %s AND r.end_time > %s
  )
  AND ({where})
ORDER BY s.station_id, p.point_no
LIMIT 1
"""

VEHICLE_SQL = """
SELECT v.user_id, v.vehicle_id
FROM Vehicle AS v
JOIN `User` AS u ON u.user_id = v.user_id
WHERE u.role = 'user'
  AND u.is_active = 1
  AND v.user_id <> %s
  AND (v.connector_type = %s
       OR (%s = 'Type2' AND v.connector_type = 'CCS2')
       OR (%s = 'Type1' AND v.connector_type = 'CCS1'))
  AND NOT EXISTS (
    SELECT 1 FROM Reservation AS r
    WHERE r.vehicle_id = v.vehicle_id
      AND r.status IN ('confirmed', 'in_progress')
      AND r.start_time < %s AND r.end_time > %s
  )
ORDER BY v.vehicle_id
LIMIT 1
"""


def book_free_hour(where: str = "1 = 1", params: tuple = (), skip_user: int = 0):
    """Book 10:00-11:00 on the day 30 days from today.

    Input: an extra SQL condition on s (ChargingStation) and p (ChargingPoint)
    with its parameters, and a user_id whose vehicles are not used.
    Output: dict with reservation_id, user_id, station_id, point_id and day
    (YYYY-MM-DD), or None when no station, point and vehicle fit.
    """
    day = date.today() + timedelta(days=30)
    start = datetime.combine(day, time(10, 0))
    end = datetime.combine(day, time(11, 0))
    connection = get_connection()
    try:
        cursor = connection.cursor()
        cursor.execute(POINT_SQL.format(where=where), (end, start) + params)
        point = cursor.fetchone()
        if point is None:
            return None
        station_id, point_id, connector = point
        cursor.execute(VEHICLE_SQL, (skip_user, connector, connector, connector, end, start))
        vehicle = cursor.fetchone()
        if vehicle is None:
            return None
        user_id, vehicle_id = vehicle
        # autocommit is off, so the SELECTs above already opened the transaction.
        cursor.execute("CALL sp_create_reservation(%s, %s, %s, %s, %s)", (user_id, vehicle_id, point_id, start, end))
        connection.commit()
        cursor.execute(
            "SELECT reservation_id FROM Reservation WHERE point_id = %s AND start_time = %s AND status = 'confirmed'",
            (point_id, start),
        )
        reservation_id = cursor.fetchone()[0]
        cursor.close()
    finally:
        connection.close()
    return {
        "reservation_id": reservation_id,
        "user_id": user_id,
        "station_id": station_id,
        "point_id": point_id,
        "day": day.isoformat(),
    }
