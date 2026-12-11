-- Review queries used by app/reviews.py (FR-09).
-- Owner: Muhammed Eymen Aydın.

SELECT DISTINCT s.station_id, s.name, s.district, s.city
FROM ChargingStation AS s
JOIN ChargingPoint AS cp ON cp.station_id = s.station_id
JOIN Reservation AS r ON r.point_id = cp.point_id
JOIN ChargingSession AS cs ON cs.reservation_id = r.reservation_id
LEFT JOIN Review AS rv ON rv.station_id = s.station_id AND rv.user_id = %s
WHERE r.user_id = %s
  AND r.status = 'completed'
  AND cs.status = 'completed'
  AND rv.review_id IS NULL
ORDER BY s.name, s.city, s.district;

SELECT rv.review_id, rv.station_id, s.name AS station_name,
       rv.rating, rv.comment, rv.created_at
FROM Review AS rv
JOIN ChargingStation AS s ON s.station_id = rv.station_id
WHERE rv.user_id = %s
ORDER BY rv.created_at DESC;

INSERT INTO Review (user_id, station_id, rating, comment)
VALUES (%s, %s, %s, %s);

SELECT review_id
FROM Review
WHERE review_id = %s AND user_id = %s;

UPDATE Review
SET rating = %s, comment = %s
WHERE review_id = %s AND user_id = %s;

DELETE FROM Review
WHERE review_id = %s AND user_id = %s;

SELECT station_id, name, city, district
FROM ChargingStation
WHERE station_id = %s;

SELECT rv.review_id, rv.rating, rv.comment, rv.created_at, u.first_name
FROM Review AS rv
JOIN `User` AS u ON u.user_id = rv.user_id
WHERE rv.station_id = %s
ORDER BY rv.created_at DESC;

SELECT ROUND(AVG(rating), 2) AS average, COUNT(*) AS review_count
FROM Review
WHERE station_id = %s;
