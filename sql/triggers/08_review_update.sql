-- A review may be moved only to a station where the user completed a session.
-- Owner: Muhammed Eymen Aydın.

CREATE TRIGGER trg_review_bu
BEFORE UPDATE ON Review
FOR EACH ROW
BEGIN
  IF NOT (OLD.user_id <=> NEW.user_id)
     OR NOT (OLD.station_id <=> NEW.station_id) THEN
    IF NOT EXISTS (
      SELECT 1
      FROM ChargingSession AS s
      JOIN Reservation AS r ON r.reservation_id = s.reservation_id
      JOIN ChargingPoint AS cp ON cp.point_id = r.point_id
      WHERE r.user_id = NEW.user_id
        AND cp.station_id = NEW.station_id
        AND s.status = 'completed'
        AND r.status = 'completed'
    ) THEN
      SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'A review requires a completed session at that station';
    END IF;
  END IF;
END
