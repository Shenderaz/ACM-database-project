-- THIS IS LIKELY TO RECIEVE HEAVY CHANGES IN THE FUTURE.

-- ============================================================
-- ACM DASHBOARD
-- ACCOUNT MANAGEMENT SEED DATA
-- ============================================================
--
-- This file initializes the default account management records.
--
-- This file should only be executed through the versioned
-- database migration system.
--
-- Contributor roles receive no additional permissions
-- by default.
--
-- ============================================================

-- ============================================================
-- DATABASE ENVIRONMENT
-- ============================================================
--
-- This file operates on the currently selected database.
--
-- Database selection is handled by setup_db.py and validated
-- by run_sql_file.py.
--
-- Supported environments:
--
-- Live: acm_database
-- Testing: acm_test_database
--
-- Do not include USE, CREATE DATABASE, DDL, COMMIT or
-- ROLLBACK statements in this file.
--
-- Seed inserts and migration tracking must remain within
-- the same transaction.
--
-- ============================================================


-- ============================================================
-- DEFAULT ACCOUNT AUTHORIZATION ROLES
-- ============================================================

-- Guests are unauthenticated visitors and do not require
-- an account authorization role.

INSERT INTO roles (
    name,
    description
)
VALUES
    (
        'Attendee',
        'Registered event attendee.'
    ),
    (
        'Donor',
        'Registered ACM donor.'
    ),
    (
        'Volunteer',
        'Registered ACM volunteer.'
    ),
    (
        'Admin',
        'ACM system administrator.'
    );


-- ============================================================
-- DEFAULT SYSTEM PERMISSIONS
-- ============================================================
--
-- contributor_assignable:
--
-- TRUE  = Permission may optionally be assigned through
--         a contributor role by an authorized administrator.
--
-- FALSE = Permission cannot be inherited through
--         a contributor role.
--
-- Neither value automatically grants a permission.
--
-- ============================================================


-- Event Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'events.view_public',
        'Events',
        'View public events.',
        TRUE
    ),
    (
        'events.view_internal',
        'Events',
        'View internal event information.',
        TRUE
    ),
    (
        'events.create',
        'Events',
        'Create new events.',
        TRUE
    ),
    (
        'events.edit',
        'Events',
        'Edit existing events.',
        TRUE
    ),
    (
        'events.delete',
        'Events',
        'Delete events.',
        FALSE
    );


-- Volunteer Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'volunteers.view_own',
        'Volunteers',
        'View personal volunteer information and history.',
        TRUE
    ),
    (
        'volunteers.view_all',
        'Volunteers',
        'View authorized volunteer records.',
        FALSE
    ),
    (
        'volunteers.create',
        'Volunteers',
        'Create volunteer records.',
        TRUE
    ),
    (
        'volunteers.edit',
        'Volunteers',
        'Edit volunteer records.',
        FALSE
    ),
    (
        'volunteers.delete',
        'Volunteers',
        'Delete volunteer records.',
        FALSE
    );


-- Donor Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'donors.view_own',
        'Donors',
        'View personal donation information and history.',
        TRUE
    ),
    (
        'donors.view_all',
        'Donors',
        'View authorized donor records.',
        FALSE
    ),
    (
        'donors.create',
        'Donors',
        'Create donor records.',
        FALSE
    ),
    (
        'donors.edit',
        'Donors',
        'Edit donor records.',
        FALSE
    ),
    (
        'donors.delete',
        'Donors',
        'Delete donor records.',
        FALSE
    );


-- Grant Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'grants.manage',
        'Grants',
        'View and manage grant information.',
        FALSE
    );


-- Attendee Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'attendees.view_own',
        'Attendees',
        'View personal attendance information and history.',
        TRUE
    ),
    (
        'attendees.view_all',
        'Attendees',
        'View authorized attendee records.',
        FALSE
    ),
    (
        'attendees.create',
        'Attendees',
        'Create attendee records.',
        TRUE
    ),
    (
        'attendees.edit',
        'Attendees',
        'Edit attendee records.',
        FALSE
    ),
    (
        'attendees.delete',
        'Attendees',
        'Delete attendee records.',
        FALSE
    );


