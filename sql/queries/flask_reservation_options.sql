-- Form lists for the Flask /reservations page.
-- Owner: Tuna Yıldız.
-- The driver is the signed-in account, so there is no user list.
-- Statement 1: cities with a point that can take a booking now. No placeholder.
-- Statement 2: vehicles of the signed-in driver. Placeholder: user_id.
-- Statement 3: points of one city that can take a booking now, with the station
--   hours. Placeholder: city. One city keeps the list short.
-- Statement 4: city of one point, to open the form on a point chosen in Q-01.
--   Placeholder: point_id.

SELECT DISTINCT s.city
FROM ChargingStation AS s
JOIN ChargingPoint AS p ON p.station_id = s.station_id
WHERE p.status = 'operational' AND s.status = 'active'
ORDER BY s.city;

SELECT vehicle_id, plate, make, model, connector_type
FROM Vehicle
WHERE user_id = %s
ORDER BY plate;

SELECT p.point_id, p.point_no, p.connector_type, p.power_kw, p.price_per_kwh,
       s.name AS station_name, s.district,
       TIME_FORMAT(s.open_time, '%H:%i') AS opens,
       TIME_FORMAT(s.close_time, '%H:%i') AS closes
FROM ChargingPoint AS p
JOIN ChargingStation AS s ON s.station_id = p.station_id
WHERE p.status = 'operational' AND s.status = 'active' AND s.city = %s
ORDER BY s.district, s.name, p.point_no;

SELECT s.city
FROM ChargingPoint AS p
JOIN ChargingStation AS s ON s.station_id = p.station_id
WHERE p.point_id = %s;
