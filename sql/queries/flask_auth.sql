-- Account statements used by app/auth.py (FR-01). Run in this order:
-- 1. login lookup by e-mail, 2. register a driver, 3. reload the signed-in user.
-- The application stores e-mail in lowercase and the password as a bcrypt hash.
-- Owner: Tufan Kaan İsli.

SELECT user_id, first_name, last_name, email, password_hash, role, is_active
FROM `User`
WHERE email = %s;

INSERT INTO `User` (first_name, last_name, email, password_hash, phone, role)
VALUES (%s, %s, %s, %s, %s, 'user');

SELECT user_id, first_name, last_name, email, role, is_active
FROM `User`
WHERE user_id = %s;
