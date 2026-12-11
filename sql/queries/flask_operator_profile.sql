-- Operator profile CRUD used by app/operator.py (FR-10).
-- Every statement is scoped to the signed-in operator's user_id.
-- Owner: Muhammed Eymen Aydın.

SELECT operator_id, user_id, company_name, tax_no, contact_phone
FROM StationOperator
WHERE user_id = %s;

INSERT INTO StationOperator (user_id, company_name, tax_no, contact_phone)
VALUES (%s, %s, %s, %s);

UPDATE StationOperator
SET company_name = %s, contact_phone = %s
WHERE user_id = %s;
