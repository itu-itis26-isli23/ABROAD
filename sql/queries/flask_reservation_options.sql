-- Form lists for the Flask /reservations page.
-- Owner: Tuna Yıldız.
-- Statement 1: active drivers. No placeholder.
-- Statement 2: vehicles of the chosen driver. Placeholder: user_id.
-- Statement 3: points that can take a booking now, with the station hours.

SELECT user_id, first_name, last_name
FROM `User`
WHERE role = 'user' AND is_active = TRUE
ORDER BY first_name, last_name;

SELECT vehicle_id, plate, make, model, connector_type
FROM Vehicle
WHERE user_id = %s
ORDER BY plate;

SELECT p.point_id, p.point_no, p.connector_type, p.power_kw, p.price_per_kwh,
       s.name AS station_name, s.city, s.open_time, s.close_time
FROM ChargingPoint AS p
JOIN ChargingStation AS s ON s.station_id = p.station_id
WHERE p.status = 'operational' AND s.status = 'active'
ORDER BY s.city, s.name, p.point_no;
