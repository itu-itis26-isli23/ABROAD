-- Station search executed by the Flask /stations/search route (FR-03).
-- Owner: Muhammed Emin Adıyaman.
-- Placeholders in order: city, city, district, district, terms, terms. NULL skips that filter.
-- terms is a BOOLEAN MODE string built by the route, for example '+kadı*'.
-- It uses the FULLTEXT index ft_station_search on (name, address).
-- Only active stations are listed, as in Milestone 2 Section 8; a station under
-- maintenance or closed takes no bookings. connectors lists the socket types of the station.

SELECT s.station_id, s.name, s.address, s.city, s.district,
       COUNT(p.point_id) AS point_count,
       COALESCE(SUM(p.status = 'operational'), 0) AS operational_count,
       GROUP_CONCAT(DISTINCT p.connector_type ORDER BY p.connector_type SEPARATOR ', ')
         AS connectors
FROM ChargingStation AS s
LEFT JOIN ChargingPoint AS p ON p.station_id = s.station_id
WHERE s.status = 'active'
  AND (%s IS NULL OR s.city = %s)
  AND (%s IS NULL OR s.district = %s)
  AND (%s IS NULL OR MATCH (s.name, s.address) AGAINST (%s IN BOOLEAN MODE))
GROUP BY s.station_id, s.name, s.address, s.city, s.district
ORDER BY s.city, s.district, s.name
