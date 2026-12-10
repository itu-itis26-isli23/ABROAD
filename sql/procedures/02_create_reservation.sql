-- Insert one confirmed reservation after locking the charger and the vehicle.
-- It rejects a confirmed or in_progress booking that overlaps the slot on the
-- same charger, or for the same vehicle on any charger. The caller owns the
-- transaction. The INSERT then runs trg_reservation_bi for the other rules.
-- Owner: Tuna Yıldız.

CREATE PROCEDURE sp_create_reservation(
  IN p_user_id INT,
  IN p_vehicle_id INT,
  IN p_point_id INT,
  IN p_start DATETIME,
  IN p_end DATETIME
)
BEGIN
  DECLARE v_point_overlap INT DEFAULT 0;
  DECLARE v_vehicle_overlap INT DEFAULT 0;
  DECLARE v_locked_point INT DEFAULT NULL;
  DECLARE v_locked_vehicle INT DEFAULT NULL;
  -- A missing point or vehicle row leaves its variable NULL. The IF below
  -- then raises a clear error instead of the NOT FOUND warning.
  DECLARE CONTINUE HANDLER FOR NOT FOUND BEGIN END;

  -- Two bookings for the same charger, or the same vehicle, wait here in turn.
  -- The point is locked first and the vehicle second in every call.
  SELECT point_id
  INTO v_locked_point
  FROM ChargingPoint
  WHERE point_id = p_point_id
  FOR UPDATE;

  IF v_locked_point IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Charging point does not exist';
  END IF;

  SELECT vehicle_id
  INTO v_locked_vehicle
  FROM Vehicle
  WHERE vehicle_id = p_vehicle_id
  FOR UPDATE;

  IF v_locked_vehicle IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Vehicle does not exist';
  END IF;

  -- FOR SHARE reads the newest committed rows, even when the transaction
  -- already read Reservation before this call.
  SELECT COUNT(*)
  INTO v_point_overlap
  FROM Reservation
  WHERE point_id = p_point_id
    AND status IN ('confirmed', 'in_progress')
    AND start_time < p_end
    AND end_time > p_start
  FOR SHARE;

  IF v_point_overlap > 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Overlapping active reservation';
  END IF;

  SELECT COUNT(*)
  INTO v_vehicle_overlap
  FROM Reservation
  WHERE vehicle_id = p_vehicle_id
    AND status IN ('confirmed', 'in_progress')
    AND start_time < p_end
    AND end_time > p_start
  FOR SHARE;

  IF v_vehicle_overlap > 0 THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Vehicle already has an active reservation in this slot';
  END IF;

  INSERT INTO Reservation (user_id, vehicle_id, point_id, start_time, end_time, status)
  VALUES (p_user_id, p_vehicle_id, p_point_id, p_start, p_end, 'confirmed');
END
