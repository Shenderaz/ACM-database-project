-- ============================================================
-- ACM DASHBOARD DATABASE SCHEMA
-- ============================================================
--
-- Database creation and selection are managed by setup_db.py.
--
-- Supported database environments:
--     Live: acm_database
--     Testing: acm_test_database
--
-- All table definitions operate on the currently selected database.
--
-- Do not include CREATE DATABASE or USE statements here.
--
-- ============================================================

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
  ('Community Events', 'community-events');


-- Events Table --
CREATE TABLE IF NOT EXISTS events (
  id               INT AUTO_INCREMENT PRIMARY KEY,  
  type_id          INT NOT NULL,                     -- FK -> event_types.id
  location         VARCHAR(120) NOT NULL,
  event_date       DATE NOT NULL,
  status           ENUM('upcoming','active','completed','cancelled') NOT NULL DEFAULT 'upcoming',
  attendance       INT NULL,
  volunteers       INT NOT NULL DEFAULT 0,
  event_budget     DECIMAL(10,2) NOT NULL DEFAULT 0.00,
  volunteers_needed INT NOT NULL DEFAULT 0,
  volunteer_hours  INT NOT NULL DEFAULT 0,
  impact           TEXT NULL,
  FOREIGN KEY (type_id) REFERENCES event_types(id),

-- Financial information
    money_donated        DECIMAL(10,2) NOT NULL DEFAULT 0.00
                         CHECK (money_donated >= 0),

    current_budget       DECIMAL(10,2) NOT NULL DEFAULT 0.00
                         CHECK (current_budget >= 0),

    current_costs        DECIMAL(10,2) NOT NULL DEFAULT 0.00
                         CHECK (current_costs >= 0),

    total_donation_count INT NOT NULL DEFAULT 0
                         CHECK (total_donation_count >= 0),

    -- Food and dietary information
    dietary_restrictions TEXT NULL,
    food_preferences     TEXT NULL
);


-- Donors table
CREATE TABLE IF NOT EXISTS donors (
  id                  INT AUTO_INCREMENT PRIMARY KEY,
  fullname            VARCHAR(150) NOT NULL,
  email               VARCHAR(255) NULL,
  phone               VARCHAR(20)  NULL,
  preferred_contact   ENUM('email','phone') NOT NULL,
  amount_donated      DECIMAL(15,2) NOT NULL DEFAULT 0.00,
  last_donation_date  DATE NULL,
  grant_awarded       INT NOT NULL DEFAULT 0,
  resources_donated   TEXT NULL,
  status              ENUM('active','lapsed') NOT NULL DEFAULT 'active'

);

-- Donations table --
-- One row per gift, so the Donors page can total donations by week, month, and quarter.
-- Adding a donation also updates donors.amount_donated and last_donation_date.
CREATE TABLE IF NOT EXISTS donations (
  id             INT AUTO_INCREMENT PRIMARY KEY,
  donor_id       INT NOT NULL,
  donation_date  DATE NOT NULL,
  donation_type  ENUM('money','food','supplies','other') NOT NULL DEFAULT 'money',
  amount         DECIMAL(10,2) NOT NULL DEFAULT 0 CHECK (amount >= 0),
  description    VARCHAR(255) NULL,
  FOREIGN KEY (donor_id) REFERENCES donors(id) ON DELETE CASCADE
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
  name                VARCHAR(150) NULL,
  email               VARCHAR(255) NULL,
  phone               VARCHAR(20)  NULL,
  preferred_contact   ENUM('email','phone') NOT NULL,
  age                 INT NULL,
  gender              VARCHAR(20) NULL,
  entry_type          ENUM('Staff Entry', 'Survey') NOT NULL,
  volunteer_interest  BOOLEAN NOT NULL DEFAULT FALSE,
  first_shared_at     DATE NULL
);


-- Inventory Table --

