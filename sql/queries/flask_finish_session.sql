-- Finish an active charging session from the Flask /reservations page.
-- Owner: Tuna Yıldız.
-- The route runs the three statements in one transaction.
-- Statement 1 locks the session and reads the vehicle battery for the energy check.
--   Placeholders: session_id, user_id.
-- Statement 2 closes the session. cost is energy times the point tariff at this
--   moment, so a later price change does not alter it.
--   Placeholders: energy_kwh, energy_kwh, session_id.
-- Statement 3 marks the booking completed. Placeholder: reservation_id.

SELECT cs.reservation_id, cs.status, v.battery_kwh
FROM ChargingSession AS cs
JOIN Reservation AS r ON r.reservation_id = cs.reservation_id
JOIN Vehicle AS v ON v.vehicle_id = r.vehicle_id
WHERE cs.session_id = %s
  AND r.user_id = %s
FOR UPDATE;

UPDATE ChargingSession AS cs
JOIN Reservation AS r ON r.reservation_id = cs.reservation_id
JOIN ChargingPoint AS p ON p.point_id = r.point_id
SET cs.end_time = NOW(),
    cs.energy_kwh = %s,
    cs.cost = ROUND(%s * p.price_per_kwh, 2),
    cs.status = 'completed'
WHERE cs.session_id = %s
  AND cs.status = 'active';

UPDATE Reservation
SET status = 'completed'
WHERE reservation_id = %s
  AND status = 'in_progress';
