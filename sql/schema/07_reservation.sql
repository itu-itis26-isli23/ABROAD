-- Booked time slots. sp_create_reservation rejects a confirmed or in_progress
-- row that overlaps on the same charger or for the same vehicle. The overlap
-- check lives in that procedure because it must lock the charger and the
-- vehicle before it reads, so two bookings cannot both pass at once.
-- Owner, connector, station status, and opening hours are checked by
-- trg_reservation_bi and trg_reservation_bu.
-- Owner: Tuna Yıldız.

CREATE TABLE Reservation (
  reservation_id INT NOT NULL AUTO_INCREMENT,
  user_id INT NOT NULL,
  vehicle_id INT NOT NULL,
  point_id INT NOT NULL,
  start_time DATETIME NOT NULL,
  end_time DATETIME NOT NULL,
  status ENUM('confirmed', 'in_progress', 'completed', 'cancelled', 'no_show')
    NOT NULL DEFAULT 'confirmed',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (reservation_id),
  CONSTRAINT chk_res_time CHECK (end_time > start_time),
  CONSTRAINT fk_res_user FOREIGN KEY (user_id) REFERENCES `User` (user_id)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT fk_res_vehicle FOREIGN KEY (vehicle_id) REFERENCES Vehicle (vehicle_id)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT fk_res_point FOREIGN KEY (point_id) REFERENCES ChargingPoint (point_id)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  INDEX idx_res_point_time (point_id, start_time, end_time),
  INDEX idx_res_user_start (user_id, start_time),
  INDEX idx_res_vehicle_time (vehicle_id, start_time, end_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_turkish_ci;