CREATE TABLE IF NOT EXISTS inventory (
    id INT AUTO_INCREMENT PRIMARY KEY,
    item_code VARCHAR(20) NOT NULL UNIQUE,
    donor_id INT NULL,
    item_name VARCHAR(150) NOT NULL,

    -- Supports multiple categories per item
    category JSON NOT NULL,

    inventory_type ENUM('donated', 'general')
        NOT NULL DEFAULT 'donated',

    stock_type ENUM('reusable', 'consumable')
        NULL,

    quantity INT NOT NULL DEFAULT 1
        CHECK (quantity >= 0),

    item_condition ENUM('New', 'Good', 'Fair', 'Poor')
        NOT NULL DEFAULT 'Good',

    date_received DATE NULL,
    notes TEXT NULL,

    FOREIGN KEY (donor_id)
        REFERENCES donors(id)
        ON DELETE SET NULL
);


-- Event Inventory Table --

CREATE TABLE IF NOT EXISTS event_inventory (
    id INT AUTO_INCREMENT PRIMARY KEY,

    event_id INT NOT NULL,
    inventory_id INT NOT NULL,

    quantity_allocated INT NOT NULL DEFAULT 0
        CHECK (quantity_allocated >= 0),

    quantity_distributed INT NOT NULL DEFAULT 0
        CHECK (quantity_distributed >= 0),

    quantity_returned INT NOT NULL DEFAULT 0
        CHECK (quantity_returned >= 0),

    quantity_consumed INT NOT NULL DEFAULT 0
        CHECK (quantity_consumed >= 0),

    UNIQUE KEY uq_event_inventory (
        event_id,
        inventory_id
    ),

    CONSTRAINT chk_event_inventory_distribution CHECK (
        quantity_distributed <= quantity_allocated
    ),

    FOREIGN KEY (event_id)
        REFERENCES events(id)
        ON DELETE CASCADE,

    FOREIGN KEY (inventory_id)
        REFERENCES inventory(id)
        ON DELETE CASCADE
);


-- ============================================================
-- ACCOUNT MANAGEMENT SYSTEM
-- ============================================================


-- Users Table --

CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,

    username VARCHAR(100) NOT NULL UNIQUE,
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,

    account_status ENUM(
        'Pending',
        'Active',
        'Suspended',
        'Rejected',
        'Disabled'
    ) NOT NULL DEFAULT 'Pending',

    email_verified_at DATETIME NULL,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    last_login DATETIME NULL,

    approved_by INT NULL,
    approved_at DATETIME NULL,

    FOREIGN KEY (approved_by)
        REFERENCES users(id)
        ON DELETE SET NULL
);


-- User Profiles Table --

CREATE TABLE IF NOT EXISTS user_profiles (
    id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL UNIQUE,

    first_name VARCHAR(100) NOT NULL,
    last_name VARCHAR(100) NOT NULL,

    phone VARCHAR(30) NULL,
    phone_verified_at DATETIME NULL,
    date_of_birth DATE NULL,
    gender VARCHAR(50) NULL DEFAULT NULL,
    CONSTRAINT chk_user_profile_gender
    CHECK (
        gender IN (
            'Male',
            'Female',
            'Non-binary',
            'Prefer not to say'
        )
    ),

    volunteer_interest BOOLEAN NOT NULL DEFAULT FALSE,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE
);


-- User Preferences Table --

CREATE TABLE IF NOT EXISTS user_preferences (
    id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL UNIQUE,

    preferred_contact ENUM(
        'Email',
        'Phone',
        'SMS',
        'None'
    ) NOT NULL DEFAULT 'Email',

    -- Notification preferences
    email_notifications BOOLEAN NOT NULL DEFAULT FALSE,
    sms_notifications BOOLEAN NOT NULL DEFAULT FALSE,
    event_notifications BOOLEAN NOT NULL DEFAULT FALSE,
    in_app_notifications BOOLEAN NOT NULL DEFAULT TRUE,

    -- Dashboard preferences
    theme VARCHAR(30) NOT NULL DEFAULT 'Default',
    default_page VARCHAR(100) NOT NULL DEFAULT 'events',

    -- Interface preference only; does not grant admin access
    admin_view_enabled BOOLEAN NOT NULL DEFAULT FALSE,

    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE
);


