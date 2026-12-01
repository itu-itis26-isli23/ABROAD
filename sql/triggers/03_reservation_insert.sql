-- Apply owner, connector, station, and hours rules on insert.
-- Owner: Tuna Yıldız.

CREATE TRIGGER trg_reservation_bi
BEFORE INSERT ON Reservation
FOR EACH ROW
BEGIN
  CALL sp_assert_reservation_refs(
    NEW.user_id, NEW.vehicle_id, NEW.point_id, NEW.start_time, NEW.end_time
  );
END