-- Inventory Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'inventory.view',
        'Inventory',
        'View inventory records.',
        TRUE
    ),
    (
        'inventory.create',
        'Inventory',
        'Create inventory items.',
        TRUE
    ),
    (
        'inventory.edit',
        'Inventory',
        'Edit inventory items.',
        TRUE
    ),
    (
        'inventory.delete',
        'Inventory',
        'Delete inventory items.',
        FALSE
    ),
    (
        'inventory.allocate',
        'Inventory',
        'Allocate inventory to events.',
        TRUE
    ),
    (
        'inventory.manage_categories',
        'Inventory',
        'Create and manage inventory categories.',
        TRUE
    );


-- Statistics Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'statistics.view_public',
        'Statistics',
        'View public statistics.',
        TRUE
    ),
    (
        'statistics.view_internal',
        'Statistics',
        'View internal organizational statistics.',
        FALSE
    ),
    (
        'statistics.export',
        'Statistics',
        'Export statistical information.',
        FALSE
    );


-- User Profile Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'profile.view_own',
        'Profile',
        'View personal account profile.',
        FALSE
    ),
    (
        'profile.edit_own',
        'Profile',
        'Edit personal account profile.',
        FALSE
    );


-- User Preferences Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'preferences.view_own',
        'Preferences',
        'View personal account preferences.',
        FALSE
    ),
    (
        'preferences.edit_own',
        'Preferences',
        'Edit personal account preferences.',
        FALSE
    );


-- User Management Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'users.manage',
        'Administration',
        'Access User Management and view user accounts.',
        FALSE
    ),
    (
        'users.approve',
        'Administration',
        'Approve account applications.',
        FALSE
    ),
    (
        'users.reject',
        'Administration',
        'Reject account applications.',
        FALSE
    ),
    (
        'users.suspend',
        'Administration',
        'Suspend user accounts.',
        FALSE
    ),
    (
        'users.restore',
        'Administration',
        'Restore suspended or disabled user accounts.',
        FALSE
    ),
    (
        'users.restrict',
        'Administration',
        'Manage participation restrictions and blacklists.',
        FALSE
    ),
    (
        'users.assign_roles',
        'Administration',
        'Assign and remove account authorization roles.',
        FALSE
    ),
    (
        'users.manage_permissions',
        'Administration',
        'Manage individual account permission overrides.',
        FALSE
    ),
    (
        'users.reset_password',
        'Administration',
        'Initiate secure user password resets.',
        FALSE
    ),
    (
        'users.disable',
        'Administration',
        'Disable user accounts.',
        FALSE
    ),
    (
        'users.delete',
        'Administration',
        'Delete user accounts subject to data retention rules.',
        FALSE
    );


-- Contributor Role Management Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'contributors.manage_roles',
        'Administration',
        'Create, edit and deactivate contributor roles.',
        FALSE
    ),
    (
        'contributors.assign_roles',
        'Administration',
        'Assign contributor roles and designate primary roles.',
        FALSE
    ),
    (
        'contributors.manage_permissions',
        'Administration',
        'Configure optional contributor role permissions.',
        FALSE
    );


-- Audit Log Permissions --

INSERT INTO permissions (
    name,
    module,
    description,
    contributor_assignable
)
VALUES
    (
        'audit.view',
        'Administration',
        'View administrative audit logs.',
        FALSE
    );


-- ============================================================
-- DEFAULT ACCOUNT ROLE PERMISSIONS
-- ============================================================
--
-- Account authorization roles determine default system access.
--
-- Individual permissions may later be customized through
-- User Management.
--
-- Contributor role permissions are managed separately.
--
-- Users may participate as volunteers, donors and attendees
-- independently of their account authorization roles.
--
-- ============================================================


-- Administrator Default Permissions --
-- Administrators receive all initially defined permissions.

