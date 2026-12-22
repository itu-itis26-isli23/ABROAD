-- Q-10 Active drivers dormant for at least 90 days with lifetime activity metrics.
-- Uses three CTEs: (1) dormant_users filters active drivers with no reservation
-- in the past 90 days via idx_res_user_start, (2) vehicle_counts pre-aggregates
-- registered vehicles for those drivers to avoid row multiplication, and
-- (3) dormant_summary joins Reservation -> ChargingSession -> Payment (1:0..1)
-- to compute lifetime bookings, last booking date, delivered kWh, completed
-- spend, dormancy segment, and per-segment inactivity rank via DENSE_RANK().
-- Owner: Tufan Kaan İsli.

SET time_zone = '+03:00';

WITH dormant_users AS (
  SELECT u.user_id, u.first_name, u.last_name, u.email, u.created_at
  FROM `User` AS u
  WHERE u.role = 'user'
    AND u.is_active = TRUE
    AND NOT EXISTS (
      SELECT 1
      FROM Reservation AS r
      WHERE r.user_id = u.user_id
        AND r.start_time >= NOW() - INTERVAL 90 DAY
    )
),
vehicle_counts AS (
  SELECT v.user_id, COUNT(*) AS vehicle_count
  FROM Vehicle AS v
  JOIN dormant_users AS d ON d.user_id = v.user_id
  GROUP BY v.user_id
),
dormant_summary AS (
  SELECT d.user_id,
         d.first_name,
         d.last_name,
         d.email,
         d.created_at,
         COALESCE(vc.vehicle_count, 0) AS vehicle_count,
         COUNT(r.reservation_id) AS lifetime_bookings,
         MAX(r.start_time) AS last_booking_at,
         DATEDIFF(NOW(), COALESCE(MAX(r.start_time), d.created_at)) AS days_inactive,
         COALESCE(SUM(CASE WHEN cs.status = 'completed' THEN cs.energy_kwh ELSE 0 END), 0.000) AS lifetime_kwh,
         COALESCE(SUM(CASE WHEN p.status = 'completed' THEN p.amount ELSE 0 END), 0.00) AS lifetime_spent_try,
         CASE
           WHEN COUNT(r.reservation_id) = 0 THEN 'Never booked'
           ELSE '90+ days inactive'
         END AS dormancy_segment
  FROM dormant_users AS d
  LEFT JOIN vehicle_counts AS vc ON vc.user_id = d.user_id
  LEFT JOIN Reservation AS r ON r.user_id = d.user_id
  LEFT JOIN ChargingSession AS cs ON cs.reservation_id = r.reservation_id
  LEFT JOIN Payment AS p ON p.session_id = cs.session_id
  GROUP BY d.user_id, d.first_name, d.last_name, d.email, d.created_at, vc.vehicle_count
)
SELECT user_id,
       first_name,
       last_name,
       email,
       created_at,
       vehicle_count,
       lifetime_bookings,
       last_booking_at,
       days_inactive,
       lifetime_kwh,
       lifetime_spent_try,
       dormancy_segment,
       DENSE_RANK() OVER (
         PARTITION BY dormancy_segment
         ORDER BY days_inactive DESC
       ) AS segment_rank
FROM dormant_summary
ORDER BY days_inactive DESC, user_id;
