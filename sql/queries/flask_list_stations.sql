-- Station list executed by the Flask /stations route.
-- Owner: Tufan Kaan İsli.
-- Statement 1: one page of active stations.
--   Placeholders in order: city, city, page size, offset. NULL city skips the city predicate.
-- Statement 2: how many active stations match, for the page links.
--   Placeholders: city, city.

SELECT s.station_id, s.name, s.city, s.district, s.status,
       COUNT(p.point_id) AS point_count
FROM ChargingStation AS s
LEFT JOIN ChargingPoint AS p ON p.station_id = s.station_id
WHERE s.status = 'active'
  AND (%s IS NULL OR s.city = %s)
GROUP BY s.station_id, s.name, s.city, s.district, s.status
ORDER BY s.city, s.name
LIMIT %s OFFSET %s;

SELECT COUNT(*) AS total
FROM ChargingStation AS s
WHERE s.status = 'active'
  AND (%s IS NULL OR s.city = %s);
