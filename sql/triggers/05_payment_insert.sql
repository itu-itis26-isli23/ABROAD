-- Reject a payment whose method belongs to a different user than the session,
-- whose session is still active, or whose amount differs from the session cost.
-- Owner: Mert Arda Duran. Push this file to ABROAD on 30 Nov 2026.

CREATE TRIGGER trg_payment_bi
BEFORE INSERT ON Payment
FOR EACH ROW
BEGIN
  CALL sp_assert_payment_owner(NEW.session_id, NEW.method_id, NEW.amount);
END
