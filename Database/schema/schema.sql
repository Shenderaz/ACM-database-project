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
  ('Community Events', 'community-events')


-- Events Table --
CREATE TABLE IF NOT EXISTS events (
  id               INT AUTO_INCREMENT PRIMARY KEY,  
  type_id          INT NOT NULL,                     -- FK -> event_types.id
  location         VARCHAR(120) NOT NULL,
  event_date       DATE NOT NULL,
  status           ENUM('upcoming','active','completed','cancelled') NOT NULL DEFAULT 'upcoming',
  attendance       INT NULL,
  volunteers       INT NOT NULL DEFAULT 0,
  event_budget     INT NOT NULL DEFAULT 0,
  volunteers_needed INT NOT NULL DEFAULT 0,
  volunteer_hours  INT NOT NULL DEFAULT 0,
  impact           TEXT NULL,
  FOREIGN KEY (type_id) REFERENCES event_types(id)
);


-- Donors table
CREATE TABLE IF NOT EXISTS donors (
  id                  INT AUTO_INCREMENT PRIMARY KEY,
  fullname            VARCHAR(150) NOT NULL,
  email               VARCHAR(255) NULL,
  phone               VARCHAR(20)  NULL,
  preferred_contact   ENUM('email','phone') NOT NULL,
  amount_donated      INT NOT NULL DEFAULT 0,
  last_donation_date  DATE NULL,
  grant_awarded       INT NOT NULL DEFAULT 0,
  resources_donated   TEXT NULL,
  status              ENUM('active','lapsed') NOT NULL DEFAULT 'active'

);

-- volunteers table --
CREATE TABLE IF NOT EXISTS volunteers (
  id                  INT AUTO_INCREMENT PRIMARY KEY,
  fullname            VARCHAR(150) NOT NULL,
  email               VARCHAR(255) NULL,
  phone               VARCHAR(20)  NULL,
  preferred_contact   ENUM('email','phone') NOT NULL,
  age                 INT NULL,
  gender              VARCHAR(20) NULL,
  event_preferences   TEXT NULL,
  hours_contributed    INT NOT NULL DEFAULT 0,
  events_participated  INT NOT NULL DEFAULT 0,
  status              ENUM('active','inactive', 'pending') NOT NULL DEFAULT 'active'
);

-- Attendees Table --
CREATE TABLE IF NOT EXISTS attendees (
  id                  INT AUTO_INCREMENT PRIMARY KEY,
  personal_identifier  VARCHAR(150) NOT NULL,
  email               VARCHAR(255) NULL,
  phone               VARCHAR(20)  NULL,
  preferred_contact   ENUM('email','phone') NOT NULL,
  age                 INT NULL,
  gender              VARCHAR(20) NULL,
  entry_type          ENUM('Staff Entry', 'Survey') NOT NULL
);

