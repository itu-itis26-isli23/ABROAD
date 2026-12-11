-- Reservation list for the Flask /reservations page.
-- Owner: Tuna Yıldız.
-- Statement 1: one page of the signed-in driver's bookings.
--   Placeholders in order: user_id, page size, offset.
--   The LEFT JOIN adds the charging session when one exists. can_cancel uses
--   the database clock, the same one the cancel query checks.
-- Statement 2: how many bookings the driver has, for the page links.
--   Placeholder: user_id.

SELECT r.reservation_id, r.user_id,
       v.plate, s.name AS station_name, p.point_no,
       r.start_time, r.end_time, r.status, r.created_at,
       r.start_time > NOW() AS can_cancel,
       cs.session_id, cs.status AS session_status, cs.energy_kwh, cs.cost
FROM Reservation AS r
JOIN Vehicle AS v ON v.vehicle_id = r.vehicle_id
JOIN ChargingPoint AS p ON p.point_id = r.point_id
JOIN ChargingStation AS s ON s.station_id = p.station_id
LEFT JOIN ChargingSession AS cs ON cs.reservation_id = r.reservation_id
WHERE r.user_id = %s
ORDER BY r.start_time DESC, r.reservation_id DESC
LIMIT %s OFFSET %s;

SELECT COUNT(*) AS total
FROM Reservation
WHERE user_id = %s;
