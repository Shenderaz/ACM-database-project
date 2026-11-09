CREATE DATABASE IF NOT EXISTS acm_database;

USE acm_database;

-- Remove when all sql files are finished. Use schema.sql instead.
CREATE DATABASE IF NOT EXISTS acm_database;
USE acm_database;


CREATE TABLE IF NOT EXISTS event_types (
  id   INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(60) NOT NULL,
  slug VARCHAR(30) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS events (
  id               INT AUTO_INCREMENT PRIMARY KEY,
  type_id          INT NOT NULL,
  location         VARCHAR(120) NOT NULL,
  event_date       DATE NOT NULL,
  status           ENUM('upcoming','completed','cancelled') NOT NULL DEFAULT 'upcoming',
  attendance       INT NULL,
  volunteers       INT NOT NULL DEFAULT 0,
  volunteer_hours  INT NOT NULL DEFAULT 0,
  impact           TEXT NULL,
  FOREIGN KEY (type_id) REFERENCES event_types(id)
);

-- Event Types Table--
-- In progress
CREATE TABLE IF NOT EXISTS event_types (
    special_event  INT NOT NULL,
    free_market    INT NOT NULL,
    food_sharing   INT NOT NULL,
    friends_giving INT NOT NULL,
    gardening_event INT NOT NULL,

);



