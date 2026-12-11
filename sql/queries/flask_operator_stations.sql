-- Operator station statements used by app/operator_stations.py (FR-11). Run in this order:
-- 1. find the operator row of the signed-in account, 2. list that operator's stations,
-- 3. insert a station, 4. insert one charging point of the new station.
-- Statements 3 and 4 run in one transaction, so a station is saved only together
-- with at least one point. This is the Milestone 2 rule for the mandatory
-- one-to-many relationship. One failed INSERT rolls back the whole station.
-- operator_id always comes from statement 1, never from the form.
-- Owner: Muhammed Emin Adıyaman.

SELECT operator_id, company_name
FROM StationOperator
WHERE user_id = %s;

SELECT s.station_id, s.name, s.city, s.district, s.status,
       COUNT(p.point_id) AS point_count,
       COALESCE(SUM(p.status = 'operational'), 0) AS operational_count
FROM ChargingStation AS s
LEFT JOIN ChargingPoint AS p ON p.station_id = s.station_id
WHERE s.operator_id = %s
GROUP BY s.station_id, s.name, s.city, s.district, s.status
ORDER BY s.city, s.name;

INSERT INTO ChargingStation (
  operator_id, name, address, city, district,
  latitude, longitude, open_time, close_time, status
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'active');

INSERT INTO ChargingPoint (station_id, point_no, connector_type, power_kw, price_per_kwh, status)
VALUES (%s, %s, %s, %s, %s, 'operational');