-- ============================================================
-- ACCOUNT ROLES AND AUTHORIZATION
-- ============================================================


-- Account Roles Table --

CREATE TABLE IF NOT EXISTS roles (
    id INT AUTO_INCREMENT PRIMARY KEY,

    name VARCHAR(50) NOT NULL UNIQUE,
    description TEXT NULL
);


-- User Roles Table --
-- Allows users to have multiple account authorization roles.

CREATE TABLE IF NOT EXISTS user_roles (
    user_id INT NOT NULL,
    role_id INT NOT NULL,

    assigned_by INT NULL,
    assigned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (user_id, role_id),

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    FOREIGN KEY (role_id)
        REFERENCES roles(id)
        ON DELETE CASCADE,

    FOREIGN KEY (assigned_by)
        REFERENCES users(id)
        ON DELETE SET NULL
);


-- Permissions Table --

CREATE TABLE IF NOT EXISTS permissions (
    id INT AUTO_INCREMENT PRIMARY KEY,

    name VARCHAR(100) NOT NULL UNIQUE,
    module VARCHAR(50) NOT NULL,
    description TEXT NULL,

    -- Determines whether a permission is eligible
    -- for assignment through a contributor role.
    -- Does not automatically grant the permission.
    contributor_assignable BOOLEAN NOT NULL DEFAULT FALSE
);


-- Role Permissions Table --
-- Defines default access for account authorization roles.

CREATE TABLE IF NOT EXISTS role_permissions (
    role_id INT NOT NULL,
    permission_id INT NOT NULL,

    PRIMARY KEY (role_id, permission_id),

    FOREIGN KEY (role_id)
        REFERENCES roles(id)
        ON DELETE CASCADE,

    FOREIGN KEY (permission_id)
        REFERENCES permissions(id)
        ON DELETE CASCADE
);


-- User Permissions Table --
-- Stores individual account permission overrides.
-- TRUE  = Explicitly grant permission.
-- FALSE = Explicitly deny permission.
-- No record = Inherit permissions from assigned roles.

CREATE TABLE IF NOT EXISTS user_permissions (
    user_id INT NOT NULL,
    permission_id INT NOT NULL,

    is_allowed BOOLEAN NOT NULL DEFAULT TRUE,

    modified_by INT NULL,
    modified_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (user_id, permission_id),

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    FOREIGN KEY (permission_id)
        REFERENCES permissions(id)
        ON DELETE CASCADE,

    FOREIGN KEY (modified_by)
        REFERENCES users(id)
        ON DELETE SET NULL
);


-- ============================================================
-- CONTRIBUTOR ORGANIZATION
-- ============================================================


-- Contributor Categories Table --
-- Stores the four distinct programs and the separate
-- Administration & Organizational Support category.

CREATE TABLE IF NOT EXISTS contributor_categories (
    id INT AUTO_INCREMENT PRIMARY KEY,

    name VARCHAR(100) NOT NULL UNIQUE,

    category_type ENUM(
        'Program',
        'Administration'
    ) NOT NULL DEFAULT 'Program',

    description TEXT NULL,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);


-- Contributor Roles Table --
-- Stores predefined and administrator-created contributor roles.
-- Contributor roles are primarily used for organization,
-- classification, searching and filtering.

CREATE TABLE IF NOT EXISTS contributor_roles (
    id INT AUTO_INCREMENT PRIMARY KEY,

    name VARCHAR(100) NOT NULL UNIQUE,

    -- Single: One designated person per applicable
    -- event or program.
    --
    -- Multiple: No fixed minimum or maximum staffing
    -- capacity encoded.
    --
    -- Staffing classifications do not limit the number
    -- of users globally assigned to a contributor role.

    staffing_type ENUM(
        'Single',
        'Multiple'
    ) NOT NULL DEFAULT 'Multiple',

    -- Role responsibilities
    description TEXT NULL,

    -- Additional staffing guidance
    staffing_notes TEXT NULL,

    -- Inactive roles cannot receive new assignments
    -- or provide inherited system permissions.
    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP
);


