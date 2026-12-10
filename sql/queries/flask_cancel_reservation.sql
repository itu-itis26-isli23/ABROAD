-- Cancel a booking from the Flask /reservations page.
-- Owner: Tuna Yıldız.
-- Placeholders in order: reservation_id, user_id.
-- Only a confirmed booking of that driver changes. The row is kept, so Q-04 can count it.
-- trg_reservation_bu skips its checks, because only status changes.

UPDATE Reservation
SET status = 'cancelled'
WHERE reservation_id = %s
  AND user_id = %s
  AND status = 'confirmed';
