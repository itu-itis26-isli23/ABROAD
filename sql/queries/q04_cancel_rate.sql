-- Q-04 Users whose cancellation or no-show rate is above 30 percent,
-- among users with at least 5 reservations.
-- Expected on sql/seed_large: 4 drivers, led by Duruöz Ertaş (3 of 8 bookings,
-- 0.38) and Mevlüdiye Arsoy (2 of 6, 0.33).
-- Owner: Tuna Yıldız.

SELECT u.user_id,
       u.first_name,
       u.last_name,
       COUNT(*) AS total_reservations,
       SUM(CASE WHEN r.status IN ('cancelled', 'no_show') THEN 1 ELSE 0 END) AS bad_reservations,
       ROUND(
         SUM(CASE WHEN r.status IN ('cancelled', 'no_show') THEN 1 ELSE 0 END) / COUNT(*),
         2
       ) AS bad_rate
FROM `User` AS u
JOIN Reservation AS r ON r.user_id = u.user_id
GROUP BY u.user_id, u.first_name, u.last_name
HAVING COUNT(*) >= 5
   AND SUM(CASE WHEN r.status IN ('cancelled', 'no_show') THEN 1 ELSE 0 END) / COUNT(*) > 0.30
ORDER BY bad_rate DESC, u.user_id;