-- Contributor Role Categories Table --
-- Allows contributor roles to belong to multiple programs.
-- Community Events and Free Markets share role definitions
-- without requiring duplicate contributor roles.

CREATE TABLE IF NOT EXISTS contributor_role_categories (
    contributor_role_id INT NOT NULL,
    category_id INT NOT NULL,

    PRIMARY KEY (contributor_role_id, category_id),

    FOREIGN KEY (contributor_role_id)
        REFERENCES contributor_roles(id)
        ON DELETE CASCADE,

    FOREIGN KEY (category_id)
        REFERENCES contributor_categories(id)
        ON DELETE CASCADE
);


-- User Contributor Roles Table --
-- Allows users to have multiple contributor roles.
-- A user may optionally have one primary contributor role
-- and any number of secondary contributor roles.

CREATE TABLE IF NOT EXISTS user_contributor_roles (
    user_id INT NOT NULL,
    contributor_role_id INT NOT NULL,

    -- Primary role designation is optional.
    -- FALSE indicates a secondary contributor role.
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,

    -- Automatically generated column used to enforce
    -- a maximum of one primary contributor role per user.
    primary_user_id INT GENERATED ALWAYS AS (
        CASE
            WHEN is_primary = TRUE THEN user_id
            ELSE NULL
        END
    ) VIRTUAL,

    assigned_by INT NULL,
    assigned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (user_id, contributor_role_id),

    UNIQUE KEY uq_primary_contributor_role (
        primary_user_id
    ),

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    FOREIGN KEY (contributor_role_id)
        REFERENCES contributor_roles(id)
        ON DELETE CASCADE,

    FOREIGN KEY (assigned_by)
        REFERENCES users(id)
        ON DELETE SET NULL
);


-- Contributor Role Permissions Table --
-- Stores optional additional system permissions associated
-- with contributor roles.
--
-- Contributor roles receive no special permissions by default.
-- Additional permissions must be explicitly configured by
-- authorized administrators through User Management.
--
-- Both primary and secondary contributor roles may provide
-- additional permissions.
--
-- Primary designation does not affect authorization priority.

CREATE TABLE IF NOT EXISTS contributor_role_permissions (
    contributor_role_id INT NOT NULL,
    permission_id INT NOT NULL,

    assigned_by INT NULL,
    assigned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (contributor_role_id, permission_id),

    FOREIGN KEY (contributor_role_id)
        REFERENCES contributor_roles(id)
        ON DELETE CASCADE,

    FOREIGN KEY (permission_id)
        REFERENCES permissions(id)
        ON DELETE CASCADE,

    FOREIGN KEY (assigned_by)
        REFERENCES users(id)
        ON DELETE SET NULL
);


-- ============================================================
-- ACCOUNT ADMINISTRATION
-- ============================================================


-- Account Applications Table --
-- Stores Volunteer applications and administrative reviews.
--
-- Attendee and Donor accounts are self-service and do not
-- require administrative approval.
--
-- Volunteer is the only authorization role that users
-- may submit an application for.
--
-- Admin roles cannot be requested through applications.
-- Admin roles must be assigned by authorized administrators.
--
-- Existing users may apply to become Volunteers without
-- losing their existing account access.

CREATE TABLE IF NOT EXISTS account_applications (
    id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,

    -- Authorization role being requested
    requested_role_id INT NOT NULL,

    application_status ENUM(
        'Pending',
        'Approved',
        'Rejected'
    ) NOT NULL DEFAULT 'Pending',

    application_notes TEXT NULL,

    reviewed_by INT NULL,
    review_notes TEXT NULL,

    submitted_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at DATETIME NULL,

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    CONSTRAINT fk_application_requested_role
        FOREIGN KEY (requested_role_id)
        REFERENCES roles(id)
        ON DELETE RESTRICT,

    FOREIGN KEY (reviewed_by)
        REFERENCES users(id)
        ON DELETE SET NULL,

    INDEX idx_application_status (
        application_status
    ),

    INDEX idx_application_requested_role (
        requested_role_id
    ),

    INDEX idx_application_user_role_status (
        user_id,
        requested_role_id,
        application_status
    )
);



