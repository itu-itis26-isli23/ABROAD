-- Mark missed bookings as no_show every 15 minutes (FR-05).
-- A booking is missed when its slot has ended, it is still confirmed and no
-- charging session was opened for it. The row is kept, so Q-04 can count it.
-- trg_reservation_bu skips its checks, because only status changes.
-- The event keeps the time zone of the session that creates it. init_db.py
-- creates it at +03:00, so NOW() matches the DATETIME slots.
-- It needs event_scheduler = ON, the default in MySQL 8.
-- Owner: Tuna Yıldız.

CREATE EVENT ev_reservation_no_show
ON SCHEDULE EVERY 15 MINUTE
STARTS CURRENT_TIMESTAMP
ON COMPLETION PRESERVE
ENABLE
COMMENT 'Confirmed bookings without a session become no_show after their slot'
DO
  UPDATE Reservation AS r
  SET r.status = 'no_show'
  WHERE r.status = 'confirmed'
    AND r.end_time < NOW()
    AND NOT EXISTS (
      SELECT 1
      FROM ChargingSession AS cs
      WHERE cs.reservation_id = r.reservation_id
    )
