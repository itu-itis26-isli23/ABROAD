-- Admin reservation list and delete for the Flask /admin/reservations page.
-- Owner: Tuna Yıldız.
-- Statement 1: one page of bookings, newest slot first. Each filter value is
--   sent twice: once for IS NULL (no filter), once to compare.
--   Placeholders in order: reservation_id x2, status x2, e-mail pattern x2,
--   page size, offset.
-- Statement 2: count for the same filters.
-- Statement 3: delete one booking. Placeholder: reservation_id.
--   fk_session_reservation (ON DELETE RESTRICT) refuses it with error 1451 when
--   the booking has a charging session, so charging and payment history stays.

SELECT r.reservation_id, u.email, v.plate,
       s.name AS station_name, p.point_no,
       r.start_time, r.end_time, r.status, cs.session_id
FROM Reservation AS r
JOIN `User` AS u ON u.user_id = r.user_id
JOIN Vehicle AS v ON v.vehicle_id = r.vehicle_id
JOIN ChargingPoint AS p ON p.point_id = r.point_id
JOIN ChargingStation AS s ON s.station_id = p.station_id
LEFT JOIN ChargingSession AS cs ON cs.reservation_id = r.reservation_id
WHERE (%s IS NULL OR r.reservation_id = %s)
  AND (%s IS NULL OR r.status = %s)
  AND (%s IS NULL OR u.email LIKE %s)
ORDER BY r.start_time DESC, r.reservation_id DESC
LIMIT %s OFFSET %s;

SELECT COUNT(*) AS total
FROM Reservation AS r
JOIN `User` AS u ON u.user_id = r.user_id
WHERE (%s IS NULL OR r.reservation_id = %s)
  AND (%s IS NULL OR r.status = %s)
  AND (%s IS NULL OR u.email LIKE %s);

DELETE FROM Reservation
WHERE reservation_id = %s;
