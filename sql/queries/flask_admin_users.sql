-- Admin account statements used by app/admin.py (FR-12). Run in this order:
-- 1. filtered page of accounts, 2. count for the same filter, 3. create an
-- account, 4. change role, 5. activate or deactivate, 6. delete.
-- Each filter value is sent twice: once for IS NULL (no filter), once to compare.
-- Statement 4 is rejected by trg_user_role_lock while an operator profile exists.
-- Statement 6 fails with error 1451 when reservations reference the account.
-- Owner: Tufan Kaan İsli.

SELECT u.user_id, u.first_name, u.last_name, u.email, u.role, u.is_active,
       u.balance, u.created_at,
       EXISTS (SELECT 1 FROM StationOperator AS so WHERE so.user_id = u.user_id) AS has_operator_profile
FROM `User` AS u
WHERE (%s IS NULL OR u.role = %s)
  AND (%s IS NULL OR u.is_active = %s)
  AND (%s IS NULL OR u.email LIKE %s)
ORDER BY u.user_id
LIMIT %s OFFSET %s;

SELECT COUNT(*) AS total
FROM `User` AS u
WHERE (%s IS NULL OR u.role = %s)
  AND (%s IS NULL OR u.is_active = %s)
  AND (%s IS NULL OR u.email LIKE %s);

INSERT INTO `User` (first_name, last_name, email, password_hash, phone, role)
VALUES (%s, %s, %s, %s, %s, %s);

UPDATE `User`
SET role = %s
WHERE user_id = %s;

UPDATE `User`
SET is_active = %s
WHERE user_id = %s;

DELETE FROM `User`
WHERE user_id = %s;
