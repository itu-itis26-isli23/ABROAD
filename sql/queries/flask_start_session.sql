-- Start the charging session of a booking from the Flask /reservations page.
-- Owner: Tuna Yıldız.
-- The route runs the three statements in one transaction.
-- Statement 1 locks the booking. Placeholders: reservation_id, user_id.
--   can_start is 1 from 15 minutes before the slot until the slot ends.
-- Statement 2 opens the session. Placeholder: reservation_id.
--   uq_session_reservation rejects a second session for the same booking.
-- Statement 3 marks the booking in_progress. Placeholder: reservation_id.

SELECT status,
       NOW() >= start_time - INTERVAL 15 MINUTE AND NOW() < end_time AS can_start
FROM Reservation
WHERE reservation_id = %s
  AND user_id = %s
FOR UPDATE;

INSERT INTO ChargingSession (reservation_id, start_time, energy_kwh, cost, status)
VALUES (%s, NOW(), 0.000, 0.00, 'active');

UPDATE Reservation
SET status = 'in_progress'
WHERE reservation_id = %s
  AND status = 'confirmed';
