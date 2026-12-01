-- Q-05 Monthly completed-payment revenue per operator.
-- Refunded and failed payments are excluded. July's only payment is refunded,
-- so the sample result is October and November 2026.
-- Expected on the sample seed: Zorlu Enerji 2026-10 210.00, 2026-11 2947.35;
-- Eşarj 2026-11 250.70; Voltrun 2026-11 312.60.
-- Owner: Mert Arda Duran. Push this file to ABROAD on 2 Dec 2026.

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
