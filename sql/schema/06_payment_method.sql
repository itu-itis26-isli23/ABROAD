-- Saved payment methods. Only a masked reference is stored, never a full card number.
-- Owner: Mert Arda Duran. Push this file to ABROAD on 30 Nov 2026.
-- uq_method_one_default allows at most one default method per user. MySQL
-- error 1442 forbids a trigger on this table from clearing the old default,
-- so the CRUD transaction clears it before the new default is written.
-- chk_method_masked_ref keeps a full card number out of the table.

CREATE TABLE PaymentMethod (
  method_id INT NOT NULL AUTO_INCREMENT,
  user_id INT NOT NULL,
  type VARCHAR(20) NOT NULL,
  label VARCHAR(50) NOT NULL,
  masked_ref VARCHAR(25) NOT NULL,
  is_default BOOLEAN NOT NULL DEFAULT FALSE,
  PRIMARY KEY (method_id),
  CONSTRAINT uq_method_user_ref UNIQUE (user_id, type, masked_ref),
  CONSTRAINT chk_method_type CHECK (type IN ('credit_card', 'debit_card', 'wallet')),
  CONSTRAINT chk_method_masked_ref CHECK (
    (type = 'wallet' AND masked_ref = 'WALLET')
    OR (type IN ('credit_card', 'debit_card')
        AND masked_ref REGEXP '^[*]{4} [*]{4} [*]{4} [0-9]{4}$')
  ),
  CONSTRAINT fk_method_user FOREIGN KEY (user_id) REFERENCES `User` (user_id)
    ON DELETE CASCADE ON UPDATE CASCADE,
  UNIQUE INDEX uq_method_one_default ((CASE WHEN is_default THEN user_id END))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_turkish_ci;
