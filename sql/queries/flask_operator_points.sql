-- Point management statements used by app/operator_stations.py (FR-11). Run in this order:
-- 1. load one station of the operator, 2. list its points with upcoming bookings,
-- 3. lock all points of the station, 4. add a point, 5. update price and status
-- of a point, 6. delete a point, 7. update the station status,
-- 8. count upcoming active bookings of the station or of one point.
-- Statements 1, 2, 3 and 7 match operator_id, so an operator cannot open or
-- change another operator's station by typing its id into the URL.
-- Statement 3 locks the points with FOR UPDATE before 4, 5 and 6 run, so two
-- deletes at the same moment cannot both pass the "keep at least one point" check.
-- Statement 6 fails with error 1451 when a reservation references the point
-- (fk_res_point ON DELETE RESTRICT). Such a point is set to out_of_service instead.
-- Owner: Muhammed Emin Adıyaman.

SELECT station_id, name, address, city, district, open_time, close_time, status
FROM ChargingStation
WHERE station_id = %s AND operator_id = %s;

SELECT p.point_id, p.point_no, p.connector_type, p.power_kw, p.price_per_kwh, p.status,
       (SELECT COUNT(*)
        FROM Reservation AS r
        WHERE r.point_id = p.point_id
          AND r.status IN ('confirmed', 'in_progress')
          AND r.end_time > NOW()) AS upcoming
FROM ChargingPoint AS p
JOIN ChargingStation AS s ON s.station_id = p.station_id
WHERE p.station_id = %s AND s.operator_id = %s
ORDER BY p.point_no;

SELECT p.point_id, p.point_no
FROM ChargingPoint AS p
JOIN ChargingStation AS s ON s.station_id = p.station_id
WHERE p.station_id = %s AND s.operator_id = %s
FOR UPDATE;

INSERT INTO ChargingPoint (station_id, point_no, connector_type, power_kw, price_per_kwh, status)
VALUES (%s, %s, %s, %s, %s, 'operational');

UPDATE ChargingPoint
SET price_per_kwh = %s, status = %s
WHERE point_id = %s AND station_id = %s;

DELETE FROM ChargingPoint
WHERE point_id = %s AND station_id = %s;

UPDATE ChargingStation
SET status = %s
WHERE station_id = %s AND operator_id = %s;

SELECT COUNT(*) AS upcoming
FROM Reservation AS r
JOIN ChargingPoint AS p ON p.point_id = r.point_id
WHERE p.station_id = %s
  AND (%s IS NULL OR r.point_id = %s)
  AND r.status IN ('confirmed', 'in_progress')
  AND r.end_time > NOW();