INSERT INTO role_permissions (
    role_id,
    permission_id
)
SELECT
    r.id,
    p.id
FROM roles r
CROSS JOIN permissions p
WHERE r.name = 'Admin';


-- Volunteer Default Permissions --
--
-- Volunteers receive access to applicable operational pages,
-- personal volunteer history, personal donation history,
-- personal attendance history, and authorized statistics.
--
-- Volunteers may attend events without volunteering.
--
-- Volunteers may also donate without being assigned the
-- Donor account authorization role.
--
-- Volunteer, donation and attendance histories are tracked
-- independently and may overlap.
--
-- Grant information and administrative account management
-- are excluded from default volunteer access.

INSERT INTO role_permissions (
    role_id,
    permission_id
)
SELECT
    r.id,
    p.id
FROM roles r
CROSS JOIN permissions p
WHERE r.name = 'Volunteer'
AND p.name IN (
    'events.view_public',
    'events.view_internal',

    'volunteers.view_own',

    'donors.view_own',
    'donors.view_all',

    'attendees.view_own',
    'attendees.view_all',

    'inventory.view',

    'statistics.view_public',
    'statistics.view_internal',

    'profile.view_own',
    'profile.edit_own',

    'preferences.view_own',
    'preferences.edit_own'
);


-- Donor Default Permissions --
--
-- Donors receive access to public events, personal donation
-- history, public statistics and account settings.

INSERT INTO role_permissions (
    role_id,
    permission_id
)
SELECT
    r.id,
    p.id
FROM roles r
CROSS JOIN permissions p
WHERE r.name = 'Donor'
AND p.name IN (
    'events.view_public',

    'donors.view_own',

    'statistics.view_public',

    'profile.view_own',
    'profile.edit_own',

    'preferences.view_own',
    'preferences.edit_own'
);


-- Attendee Default Permissions --
--
-- Attendees receive access to public events, personal
-- attendance history, public statistics and account settings.

INSERT INTO role_permissions (
    role_id,
    permission_id
)
SELECT
    r.id,
    p.id
FROM roles r
CROSS JOIN permissions p
WHERE r.name = 'Attendee'
AND p.name IN (
    'events.view_public',

    'attendees.view_own',

    'statistics.view_public',

    'profile.view_own',
    'profile.edit_own',

    'preferences.view_own',
    'preferences.edit_own'
);


-- ============================================================
-- DEFAULT CONTRIBUTOR CATEGORIES
-- ============================================================
--
-- ACM maintains four distinct programs and one separate
-- administrative and organizational support category.
--
-- Contributor categories are independent of event_types.
--
-- ============================================================

INSERT INTO contributor_categories (
    name,
    category_type,
    description
)
VALUES
    (
        'Community Events',
        'Program',
        'Community events and associated volunteer activities.'
    ),
    (
        'Free Markets',
        'Program',
        'Free market events and associated volunteer activities.'
    ),
    (
        'Community Cupboards',
        'Program',
        'Community pantry network and associated operations.'
    ),
    (
        'Community Garden',
        'Program',
        'Community gardening and cultivation activities.'
    ),
    (
        'Administration & Organizational Support',
        'Administration',
        'Administrative and organizational support across all four programs.'
    );


-- ============================================================
-- DEFAULT CONTRIBUTOR ROLES
-- ============================================================
--
-- Contributor roles are primarily organizational.
--
-- Staffing classifications:
--
-- Single:
-- One designated person per applicable event or program.
--
-- Multiple:
-- One or more people may fill the role as needed, with no
-- fixed minimum or maximum staffing capacity encoded.
--
-- Staffing classifications do not restrict the number of
-- registered users who may hold a contributor role.
--
-- Users may hold multiple contributor roles simultaneously.
-- Primary role designation is optional.
--
-- Additional contributor role permissions are not assigned
-- by default.
--
-- ============================================================


-- Community Events & Free Markets --
--
-- These two distinct programs share the same ten
-- contributor role definitions.

