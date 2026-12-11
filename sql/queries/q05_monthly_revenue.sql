-- Q-05 Monthly completed-payment revenue per operator.
-- Refunded and failed payments are excluded.
-- Expected on sql/seed_large: 223 rows for 32 operators from 2026-06 to 2026-12,
-- 10,627,513.59 TRY in total; the first rows are Sharz.net 2026-06 42828.11 and
-- Voltrun 2026-06 21214.58.
-- Owner: Mert Arda Duran.

SET NAMES utf8mb4 COLLATE utf8mb4_turkish_ci;

SELECT so.operator_id,
       so.company_name,
       DATE_FORMAT(p.paid_at, '%Y-%m') AS revenue_month,
       SUM(p.amount) AS revenue_try
FROM StationOperator AS so
JOIN ChargingStation AS cs ON cs.operator_id = so.operator_id
JOIN ChargingPoint AS cp ON cp.station_id = cs.station_id
JOIN Reservation AS r ON r.point_id = cp.point_id
JOIN ChargingSession AS s ON s.reservation_id = r.reservation_id
JOIN Payment AS p ON p.session_id = s.session_id
WHERE p.status = 'completed'
GROUP BY so.operator_id, so.company_name, DATE_FORMAT(p.paid_at, '%Y-%m')
ORDER BY revenue_month, so.operator_id;
