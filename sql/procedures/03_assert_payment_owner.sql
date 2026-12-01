-- The payment method and the charging session must belong to the same user.
-- The session must be finished (completed or interrupted, not active) and the
-- payment amount must equal the session cost.
-- Owner: Mert Arda Duran. Push this file to ABROAD on 30 Nov 2026.

CREATE PROCEDURE sp_assert_payment_owner(
  IN p_session_id INT,
  IN p_method_id INT,
  IN p_amount DECIMAL(10,2)
)
BEGIN
  DECLARE v_session_user INT;
  DECLARE v_method_user INT;
  DECLARE v_session_status VARCHAR(20);
  DECLARE v_session_cost DECIMAL(10,2);

  SET v_session_user = (
    SELECT r.user_id
    FROM ChargingSession AS s
    JOIN Reservation AS r ON r.reservation_id = s.reservation_id
    WHERE s.session_id = p_session_id
  );
  SET v_method_user = (
    SELECT user_id FROM PaymentMethod WHERE method_id = p_method_id
  );
  SET v_session_status = (
    SELECT status FROM ChargingSession WHERE session_id = p_session_id
  );
  SET v_session_cost = (
    SELECT cost FROM ChargingSession WHERE session_id = p_session_id
  );

  IF v_session_user IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Charging session does not exist';
  END IF;
  IF v_method_user IS NULL THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Payment method does not exist';
  END IF;
  IF v_session_user <> v_method_user THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Payment method belongs to another user';
  END IF;
  IF v_session_status = 'active' THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Payment requires a finished charging session';
  END IF;
  IF p_amount <> v_session_cost THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Payment amount must equal the session cost';
  END IF;
END