INSERT INTO contributor_roles (
    name,
    staffing_type,
    description,
    staffing_notes
)
VALUES
    (
        'Event Support - Setup',
        'Multiple',
        'Prepare the event space, stations, supplies and resources before opening.',
        NULL
    ),
    (
        'Event Support - Takedown',
        'Multiple',
        'Clean up, dismantle stations, pack supplies and restore the space.',
        NULL
    ),
    (
        'Kitchen Manager',
        'Single',
        'Oversee kitchen operations, food preparation and coordination of cooks.',
        NULL
    ),
    (
        'Buffet Manager',
        'Single',
        'Arrange food, maintain safe serving temperatures, oversee serving flow and coordinate refills.',
        'Designated single role per applicable event.'
    ),
    (
        'Primary Greeter',
        'Single',
        'Staff the entrance, welcome guests and provide initial guidance.',
        'Designated door position. Floating greeters provide additional support.'
    ),
    (
        'Floating Greeters',
        'Multiple',
        'Welcome and assist guests throughout the event as needed.',
        'Additional greeters supporting the primary greeter.'
    ),
    (
        'Floater',
        'Multiple',
        'Handle miscellaneous tasks and errands so stationed volunteers can remain in place.',
        'Typically one per event, but additional floaters may be assigned as needed.'
    ),
    (
        'Transport Volunteers',
        'Multiple',
        'Move food, supplies and other resources between locations as needed.',
        'Assigned as needed.'
    ),
    (
        'Servers',
        'Multiple',
        'Serve food and assist with meal distribution.',
        NULL
    ),
    (
        'Cooks',
        'Multiple',
        'Prepare and cook meals for community events.',
        NULL
    );


-- Community Cupboards --
-- Pantry Network

INSERT INTO contributor_roles (
    name,
    staffing_type,
    description,
    staffing_notes
)
VALUES
    (
        'Community Cupboards Manager',
        'Single',
        'Oversee the pantry network, coordinate activities and support its ongoing operation.',
        NULL
    ),
    (
        'Community Cupboards Maintenance',
        'Single',
        'Coordinate repairs, painting and upkeep, including community participation and painting events.',
        NULL
    );


-- Community Garden --

INSERT INTO contributor_roles (
    name,
    staffing_type,
    description,
    staffing_notes
)
VALUES
    (
        'Garden Planners',
        'Multiple',
        'Plan garden layout, planting, seasonal activities and resource needs.',
        NULL
    ),
    (
        'Weeding & Pest Control',
        'Multiple',
        'Manage weeds and pests to support healthy garden growth.',
        NULL
    ),
    (
        'Watering & Plant Cultivation',
        'Multiple',
        'Water, tend and monitor plants; share responsibility for plant care and cultivation.',
        NULL
    );


-- Administration & Organizational Support --
--
-- These roles support the organization across all four
-- programs and are separate from account authorization roles.
--
-- Holding an administrative contributor role does not
-- automatically grant Admin account authorization.

INSERT INTO contributor_roles (
    name,
    staffing_type,
    description,
    staffing_notes
)
VALUES
    (
        'Social Media Manager',
        'Single',
        'Oversee social media strategy, content and publishing.',
        NULL
    ),
    (
        'Social Media Support',
        'Multiple',
        'Assist with content creation, posting and outreach.',
        NULL
    ),
    (
        'Bookkeeping / Treasurer',
        'Single',
        'Maintain financial records and oversee bookkeeping and treasury responsibilities.',
        NULL
    ),
    (
        'Grant Writers',
        'Multiple',
        'Identify grant opportunities and prepare funding applications.',
        NULL
    ),
    (
        'Funding Directors',
        'Multiple',
        'Develop and coordinate funding and fundraising efforts.',
        NULL
    ),
    (
        'Core Volunteers',
        'Multiple',
        'Meet regularly and actively contribute to program planning, development, coordination and implementation. Carry shared responsibility for advancing community impact from concept to completion.',
        NULL
    );


