-- Re-check owner, connector, station, and hours when a reservation's slot changes.
-- Status-only updates (cancel, complete, no_show) skip the check, so a reservation
-- at a station under maintenance or on a faulty point can still be closed.
-- Overlap on update is not enforced here, because the trigger cannot take the
-- charger and vehicle locks first. Change a slot through application SQL that
-- locks them and checks overlap before the UPDATE.
-- Owner: Tuna Yıldız.

CREATE TRIGGER trg_reservation_bu
BEFORE UPDATE ON Reservation
FOR EACH ROW
BEGIN
  IF NOT (NEW.user_id <=> OLD.user_id)
     OR NOT (NEW.vehicle_id <=> OLD.vehicle_id)
     OR NOT (NEW.point_id <=> OLD.point_id)
     OR NOT (NEW.start_time <=> OLD.start_time)
     OR NOT (NEW.end_time <=> OLD.end_time) THEN
    CALL sp_assert_reservation_refs(
      NEW.user_id, NEW.vehicle_id, NEW.point_id, NEW.start_time, NEW.end_time
    );
  END IF;
END
