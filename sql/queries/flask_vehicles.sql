-- Vehicle statements used by app/vehicles.py (FR-02). Run in this order:
-- 1. list the user's vehicles, 2. add a vehicle, 3. lock one vehicle of the
-- user, 4. count its upcoming active bookings, 5. update it, 6. delete it.
-- Statements 3 to 6 match both vehicle_id and user_id, so a driver cannot
-- read or change another driver's car. Statement 6 fails with error 1451 when
-- a reservation references the vehicle (fk_res_vehicle ON DELETE RESTRICT).
-- Owner: Tufan Kaan İsli.

SELECT vehicle_id, plate, make, model, battery_kwh, connector_type
FROM Vehicle
WHERE user_id = %s
ORDER BY vehicle_id;

INSERT INTO Vehicle (user_id, plate, make, model, battery_kwh, connector_type)
VALUES (%s, %s, %s, %s, %s, %s);

SELECT vehicle_id, connector_type
FROM Vehicle
WHERE vehicle_id = %s AND user_id = %s
FOR UPDATE;

SELECT COUNT(*) AS upcoming
FROM Reservation
WHERE vehicle_id = %s
  AND status IN ('confirmed', 'in_progress')
  AND end_time > NOW();

UPDATE Vehicle
SET make = %s, model = %s, battery_kwh = %s, connector_type = %s
WHERE vehicle_id = %s AND user_id = %s;

DELETE FROM Vehicle
WHERE vehicle_id = %s AND user_id = %s;