-- Person Restrictions Table --
-- Centralized participation restriction and blacklist system.
--
-- Supports registered users and individuals without accounts.
-- Each restriction must reference exactly one target record.
--
-- Participation restrictions are independent of account
-- suspension and system authorization.

CREATE TABLE IF NOT EXISTS person_restrictions (
    id INT AUTO_INCREMENT PRIMARY KEY,

    -- Restriction target
    user_id INT NULL,
    donor_id INT NULL,
    volunteer_id INT NULL,
    attendee_id INT NULL,

    restriction_type ENUM(
        'Donor',
        'Volunteer',
        'Attendee',
        'All'
    ) NOT NULL,

    reason TEXT NOT NULL,
    notes TEXT NULL,

    restricted_by INT NULL,

    start_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expiration_date DATETIME NULL,

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    -- Restriction removal information
    revoked_by INT NULL,
    revoked_at DATETIME NULL,

    FOREIGN KEY (user_id)
        REFERENCES users(id),

    FOREIGN KEY (donor_id)
        REFERENCES donors(id),

    FOREIGN KEY (volunteer_id)
        REFERENCES volunteers(id),

    FOREIGN KEY (attendee_id)
        REFERENCES attendees(id),

    FOREIGN KEY (restricted_by)
        REFERENCES users(id)
        ON DELETE SET NULL,

    FOREIGN KEY (revoked_by)
        REFERENCES users(id)
        ON DELETE SET NULL,

    -- Ensure exactly one restriction target is selected.
    CONSTRAINT chk_restriction_target CHECK (
        (user_id IS NOT NULL) +
        (donor_id IS NOT NULL) +
        (volunteer_id IS NOT NULL) +
        (attendee_id IS NOT NULL) = 1
    ),

    -- Expiration is optional for indefinite restrictions.
    CONSTRAINT chk_restriction_dates CHECK (
        expiration_date IS NULL
        OR expiration_date > start_date
    ),

    INDEX idx_restriction_active (
        is_active,
        restriction_type
    )
);


-- Audit Logs Table --
-- Records administrative actions and important system changes.
--
-- Passwords, password hashes and security tokens must never
-- be stored in audit logs.

CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,

    performed_by INT NULL,
    target_user_id INT NULL,

    action VARCHAR(100) NOT NULL,
    entity_type VARCHAR(50) NOT NULL,
    entity_id BIGINT NULL,

    old_values JSON NULL,
    new_values JSON NULL,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (performed_by)
        REFERENCES users(id)
        ON DELETE SET NULL,

    FOREIGN KEY (target_user_id)
        REFERENCES users(id)
        ON DELETE SET NULL,

    INDEX idx_audit_action (
        action
    ),

    INDEX idx_audit_created_at (
        created_at
    ),

    INDEX idx_audit_entity (
        entity_type,
        entity_id
    )
);


-- ============================================================
-- EVENT ENGAGEMENT AND NOTIFICATIONS
-- ============================================================


-- User Event Preferences Table --
-- Allows registered users to select multiple preferred
-- event types from the existing event_types table.

CREATE TABLE IF NOT EXISTS user_event_preferences (
    user_id INT NOT NULL,
    event_type_id INT NOT NULL,

    -- Allows users to select preferred event types without
    -- necessarily receiving notifications about them.
    notify_enabled BOOLEAN NOT NULL DEFAULT TRUE,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (user_id, event_type_id),

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    FOREIGN KEY (event_type_id)
        REFERENCES event_types(id)
        ON DELETE CASCADE
);

-- Individual event subscription overrides --
-- No row means inherit the event category preference.

CREATE TABLE IF NOT EXISTS user_event_subscriptions (
    user_id INT NOT NULL,
    event_id INT NOT NULL,
    notify_enabled BOOLEAN NOT NULL,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,

    PRIMARY KEY (user_id, event_id),

    CONSTRAINT fk_event_subscription_user
        FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    CONSTRAINT fk_event_subscription_event
        FOREIGN KEY (event_id)
        REFERENCES events(id)
        ON DELETE CASCADE,

    CONSTRAINT chk_event_subscription_enabled
        CHECK (notify_enabled IN (0, 1))
) ENGINE=InnoDB;

