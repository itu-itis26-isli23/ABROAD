-- New booking from the Flask /reservations form.
-- Owner: Tuna Yıldız.
-- Placeholders in order: user_id, vehicle_id, point_id, start_time, end_time.
-- The route opens the transaction, so the charger and vehicle locks hold until COMMIT.
-- LAST_INSERT_ID() then gives the new reservation_id.

CALL sp_create_reservation(%s, %s, %s, %s, %s);