-- ============================================================
-- CONTRIBUTOR ROLE CATEGORY ASSIGNMENTS
-- ============================================================
--
-- Associates contributor roles with their applicable
-- programs or administrative category.
--
-- Database IDs are retrieved dynamically to avoid
-- hardcoded foreign key values.
--
-- ============================================================


-- Community Events & Free Markets Role Assignments --

INSERT INTO contributor_role_categories (
    contributor_role_id,
    category_id
)
SELECT
    cr.id,
    cc.id
FROM contributor_roles cr
CROSS JOIN contributor_categories cc
WHERE cc.name IN (
    'Community Events',
    'Free Markets'
)
AND cr.name IN (
    'Event Support - Setup',
    'Event Support - Takedown',
    'Kitchen Manager',
    'Buffet Manager',
    'Primary Greeter',
    'Floating Greeters',
    'Floater',
    'Transport Volunteers',
    'Servers',
    'Cooks'
);


-- Community Cupboards Role Assignments --

INSERT INTO contributor_role_categories (
    contributor_role_id,
    category_id
)
SELECT
    cr.id,
    cc.id
FROM contributor_roles cr
CROSS JOIN contributor_categories cc
WHERE cc.name = 'Community Cupboards'
AND cr.name IN (
    'Community Cupboards Manager',
    'Community Cupboards Maintenance'
);


-- Community Garden Role Assignments --

INSERT INTO contributor_role_categories (
    contributor_role_id,
    category_id
)
SELECT
    cr.id,
    cc.id
FROM contributor_roles cr
CROSS JOIN contributor_categories cc
WHERE cc.name = 'Community Garden'
AND cr.name IN (
    'Garden Planners',
    'Weeding & Pest Control',
    'Watering & Plant Cultivation'
);


-- Administration & Organizational Support Role Assignments --

INSERT INTO contributor_role_categories (
    contributor_role_id,
    category_id
)
SELECT
    cr.id,
    cc.id
FROM contributor_roles cr
CROSS JOIN contributor_categories cc
WHERE cc.name = 'Administration & Organizational Support'
AND cr.name IN (
    'Social Media Manager',
    'Social Media Support',
    'Bookkeeping / Treasurer',
    'Grant Writers',
    'Funding Directors',
    'Core Volunteers'
);


-- ============================================================
-- CONTRIBUTOR ROLE PERMISSIONS
-- ============================================================
--
-- The contributor_role_permissions table is intentionally
-- left empty.
--
-- No predefined contributor role receives additional
-- system permissions by default.
--
-- Authorized administrators may configure optional
-- permissions through the user_management page.
--
-- Both primary and secondary contributor roles may
-- grant explicitly configured permissions to assigned users.
--
-- Primary role designation does not affect permission
-- priority or account authorization.
--
-- ============================================================


-- ============================================================
-- USER CONTRIBUTOR ROLE ASSIGNMENTS
-- ============================================================
--
-- The user_contributor_roles table is intentionally
-- left empty.
--
-- Contributor roles must be assigned through User Management.
--
-- Users may have:
--
-- No contributor roles.
-- One or more secondary contributor roles.
-- One primary contributor role.
-- One primary role and multiple secondary roles.
--
-- Primary role designation is optional.
--
-- ============================================================


-- ============================================================
-- INDIVIDUAL USER PERMISSIONS
-- ============================================================
--
-- The user_permissions table is intentionally left empty.
--
-- Individual permission overrides may be configured through
-- User Management by authorized administrators.
--
-- An explicit individual permission override takes priority
-- over inherited account and contributor role permissions,
-- subject to account status and security restrictions.
--
-- ============================================================


-- ============================================================
-- INITIAL ADMINISTRATOR ACCOUNT
-- ============================================================
--
-- No administrator account is created by this SQL file.
--
-- The initial administrator will be created through a
-- separate Python setup script using secure password hashing.
--
-- No default passwords or account credentials are stored
-- in this file.
--
-- ============================================================


-- ============================================================
-- END OF ACCOUNT MANAGEMENT SEED DATA
-- ============================================================
