CREATE DATABASE IF NOT EXISTS acm_database;

USE acm_database;


-- Event Types Table --
CREATE TABLE IF NOT EXISTS event_types (
  id   INT AUTO_INCREMENT PRIMARY KEY,   
  name VARCHAR(60) NOT NULL,
  slug VARCHAR(30) NOT NULL UNIQUE      -- alternate key used in URLs/CSS
);

-- Stores the different event categories
-- Each type has a unique ID that multiple events can reference using type_id.
INSERT IGNORE INTO event_types (name, slug) VALUES
  ('Free Market',     'free-market'),      
  ('Gardening',       'gardening'),       
  ('Food Sharing',    'food-sharing'),    
  ('Friendsgiving',   'friendsgiving'),    
  ('Winter Solstice', 'winter-solstice'), 
  ('Special Event',   'special-event');   


-- Events Table --
CREATE TABLE IF NOT EXISTS events (
  id               INT AUTO_INCREMENT PRIMARY KEY,  
  type_id          INT NOT NULL,                     -- FK -> event_types.id
  location         VARCHAR(120) NOT NULL,
  event_date       DATE NOT NULL,
  status           ENUM('upcoming','completed','cancelled') NOT NULL DEFAULT 'upcoming',
  attendance       INT NULL,
  volunteers       INT NOT NULL DEFAULT 0,
  volunteer_hours  INT NOT NULL DEFAULT 0,
  impact           TEXT NULL,
  FOREIGN KEY (type_id) REFERENCES event_types(id)
);

