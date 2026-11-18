-- Donors and their donations
CREATE DATABASE IF NOT EXISTS acm_database;
USE acm_database;

CREATE TABLE IF NOT EXISTS donors (
  id          INT AUTO_INCREMENT PRIMARY KEY,
  name        VARCHAR(120) NOT NULL,
  donor_type  ENUM('individual','business','organization','church') NOT NULL DEFAULT 'individual',
  email       VARCHAR(120) NULL,
  phone       VARCHAR(30) NULL,
  created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS donations (
  id             INT AUTO_INCREMENT PRIMARY KEY,
  donor_id       INT NOT NULL,
  donation_date  DATE NOT NULL,
  donation_type  ENUM('money','food','supplies','other') NOT NULL DEFAULT 'money',
  amount         DECIMAL(10,2) NOT NULL DEFAULT 0 CHECK (amount >= 0),
  description    VARCHAR(255) NULL,
  FOREIGN KEY (donor_id) REFERENCES donors(id) ON DELETE CASCADE
);
