-- CRUD demo for StationOperator and Review.
-- The new operator user is required because every existing operator already
-- has a profile. The review is written by the first driver in sql/seed_large
-- who finished a session at a station and has not reviewed that station yet,
-- the same rule trg_review_bi checks. Both changes roll back.
-- Owner: Muhammed Eymen Aydın.
-- Run: SOURCE sql/crud/eymen_operator_review.sql;

SET NAMES utf8mb4 COLLATE utf8mb4_turkish_ci;

START TRANSACTION;

INSERT INTO `User` (first_name, last_name, email, password_hash, phone, role)
VALUES (
  'Demo',
  'Operatör',
  'demo.operator@abroad.test',
  '$2b$12$ZnTdt2xW9pg4VuEr5Y53puDL90uU7MUGhp9qx2nJYuToWbBUQ0Phq',
  '+905550000097',
  'operator'
);

SET @user_id = LAST_INSERT_ID();

INSERT INTO StationOperator (user_id, company_name, tax_no, contact_phone)
VALUES (@user_id, 'Demo Enerji A.Ş.', '9999999990', '+902121110099');

SET @operator_id = LAST_INSERT_ID();

SELECT r.user_id, cp.station_id
INTO @review_user_id, @review_station_id
FROM Reservation AS r
JOIN ChargingSession AS cs ON cs.reservation_id = r.reservation_id
JOIN ChargingPoint AS cp ON cp.point_id = r.point_id
WHERE r.status = 'completed'
  AND cs.status = 'completed'
  AND NOT EXISTS (
    SELECT 1 FROM Review AS rv
    WHERE rv.user_id = r.user_id AND rv.station_id = cp.station_id
  )
ORDER BY r.reservation_id
LIMIT 1;

INSERT INTO Review (user_id, station_id, rating, comment)
VALUES (@review_user_id, @review_station_id, 5, 'Demo yorumu. İstasyon ikinci ziyarette de düzgündü.');

UPDATE Review
SET comment = 'Demo yorumu güncellendi.'
WHERE user_id = @review_user_id AND station_id = @review_station_id;

SELECT operator_id, company_name, tax_no
FROM StationOperator
WHERE operator_id = @operator_id;

SELECT review_id, user_id, station_id, rating, comment
FROM Review
WHERE user_id = @review_user_id AND station_id = @review_station_id;

ROLLBACK;
