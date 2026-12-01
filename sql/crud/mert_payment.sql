-- CRUD demo for PaymentMethod and Payment. Everything rolls back at the end.
-- New default: the old flag is cleared first, then the new default is added,
-- because uq_method_one_default rejects a second default per user.
-- Wallet top-up: user 6's balance grows by 100.00.
-- Retry: the failed payment 19 is retried and becomes completed.
-- Refund: the completed payment 1 becomes refunded and keeps its paid_at.
-- Delete: the demo card is removed because no payment uses it.
-- Owner: Mert Arda Duran. Push this file to ABROAD on 2 Dec 2026.
-- Run: SOURCE sql/crud/mert_payment.sql;

SET NAMES utf8mb4 COLLATE utf8mb4_turkish_ci;

START TRANSACTION;

-- New default: clear the old flag first, then add the new card.
UPDATE PaymentMethod
SET is_default = FALSE
WHERE user_id = 6;

INSERT INTO PaymentMethod (user_id, type, label, masked_ref, is_default)
VALUES (6, 'credit_card', 'Demo Kart', '**** **** **** 9999', TRUE);
SET @method_id = LAST_INSERT_ID();

-- Wallet top-up.
UPDATE `User`
SET balance = balance + 100.00
WHERE user_id = 6;

-- Retry of a failed payment (failed -> completed is allowed by the schema rules).
UPDATE Payment
SET status = 'completed', paid_at = '2026-11-29 13:10:00'
WHERE payment_id = 19 AND status = 'failed';

-- Refund.
UPDATE Payment
SET status = 'refunded'
WHERE payment_id = 1 AND status = 'completed';

SELECT method_id, label, masked_ref, is_default
FROM PaymentMethod
WHERE user_id = 6
ORDER BY method_id;

SELECT user_id, balance FROM `User` WHERE user_id = 6;

SELECT payment_id, status, paid_at, invoice_no
FROM Payment
WHERE payment_id IN (1, 19)
ORDER BY payment_id;

-- Delete: the demo card is not used by any payment.
DELETE FROM PaymentMethod WHERE method_id = @method_id;

SELECT method_id, label, masked_ref, is_default
FROM PaymentMethod
WHERE user_id = 6
ORDER BY method_id;

ROLLBACK;
