-- Q-07 Five highest-rated stations in each city, requiring at least 5 reviews.
-- Expected on sql/seed_large: 77 rows; Afyonkarahisar starts with
-- Afyonkarahisar Supercharger (4.32, 28 reviews).
-- Owner: Muhammed Eymen Aydın.

WITH station_rating AS (
  SELECT s.station_id,
         s.name AS station_name,
         s.city,
         ROUND(AVG(rv.rating), 2) AS avg_rating,
         COUNT(*) AS review_count
  FROM Review AS rv
  JOIN ChargingStation AS s ON s.station_id = rv.station_id
  GROUP BY s.station_id, s.name, s.city
  HAVING COUNT(*) >= 5
),
ranked AS (
  SELECT station_id,
         station_name,
         city,
         avg_rating,
         review_count,
         ROW_NUMBER() OVER (
           PARTITION BY city
           ORDER BY avg_rating DESC, station_name
         ) AS city_rank
  FROM station_rating
)
SELECT station_id, station_name, city, avg_rating, review_count, city_rank
FROM ranked
WHERE city_rank <= 5
ORDER BY city, city_rank;