-- Notifications Table --
-- Stores notification content for registered users.
--
-- Notifications may be displayed within the ACM Dashboard,
-- delivered through external channels, or both.
--
-- External-only notifications must not appear in the
-- dashboard notification center.

CREATE TABLE IF NOT EXISTS notifications (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,
    event_id INT NULL,

    title VARCHAR(150) NOT NULL,
    message TEXT NOT NULL,
    notification_type VARCHAR(50) NOT NULL,

    -- Determines whether this notification appears
    -- within the dashboard notification center.
    in_app_visible BOOLEAN NOT NULL DEFAULT TRUE,

    -- In-app notification read status.
    is_read BOOLEAN NOT NULL DEFAULT FALSE,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    read_at DATETIME NULL DEFAULT NULL,

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    FOREIGN KEY (event_id)
        REFERENCES events(id)
        ON DELETE SET NULL,

    -- Enforce valid notification visibility values.
    CONSTRAINT chk_notification_visibility CHECK (
        in_app_visible IN (0, 1)
    ),

    -- Read notifications require a reading timestamp.
    -- Unread notifications must not have one.
    CONSTRAINT chk_notification_read_status CHECK (
        (
            is_read = FALSE
            AND read_at IS NULL
        )
        OR (
            is_read = TRUE
            AND read_at IS NOT NULL
            AND read_at >= created_at
        )
    ),

    -- External-only notifications cannot be marked
    -- as read within the dashboard.
    CONSTRAINT chk_notification_external_read CHECK (
        in_app_visible = TRUE
        OR is_read = FALSE
    ),

    -- Supports notification history retrieval.
    INDEX idx_user_notification_history (
        user_id,
        in_app_visible,
        created_at,
        id
    ),

    -- Supports unread counts and unread filtering.
    INDEX idx_user_notifications (
        user_id,
        in_app_visible,
        is_read,
        created_at,
        id
    )
);


-- Notification Deliveries Table --
-- Tracks notification delivery through external
-- communication channels.
--
-- Supports delivery attempts, scheduled retries,
-- background worker claims and cancellation.
--
-- Sent indicates acceptance by the external provider.
-- It does not guarantee that the recipient has read
-- or received the message.
--
-- Passwords, security tokens and sensitive provider
-- credentials must never be stored in this table.

