-- Re-check method ownership, finished session, and amount when a payment row changes.
-- Status may move pending -> completed/failed, failed -> pending/completed
-- (retry), and completed -> refunded. Any other status change is rejected.
-- Owner: Mert Arda Duran. Push this file to ABROAD on 30 Nov 2026.

CREATE TRIGGER trg_payment_bu
BEFORE UPDATE ON Payment
FOR EACH ROW
BEGIN
  IF NEW.status <> OLD.status AND NOT (
       (OLD.status = 'pending' AND NEW.status IN ('completed', 'failed'))
    OR (OLD.status = 'failed' AND NEW.status IN ('pending', 'completed'))
    OR (OLD.status = 'completed' AND NEW.status = 'refunded')
  ) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Invalid payment status change';
  END IF;
  CALL sp_assert_payment_owner(NEW.session_id, NEW.method_id, NEW.amount);
END
