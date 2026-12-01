-- Re-check owner, connector, station, and hours when a reservation's slot changes.
-- Status-only updates (cancel, complete, no_show) skip the check, so a reservation
-- at a station under maintenance or on a faulty point can still be closed.
-- Overlap on update is not enforced here. MySQL error 1442 blocks a trigger
-- from reading Reservation. Change a slot through application SQL that locks
-- the point and checks overlap before the UPDATE.
-- Owner: Tuna Yıldız. Push this file to ABROAD on 30 Nov 2026.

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
