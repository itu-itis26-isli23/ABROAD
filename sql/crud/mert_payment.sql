-- CRUD demo for PaymentMethod and Payment. Everything rolls back at the end.
-- The demo driver is the owner of the first failed payment in sql/seed_large,
-- so every step below has real rows to work on.
-- New default: the old flag is cleared first, then the new default is added,
-- because uq_method_one_default rejects a second default per user.
-- Wallet top-up: the driver's balance grows by 100.00.
-- Retry: the failed payment is retried and becomes completed.
-- Refund: the driver's latest completed payment becomes refunded and keeps its paid_at.
-- Delete: the demo card is removed because no payment uses it.
-- Owner: Mert Arda Duran.
-- Run: SOURCE sql/crud/mert_payment.sql;

SET NAMES utf8mb4 COLLATE utf8mb4_turkish_ci;
SET time_zone = '+03:00';

START TRANSACTION;

-- Demo rows: the first failed payment, its driver, and the driver's latest completed payment.
SET @failed_id = (SELECT MIN(payment_id) FROM Payment WHERE status = 'failed');

SET @user_id = (
  SELECT r.user_id
  FROM Payment AS p
  JOIN ChargingSession AS s ON s.session_id = p.session_id
  JOIN Reservation AS r ON r.reservation_id = s.reservation_id
  WHERE p.payment_id = @failed_id
);

SET @refund_id = (
  SELECT MAX(p.payment_id)
  FROM Payment AS p
  JOIN ChargingSession AS s ON s.session_id = p.session_id
  JOIN Reservation AS r ON r.reservation_id = s.reservation_id
  WHERE r.user_id = @user_id AND p.status = 'completed'
);

SELECT @user_id AS user_id, @failed_id AS failed_payment, @refund_id AS refund_payment;

-- New default: clear the old flag first, then add the new card.
UPDATE PaymentMethod
SET is_default = FALSE
WHERE user_id = @user_id;

INSERT INTO PaymentMethod (user_id, type, label, masked_ref, is_default)
VALUES (@user_id, 'credit_card', 'Demo Kart', '**** **** **** 9999', TRUE);
SET @method_id = LAST_INSERT_ID();

-- Wallet top-up.
UPDATE `User`
SET balance = balance + 100.00
WHERE user_id = @user_id;

-- Retry of a failed payment (failed -> completed is allowed by the schema rules).
UPDATE Payment
SET status = 'completed', paid_at = NOW()
WHERE payment_id = @failed_id AND status = 'failed';

-- Refund.
UPDATE Payment
SET status = 'refunded'
WHERE payment_id = @refund_id AND status = 'completed';

SELECT method_id, label, masked_ref, is_default
FROM PaymentMethod
WHERE user_id = @user_id
ORDER BY method_id;

SELECT user_id, balance FROM `User` WHERE user_id = @user_id;

SELECT payment_id, status, paid_at, invoice_no
FROM Payment
WHERE payment_id IN (@failed_id, @refund_id)
ORDER BY payment_id;

-- Delete: the demo card is not used by any payment.
DELETE FROM PaymentMethod WHERE method_id = @method_id;

SELECT method_id, label, masked_ref, is_default
FROM PaymentMethod
WHERE user_id = @user_id
ORDER BY method_id;

ROLLBACK;
