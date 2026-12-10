-- Reservation list for the Flask /reservations page.
-- Owner: Tuna Yıldız.
-- Placeholders in order: user_id, user_id. NULL lists every driver.
-- The LEFT JOIN adds the charging session when one exists. can_cancel uses the
-- database clock, the same one the cancel query checks.

SELECT r.reservation_id, r.user_id,
       CONCAT(u.first_name, ' ', u.last_name) AS user_name,
       v.plate, s.name AS station_name, p.point_no,
       r.start_time, r.end_time, r.status, r.created_at,
       r.start_time > NOW() AS can_cancel,
       cs.session_id, cs.status AS session_status, cs.energy_kwh, cs.cost
FROM Reservation AS r
JOIN `User` AS u ON u.user_id = r.user_id
JOIN Vehicle AS v ON v.vehicle_id = r.vehicle_id
JOIN ChargingPoint AS p ON p.point_id = r.point_id
JOIN ChargingStation AS s ON s.station_id = p.station_id
LEFT JOIN ChargingSession AS cs ON cs.reservation_id = r.reservation_id
WHERE (%s IS NULL OR r.user_id = %s)
ORDER BY r.start_time DESC, r.reservation_id DESC
LIMIT 100;
