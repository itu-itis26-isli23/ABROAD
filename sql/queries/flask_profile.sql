-- Profile statements used by app/profile.py (FR-01). Run in this order:
-- 1. read the signed-in user, 2. update name and phone, 3. read the hash for a
-- password change, 4. write the new hash. Every statement is scoped to user_id.
-- Owner: Tufan Kaan İsli.

SELECT user_id, first_name, last_name, email, phone, role, balance, created_at
FROM `User`
WHERE user_id = %s;

UPDATE `User`
SET first_name = %s, last_name = %s, phone = %s
WHERE user_id = %s;

SELECT password_hash
FROM `User`
WHERE user_id = %s;

UPDATE `User`
SET password_hash = %s
WHERE user_id = %s;