CREATE TABLE IF NOT EXISTS notification_deliveries (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,

    notification_id BIGINT NOT NULL,

    -- External communication channel.
    channel ENUM(
        'Email',
        'SMS'
    ) NOT NULL,

    -- Current delivery lifecycle status.
    delivery_status ENUM(
        'Pending',
        'Processing',
        'Sent',
        'Failed',
        'Cancelled'
    ) NOT NULL DEFAULT 'Pending',

    -- Number of delivery attempts initiated.
    attempt_count INT NOT NULL DEFAULT 0,

    -- Delivery timestamps.
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    last_attempt_at DATETIME NULL DEFAULT NULL,

    -- NULL indicates that no retry is currently scheduled.
    next_attempt_at DATETIME NULL DEFAULT NULL,

    sent_at DATETIME NULL DEFAULT NULL,

    cancelled_at DATETIME NULL DEFAULT NULL,

    -- Background worker coordination.
    processing_started_at DATETIME NULL DEFAULT NULL,

    -- Identifies the current delivery claim.
    claim_token CHAR(64)
        CHARACTER SET ascii
        COLLATE ascii_bin
        NULL DEFAULT NULL,

    -- Optional identifier returned by the provider.
    provider_message_id VARCHAR(255) NULL DEFAULT NULL,

    -- Sanitized delivery failure information.
    error_message TEXT NULL,

    FOREIGN KEY (notification_id)
        REFERENCES notifications(id)
        ON DELETE CASCADE,

    -- Only one delivery record per notification
    -- and external communication channel.
    CONSTRAINT uq_notification_delivery_channel UNIQUE (
        notification_id,
        channel
    ),

    -- Attempt counts cannot be negative.
    CONSTRAINT chk_delivery_attempt_count CHECK (
        attempt_count >= 0
    ),

    -- Attempt timestamps must not precede creation.
    CONSTRAINT chk_delivery_attempt_timestamp CHECK (
        last_attempt_at IS NULL
        OR last_attempt_at >= created_at
    ),

    -- Scheduled retries must follow creation and,
    -- when available, the most recent attempt.
    CONSTRAINT chk_delivery_retry_timestamp CHECK (
        next_attempt_at IS NULL
        OR (
            next_attempt_at >= created_at
            AND (
                last_attempt_at IS NULL
                OR next_attempt_at >= last_attempt_at
            )
        )
    ),

    -- Only pending or failed deliveries may have
    -- a scheduled delivery or retry.
    CONSTRAINT chk_delivery_retry_status CHECK (
        next_attempt_at IS NULL
        OR delivery_status IN (
            'Pending',
            'Failed'
        )
    ),

    -- Processing deliveries require an active claim.
    -- Other delivery statuses must not retain claims.
    CONSTRAINT chk_delivery_processing CHECK (
        (
            delivery_status = 'Processing'
            AND processing_started_at IS NOT NULL
            AND processing_started_at >= created_at
            AND claim_token IS NOT NULL
            AND CHAR_LENGTH(claim_token) = 64
        )
        OR (
            delivery_status != 'Processing'
            AND processing_started_at IS NULL
            AND claim_token IS NULL
        )
    ),

    -- Only sent deliveries may have a sent timestamp.
    CONSTRAINT chk_delivery_sent_status CHECK (
        (
            delivery_status = 'Sent'
            AND sent_at IS NOT NULL
            AND sent_at >= created_at
        )
        OR (
            delivery_status != 'Sent'
            AND sent_at IS NULL
        )
    ),

    -- Only cancelled deliveries may have a
    -- cancellation timestamp.
    CONSTRAINT chk_delivery_cancelled_status CHECK (
        (
            delivery_status = 'Cancelled'
            AND cancelled_at IS NOT NULL
            AND cancelled_at >= created_at
        )
        OR (
            delivery_status != 'Cancelled'
            AND cancelled_at IS NULL
        )
    ),

    -- Supports delivery queue and retry selection.
    INDEX idx_delivery_status (
        delivery_status,
        next_attempt_at,
        id
    ),

    -- Supports detection of abandoned worker claims.
    INDEX idx_delivery_processing (
        delivery_status,
        processing_started_at
    ),

    -- Supports channel-specific delivery queries.
    INDEX idx_delivery_channel_status (
        channel,
        delivery_status,
        next_attempt_at
    ),

    -- Supports provider response reconciliation.
    INDEX idx_delivery_provider_message (
        channel,
        provider_message_id
    )
);


-- ============================================================
-- ACCOUNT SECURITY
-- ============================================================


-- Password Reset Tokens Table --
-- Stores hashed, temporary, single-use password reset tokens.
-- Original password reset tokens must never be stored.

CREATE TABLE IF NOT EXISTS password_reset_tokens (
    id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,

    token_hash VARCHAR(255) NOT NULL UNIQUE,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at DATETIME NOT NULL,
    used_at DATETIME NULL,
    invalidated_at DATETIME NULL DEFAULT NULL,

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    CONSTRAINT chk_password_reset_expiration CHECK (
        expires_at > created_at
    ),

    -- A token cannot be both consumed and invalidated.
    CONSTRAINT chk_password_reset_lifecycle CHECK (
        used_at IS NULL
        OR invalidated_at IS NULL
    ),

    -- A token must be consumed during its valid lifetime.
    CONSTRAINT chk_password_reset_used_at CHECK (
        used_at IS NULL
        OR (
            used_at >= created_at
            AND used_at < expires_at
        )
    ),

    -- A token cannot be invalidated before its creation.
    CONSTRAINT chk_password_reset_invalidated_at CHECK (
        invalidated_at IS NULL
        OR invalidated_at >= created_at
    ),

    INDEX idx_password_reset_expiration (
        expires_at
    )
);


