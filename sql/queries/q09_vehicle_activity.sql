-- Q-09 Charging activity per vehicle for one user.
-- Vehicles with no completed session still appear, with zero energy and spend.
-- The default is Egenur Bilgin (user 38), who has two cars with sessions, as in
-- the Milestone 3 report. Try @user_id = 153 (Serda Şener): both cars have no
-- completed session and show zero energy and spend.
-- Owner: Tufan Kaan İsli.

SET @user_id = 38;

SELECT v.vehicle_id,
       v.plate,
       v.make,
       v.model,
       COALESCE(SUM(cs.energy_kwh), 0) AS total_kwh,
       COALESCE(SUM(CASE WHEN p.status = 'completed' THEN p.amount END), 0) AS total_spend_try,
       ROUND(AVG(TIMESTAMPDIFF(MINUTE, cs.start_time, cs.end_time)), 0) AS avg_minutes
FROM Vehicle AS v
LEFT JOIN Reservation AS r ON r.vehicle_id = v.vehicle_id
LEFT JOIN ChargingSession AS cs
  ON cs.reservation_id = r.reservation_id AND cs.status = 'completed'
LEFT JOIN Payment AS p ON p.session_id = cs.session_id
WHERE v.user_id = @user_id
GROUP BY v.vehicle_id, v.plate, v.make, v.model
ORDER BY v.vehicle_id;
