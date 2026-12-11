-- CRUD demo for Reservation and ChargingSession.
-- sp_create_reservation locks the charger and rejects an overlapping active slot.
-- The demo picks an active driver's vehicle and an operational point with the
-- same connector at an active station that is open 15:00-16:00, so it runs on
-- sql/seed_large without fixed ids. The slot is after the last seed booking
-- (25 Dec 2026), so the SELECT before the CALL finds no overlapping booking.
-- The booking becomes in_progress with an active session. Both changes roll back.
-- Owner: Tuna Yıldız.
-- Run inside the mysql client so the SELECT results are visible:
--   SOURCE sql/crud/tuna_reservation_session.sql;

SET NAMES utf8mb4 COLLATE utf8mb4_turkish_ci;
SET @slot_start = '2027-01-15 15:00:00';
SET @slot_end = '2027-01-15 16:00:00';

START TRANSACTION;

SELECT v.user_id, v.vehicle_id, p.point_id
INTO @user_id, @vehicle_id, @point_id
FROM Vehicle AS v
JOIN `User` AS u ON u.user_id = v.user_id
JOIN ChargingPoint AS p ON p.connector_type = v.connector_type
JOIN ChargingStation AS s ON s.station_id = p.station_id
WHERE u.role = 'user'
  AND u.is_active = TRUE
  AND p.status = 'operational'
  AND s.status = 'active'
  AND s.open_time <= TIME(@slot_start)
  AND s.close_time >= TIME(@slot_end)
ORDER BY v.vehicle_id, p.point_id
LIMIT 1;

-- Active bookings of that point or vehicle in the slot: none, so the CALL succeeds.
SELECT reservation_id, point_id, vehicle_id, start_time, end_time, status
FROM Reservation
WHERE (point_id = @point_id OR vehicle_id = @vehicle_id)
  AND status IN ('confirmed', 'in_progress')
  AND start_time < @slot_end
  AND end_time > @slot_start;

CALL sp_create_reservation(@user_id, @vehicle_id, @point_id, @slot_start, @slot_end);
SET @reservation_id = LAST_INSERT_ID();

INSERT INTO ChargingSession (reservation_id, start_time, energy_kwh, cost, status)
VALUES (@reservation_id, @slot_start, 0.000, 0.00, 'active');

UPDATE Reservation
SET status = 'in_progress'
WHERE reservation_id = @reservation_id AND status = 'confirmed';

SELECT reservation_id, user_id, vehicle_id, point_id, status, start_time, end_time
FROM Reservation
WHERE reservation_id = @reservation_id;

SELECT session_id, reservation_id, status, end_time
FROM ChargingSession
WHERE reservation_id = @reservation_id;

ROLLBACK;