-- Email Verification Tokens Table --
-- Stores hashed, temporary, single-use email verification
-- tokens.
--
-- Email verification does not automatically approve
-- an account application.

CREATE TABLE IF NOT EXISTS email_verification_tokens (
    id INT AUTO_INCREMENT PRIMARY KEY,

    user_id INT NOT NULL,

    token_hash VARCHAR(255) NOT NULL UNIQUE,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at DATETIME NOT NULL,
    used_at DATETIME NULL,
    invalidated_at DATETIME NULL DEFAULT NULL,

    FOREIGN KEY (user_id)
        REFERENCES users(id)
        ON DELETE CASCADE,

    CONSTRAINT chk_email_verification_expiration CHECK (
        expires_at > created_at
    ),

    -- A token cannot be both consumed and invalidated.
    CONSTRAINT chk_email_verification_lifecycle CHECK (
        used_at IS NULL
        OR invalidated_at IS NULL
    ),

    -- A token must be consumed during its valid lifetime.
    CONSTRAINT chk_email_verification_used_at CHECK (
        used_at IS NULL
        OR (
            used_at >= created_at
            AND used_at < expires_at
        )
    ),

    -- A token cannot be invalidated before its creation.
    CONSTRAINT chk_email_verification_invalidated_at CHECK (
        invalidated_at IS NULL
        OR invalidated_at >= created_at
    ),

    INDEX idx_email_verification_expiration (
        expires_at
    )
);
-- ============================================================
-- END OF ACCOUNT MANAGEMENT SYSTEM TABLES
-- ============================================================


-- ============================================================
-- STATISTICS
-- ============================================================

-- Stores private survey responses shown on the Statistics page.
-- Event totals are calculated from existing tables.
--
-- Each response is submitted by an attendee, volunteer or donor.
-- Links become NULL if the person or event is deleted, so the
-- response is kept.

CREATE TABLE IF NOT EXISTS contribution_surveys (
  id                         INT AUTO_INCREMENT PRIMARY KEY,
  attendee_id                INT NULL,                         -- FK -> attendees.id
  event_id                   INT NULL,                         -- FK -> events.id
  volunteer_id               INT NULL,                         -- FK -> volunteers.id
  donor_id                   INT NULL,                         -- FK -> donors.id
  contribution_type          VARCHAR(60) NOT NULL,
  preferred_volunteer_hours  VARCHAR(255) NULL,
  feedback                   TEXT NULL,
  public_acknowledgement     BOOLEAN NOT NULL DEFAULT FALSE,
  submitted_at               DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (attendee_id) REFERENCES attendees(id) ON DELETE SET NULL,
  FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE SET NULL,
  FOREIGN KEY (volunteer_id) REFERENCES volunteers(id) ON DELETE SET NULL,
  FOREIGN KEY (donor_id) REFERENCES donors(id) ON DELETE SET NULL,
  INDEX idx_survey_submitted_at (submitted_at)
);

-- ORGANIZATION SETTINGS

CREATE TABLE IF NOT EXISTS organization_settings (
    id INT NOT NULL PRIMARY KEY,

    support_email VARCHAR(255) NULL,
    support_phone VARCHAR(30) NULL,
    support_contact_visible BOOLEAN NOT NULL DEFAULT TRUE,
    support_status ENUM('Available', 'Temporarily Down', 'Unavailable') NOT NULL DEFAULT 'Available',

    updated_by INT NULL,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_organization_singleton CHECK (id = 1),

    CONSTRAINT chk_organization_contact CHECK (
        (support_email IS NOT NULL AND CHAR_LENGTH(TRIM(support_email)) > 0)
        OR (support_phone IS NOT NULL AND CHAR_LENGTH(TRIM(support_phone)) > 0)
    ),

    CONSTRAINT fk_organization_updated_by FOREIGN KEY (updated_by)
        REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB;