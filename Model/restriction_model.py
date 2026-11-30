
from dataclasses import dataclass
from datetime import datetime, timezone

from Model.user_model import User, user_cursor
from Model.role_model import Role
from Model.permission_model import Permission


# ============================================================
# RESTRICTION CONFIGURATION
# ============================================================

RESTRICTION_TYPES = (
    "Donor",
    "Volunteer",
    "Attendee",
    "All"
)

TARGET_TYPES = {
    "User": ("users", "user_id"),
    "Donor": ("donors", "donor_id"),
    "Volunteer": ("volunteers", "volunteer_id"),
    "Attendee": ("attendees", "attendee_id")
}

RESTRICTION_COLUMNS = """
    pr.id,
    pr.user_id,
    pr.donor_id,
    pr.volunteer_id,
    pr.attendee_id,
    pr.restriction_type,
    pr.reason,
    pr.notes,
    pr.restricted_by,
    pr.start_date,
    pr.expiration_date,
    pr.is_active,
    pr.revoked_by,
    pr.revoked_at
"""

EFFECTIVE_RESTRICTION_FILTER = """
    pr.is_active = TRUE
    AND pr.revoked_at IS NULL
    AND pr.start_date <= UTC_TIMESTAMP()
    AND (
        pr.expiration_date IS NULL
        OR pr.expiration_date > UTC_TIMESTAMP()
    )
"""

RESTRICTION_STATUS_EXPRESSION = """
    CASE
        WHEN pr.revoked_at IS NOT NULL
            THEN 'Revoked'
        WHEN pr.is_active = FALSE
            THEN 'Inactive'
        WHEN pr.expiration_date IS NOT NULL
             AND pr.expiration_date <= UTC_TIMESTAMP()
            THEN 'Expired'
        WHEN pr.start_date > UTC_TIMESTAMP()
            THEN 'Scheduled'
        ELSE 'Active'
    END
"""


# ============================================================
# PERSON RESTRICTION MODEL
# ============================================================

@dataclass
class PersonRestriction:

    restriction_type: str
    reason: str

    user_id: int | None = None
    donor_id: int | None = None
    volunteer_id: int | None = None
    attendee_id: int | None = None

    notes: str | None = None

    start_date: datetime | None = None
    expiration_date: datetime | None = None

    id: int | None = None

    # ========================================================
    # VALIDATION
    # ========================================================

    @staticmethod
    def validate_id(value):

        if type(value) is not int or value <= 0:

            raise ValueError(
                "Invalid restriction or target ID."
            )

        return value

    @staticmethod
    def validate_restriction_type(restriction_type):

        if restriction_type not in RESTRICTION_TYPES:

            raise ValueError(
                "Invalid restriction type."
            )

        return restriction_type

    @staticmethod
    def validate_target_type(target_type):

        if (
            not isinstance(target_type, str)
            or target_type not in TARGET_TYPES
        ):

            raise ValueError(
                "Invalid restriction target type."
            )

        return target_type

    @staticmethod
    def validate_text(
        value,
        field_name,
        required=False
    ):

        if value is None:

            if required:

                raise ValueError(
                    f"{field_name} is required."
                )

            return None

        if not isinstance(value, str):

            raise ValueError(
                f"{field_name} must be a string."
            )

        value = value.strip()

        if not value:

            if required:

                raise ValueError(
                    f"{field_name} is required."
                )

            return None

        if len(value) > 10000:

            raise ValueError(
                f"{field_name} cannot exceed "
                "10000 characters."
            )

        return value

    @staticmethod
    def validate_datetime(value, field_name):

        if value is None:
            return None

        if isinstance(value, str):

            try:

                value = datetime.fromisoformat(
                    value
                )

            except ValueError as error:

                raise ValueError(
                    f"Invalid {field_name}."
                ) from error

        if not isinstance(value, datetime):

            raise ValueError(
                f"{field_name} must be a datetime."
            )

        # Convert timezone-aware values to UTC.
        # Naive datetime values are interpreted as UTC.

        if value.utcoffset() is not None:

            value = value.astimezone(
                timezone.utc
            ).replace(tzinfo=None)

        if value.year < 1000:

            raise ValueError(
                f"Invalid {field_name} year."
            )

        return value.replace(microsecond=0)

    @staticmethod
    def validate_boolean(value, field_name):

        if isinstance(value, bool):
            return value

        if type(value) is int and value in (0, 1):
            return bool(value)

        raise ValueError(
            f"{field_name} must be True or False."
        )

    def get_target(self):
        """
        Return the single target associated with
        this restriction.
        """

        targets = [
            ("User", self.user_id),
            ("Donor", self.donor_id),
            ("Volunteer", self.volunteer_id),
            ("Attendee", self.attendee_id)
        ]

        selected_targets = [
            (target_type, target_id)
            for target_type, target_id in targets
            if target_id is not None
        ]

        if len(selected_targets) != 1:

            raise ValueError(
                "A restriction must reference "
                "exactly one person or user account."
            )

        target_type, target_id = selected_targets[0]

        self.validate_id(target_id)

        return target_type, target_id

    def validate(self):

        self.get_target()

        self.restriction_type = (
            self.validate_restriction_type(
                self.restriction_type
            )
        )

        self.reason = self.validate_text(
            self.reason,
            "Restriction reason",
            required=True
        )

        self.notes = self.validate_text(
            self.notes,
            "Restriction notes"
        )

        self.start_date = self.validate_datetime(
            self.start_date,
            "start date"
        )

        self.expiration_date = self.validate_datetime(
            self.expiration_date,
            "expiration date"
        )

        if (
            self.start_date is not None
            and self.expiration_date is not None
            and self.expiration_date <= self.start_date
        ):

            raise ValueError(
                "Expiration date must be after "
                "the restriction start date."
            )

    # ========================================================
    # ADMINISTRATIVE SECURITY
    # ========================================================

    @staticmethod
    def _authorize(cursor, actor_id):
        """
        Require an active administrator with the
        effective users.restrict permission.
        """

        User.validate_user_id(actor_id)

        admin_role_id = Role._lock_admin_guard(
            cursor
        )

        accounts = Role._lock_accounts(
            cursor,
            [actor_id]
        )

        Role._require_active_admin(
            cursor,
            actor_id,
            accounts,
            admin_role_id
        )

        permission_id = Permission._get_permission_id(
            cursor,
            "users.restrict"
        )

        cursor.execute("""
            SELECT is_allowed
            FROM user_permissions
            WHERE user_id = %s
              AND permission_id = %s
            FOR UPDATE
        """, (
            actor_id,
            permission_id
        ))

        override = cursor.fetchone()

        if override is not None:

            if not bool(override[0]):

                raise PermissionError(
                    "Restriction management access denied."
                )

            return True

        cursor.execute("""
            SELECT rp.role_id
            FROM user_roles ur
            JOIN role_permissions rp
              ON rp.role_id = ur.role_id
            WHERE ur.user_id = %s
              AND rp.permission_id = %s
            LIMIT 1
            FOR UPDATE
        """, (
            actor_id,
            permission_id
        ))

        if cursor.fetchone() is None:

            raise PermissionError(
                "Restriction management access denied."
            )

        return True

    # ========================================================
    # TARGET MANAGEMENT
    # ========================================================

    @staticmethod
    def _lock_target(
        cursor,
        target_type,
        target_id
    ):

        PersonRestriction.validate_target_type(
            target_type
        )

        PersonRestriction.validate_id(
            target_id
        )

        table_name, _ = TARGET_TYPES[target_type]

        # Table names originate exclusively from
        # the fixed TARGET_TYPES allowlist.

        cursor.execute(f"""
            SELECT id
            FROM `{table_name}`
            WHERE id = %s
            FOR UPDATE
        """, (
            target_id,
        ))

        if cursor.fetchone() is None:

            raise ValueError(
                "Restriction target not found."
            )

    # ========================================================
    # CREATE RESTRICTION
    # ========================================================

    def save(
        self,
        restricted_by,
        connection
    ):
        """
        Create a temporary, scheduled or indefinite
        person restriction.

        Audit logging must be performed by the Logic
        layer using the same database transaction.
        """

        if self.id is not None:

            raise ValueError(
                "This restriction already exists."
            )

        self.validate()

        Role._require_transaction(
            connection
        )

        target_type, target_id = self.get_target()

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            self._authorize(
                cursor,
                restricted_by
            )

            self._lock_target(
                cursor,
                target_type,
                target_id
            )

            # --------------------------------------------
            # Retrieve current database UTC time
            # --------------------------------------------

            cursor.execute("""
                SELECT UTC_TIMESTAMP()
            """)

            current_time = cursor.fetchone()[0]

            start_date = (
                self.start_date
                if self.start_date is not None
                else current_time
            )

            if self.expiration_date is not None:

                if self.expiration_date <= start_date:

                    raise ValueError(
                        "Expiration date must be after "
                        "the restriction start date."
                    )

                if self.expiration_date <= current_time:

                    raise ValueError(
                        "A new restriction cannot "
                        "already be expired."
                    )

            # --------------------------------------------
            # Insert restriction
            # --------------------------------------------

            cursor.execute("""
                INSERT INTO person_restrictions (
                    user_id,
                    donor_id,
                    volunteer_id,
                    attendee_id,
                    restriction_type,
                    reason,
                    notes,
                    restricted_by,
                    start_date,
                    expiration_date,
                    is_active
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    TRUE
                )
            """, (
                self.user_id,
                self.donor_id,
                self.volunteer_id,
                self.attendee_id,
                self.restriction_type,
                self.reason,
                self.notes,
                restricted_by,
                start_date,
                self.expiration_date
            ))

            restriction_id = cursor.lastrowid

        self.id = restriction_id
        self.start_date = start_date

        return self.id

    # ========================================================
    # RESTRICTION CREATION HELPER
    # ========================================================

    @staticmethod
    def create(
        target_type,
        target_id,
        restriction_type,
        reason,
        restricted_by,
        connection,
        notes=None,
        start_date=None,
        expiration_date=None
    ):

        PersonRestriction.validate_target_type(
            target_type
        )

        PersonRestriction.validate_id(
            target_id
        )

        _, target_column = TARGET_TYPES[target_type]

        restriction = PersonRestriction(
            restriction_type=restriction_type,
            reason=reason,
            notes=notes,
            start_date=start_date,
            expiration_date=expiration_date,
            **{
                target_column: target_id
            }
        )

        restriction.save(
            restricted_by=restricted_by,
            connection=connection
        )

        return restriction

    # ========================================================
    # RETRIEVE RESTRICTION BY ID
    # ========================================================

    @staticmethod
    def get_by_id(
        restriction_id,
        connection=None
    ):

        PersonRestriction.validate_id(
            restriction_id
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {RESTRICTION_COLUMNS},
                    {RESTRICTION_STATUS_EXPRESSION}
                        AS restriction_status
                FROM person_restrictions pr
                WHERE pr.id = %s
            """, (
                restriction_id,
            ))

            return cursor.fetchone()

    # ========================================================
    # RESTRICTION SEARCH FILTERS
    # ========================================================

    @staticmethod
    def _build_filters(
        target_type=None,
        target_id=None,
        restriction_type=None,
        restriction_status=None
    ):

        conditions = []
        parameters = []

        if target_type is not None:

            PersonRestriction.validate_target_type(
                target_type
            )

            _, target_column = TARGET_TYPES[
                target_type
            ]

            if target_id is None:

                conditions.append(
                    f"pr.`{target_column}` IS NOT NULL"
                )

            else:

                PersonRestriction.validate_id(
                    target_id
                )

                conditions.append(
                    f"pr.`{target_column}` = %s"
                )

                parameters.append(
                    target_id
                )

        elif target_id is not None:

            raise ValueError(
                "Target type is required "
                "when specifying a target ID."
            )

        if restriction_type is not None:

            PersonRestriction.validate_restriction_type(
                restriction_type
            )

            conditions.append(
                "pr.restriction_type = %s"
            )

            parameters.append(
                restriction_type
            )

        if restriction_status is not None:

            valid_statuses = (
                "Active",
                "Scheduled",
                "Expired",
                "Revoked",
                "Inactive"
            )

            if restriction_status not in valid_statuses:

                raise ValueError(
                    "Invalid restriction status."
                )

            conditions.append(f"""
                (
                    {RESTRICTION_STATUS_EXPRESSION}
                ) = %s
            """)

            parameters.append(
                restriction_status
            )

        where_clause = ""

        if conditions:

            where_clause = (
                " WHERE "
                + " AND ".join(conditions)
            )

        return where_clause, parameters

    # ========================================================
    # RETRIEVE ALL RESTRICTIONS
    # ========================================================

    @staticmethod
    def get_all(
        target_type=None,
        target_id=None,
        restriction_type=None,
        restriction_status=None,
        limit=100,
        offset=0,
        connection=None
    ):

        if type(limit) is not int or not 1 <= limit <= 500:

            raise ValueError(
                "Limit must be between 1 and 500."
            )

        if type(offset) is not int or offset < 0:

            raise ValueError(
                "Invalid pagination offset."
            )

        where_clause, parameters = (
            PersonRestriction._build_filters(
                target_type,
                target_id,
                restriction_type,
                restriction_status
            )
        )

        parameters.extend([
            limit,
            offset
        ])

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {RESTRICTION_COLUMNS},

                    {RESTRICTION_STATUS_EXPRESSION}
                        AS restriction_status,

                    CASE
                        WHEN pr.user_id IS NOT NULL
                            THEN 'User'
                        WHEN pr.donor_id IS NOT NULL
                            THEN 'Donor'
                        WHEN pr.volunteer_id IS NOT NULL
                            THEN 'Volunteer'
                        WHEN pr.attendee_id IS NOT NULL
                            THEN 'Attendee'
                    END AS target_type,

                    COALESCE(
                        pr.user_id,
                        pr.donor_id,
                        pr.volunteer_id,
                        pr.attendee_id
                    ) AS target_id,

                    creator.username
                        AS restricted_by_username,

                    revoker.username
                        AS revoked_by_username

                FROM person_restrictions pr

                LEFT JOIN users creator
                  ON creator.id = pr.restricted_by

                LEFT JOIN users revoker
                  ON revoker.id = pr.revoked_by

                {where_clause}

                ORDER BY
                    pr.start_date DESC,
                    pr.id DESC

                LIMIT %s OFFSET %s
            """, tuple(parameters))

            return cursor.fetchall()

    # ========================================================
    # RESTRICTION COUNTS
    # ========================================================

    @staticmethod
    def count(
        target_type=None,
        target_id=None,
        restriction_type=None,
        restriction_status=None,
        connection=None
    ):

        where_clause, parameters = (
            PersonRestriction._build_filters(
                target_type,
                target_id,
                restriction_type,
                restriction_status
            )
        )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT COUNT(*)
                FROM person_restrictions pr
                {where_clause}
            """, tuple(parameters))

            return cursor.fetchone()[0]

    @staticmethod
    def count_active(connection=None):

        return PersonRestriction.count(
            restriction_status="Active",
            connection=connection
        )

    @staticmethod
    def get_status_counts(connection=None):

        counts = {
            "Active": 0,
            "Scheduled": 0,
            "Expired": 0,
            "Revoked": 0,
            "Inactive": 0
        }

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {RESTRICTION_STATUS_EXPRESSION}
                        AS restriction_status,
                    COUNT(*)
                FROM person_restrictions pr
                GROUP BY restriction_status
            """)

            for status, count in cursor.fetchall():

                counts[status] = count

        return counts

    # ========================================================
    # DIRECT TARGET RESTRICTION HISTORY
    # ========================================================

    @staticmethod
    def get_target_restrictions(
        target_type,
        target_id,
        active_only=False,
        connection=None
    ):

        PersonRestriction.validate_target_type(
            target_type
        )

        PersonRestriction.validate_id(
            target_id
        )

        active_only = (
            PersonRestriction.validate_boolean(
                active_only,
                "Active only"
            )
        )

        _, target_column = TARGET_TYPES[target_type]

        active_filter = ""

        if active_only:

            active_filter = (
                f" AND ({EFFECTIVE_RESTRICTION_FILTER})"
            )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {RESTRICTION_COLUMNS},
                    {RESTRICTION_STATUS_EXPRESSION}
                        AS restriction_status
                FROM person_restrictions pr
                WHERE pr.`{target_column}` = %s
                {active_filter}
                ORDER BY
                    pr.start_date DESC,
                    pr.id DESC
            """, (
                target_id,
            ))

            return cursor.fetchall()

    # ========================================================
    # LINKED ACCOUNT RESTRICTIONS
    # ========================================================

    @staticmethod
    def _build_user_scope(user_id):
        """
        Include direct account restrictions and
        restrictions from all linked person records.
        """

        User.validate_user_id(user_id)

        scope = """
            (
                pr.user_id = %s

                OR EXISTS (
                    SELECT 1
                    FROM donors d
                    WHERE d.id = pr.donor_id
                      AND d.user_id = %s
                )

                OR EXISTS (
                    SELECT 1
                    FROM volunteers v
                    WHERE v.id = pr.volunteer_id
                      AND v.user_id = %s
                )

                OR EXISTS (
                    SELECT 1
                    FROM attendees a
                    WHERE a.id = pr.attendee_id
                      AND a.user_id = %s
                )
            )
        """

        parameters = [
            user_id,
            user_id,
            user_id,
            user_id
        ]

        return scope, parameters

    @staticmethod
    def get_user_restrictions(
        user_id,
        active_only=False,
        connection=None
    ):

        scope, parameters = (
            PersonRestriction._build_user_scope(
                user_id
            )
        )

        active_only = (
            PersonRestriction.validate_boolean(
                active_only,
                "Active only"
            )
        )

        active_filter = ""

        if active_only:

            active_filter = (
                f" AND ({EFFECTIVE_RESTRICTION_FILTER})"
            )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {RESTRICTION_COLUMNS},
                    {RESTRICTION_STATUS_EXPRESSION}
                        AS restriction_status
                FROM person_restrictions pr
                WHERE {scope}
                {active_filter}
                ORDER BY
                    pr.start_date DESC,
                    pr.id DESC
            """, tuple(parameters))

            return cursor.fetchall()

    @staticmethod
    def get_active_user_restrictions(
        user_id,
        connection=None
    ):

        return PersonRestriction.get_user_restrictions(
            user_id,
            active_only=True,
            connection=connection
        )

    # ========================================================
    # EFFECTIVE USER RESTRICTION CHECK
    # ========================================================

    @staticmethod
    def is_user_restricted(
        user_id,
        restriction_type,
        connection=None
    ):
        """
        Check whether a user is restricted from the
        requested participation category.

        An All restriction applies to every category.

        Checking All specifically tests for a blanket
        restriction, not merely any restriction.
        """

        restriction_type = (
            PersonRestriction.validate_restriction_type(
                restriction_type
            )
        )

        scope, parameters = (
            PersonRestriction._build_user_scope(
                user_id
            )
        )

        parameters.append(
            restriction_type
        )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT EXISTS (
                    SELECT 1
                    FROM person_restrictions pr
                    WHERE {scope}
                      AND ({EFFECTIVE_RESTRICTION_FILTER})
                      AND pr.restriction_type
                          IN (%s, 'All')
                )
            """, tuple(parameters))

            return bool(cursor.fetchone()[0])

    # ========================================================
    # EFFECTIVE PERSON RESTRICTION CHECK
    # ========================================================

    @staticmethod
    def is_person_restricted(
        target_type,
        target_id,
        restriction_type=None,
        connection=None
    ):
        """
        Check a person record and, when linked, its
        registered account and other linked records.

        Unlinked records are evaluated directly.
        """

        PersonRestriction.validate_target_type(
            target_type
        )

        PersonRestriction.validate_id(
            target_id
        )

        if restriction_type is None:

            restriction_type = (
                "All"
                if target_type == "User"
                else target_type
            )

        restriction_type = (
            PersonRestriction.validate_restriction_type(
                restriction_type
            )
        )

        if target_type == "User":

            return PersonRestriction.is_user_restricted(
                target_id,
                restriction_type,
                connection=connection
            )

        table_name, target_column = TARGET_TYPES[
            target_type
        ]

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT user_id
                FROM `{table_name}`
                WHERE id = %s
            """, (
                target_id,
            ))

            target = cursor.fetchone()

            if target is None:

                raise ValueError(
                    "Restriction target not found."
                )

            linked_user_id = target[0]

            conditions = [
                f"pr.`{target_column}` = %s"
            ]

            parameters = [
                target_id
            ]

            if linked_user_id is not None:

                user_scope, user_parameters = (
                    PersonRestriction._build_user_scope(
                        linked_user_id
                    )
                )

                conditions.append(
                    user_scope
                )

                parameters.extend(
                    user_parameters
                )

            scope = " OR ".join(
                conditions
            )

            parameters.append(
                restriction_type
            )

            cursor.execute(f"""
                SELECT EXISTS (
                    SELECT 1
                    FROM person_restrictions pr
                    WHERE ({scope})
                      AND ({EFFECTIVE_RESTRICTION_FILTER})
                      AND pr.restriction_type
                          IN (%s, 'All')
                )
            """, tuple(parameters))

            return bool(cursor.fetchone()[0])

    # ========================================================
    # PARTICIPATION RESTRICTION SUMMARY
    # ========================================================

    @staticmethod
    def get_user_restriction_summary(
        user_id,
        connection=None
    ):

        restrictions = (
            PersonRestriction.get_active_user_restrictions(
                user_id,
                connection=connection
            )
        )

        restriction_types = {
            restriction["restriction_type"]
            for restriction in restrictions
        }

        blanket_restriction = (
            "All" in restriction_types
        )

        return {
            "Donor": (
                blanket_restriction
                or "Donor" in restriction_types
            ),
            "Volunteer": (
                blanket_restriction
                or "Volunteer" in restriction_types
            ),
            "Attendee": (
                blanket_restriction
                or "Attendee" in restriction_types
            ),
            "All": blanket_restriction,
            "has_restrictions": bool(restrictions),
            "active_restriction_count": len(
                restrictions
            )
        }

    # ========================================================
    # REVOKE RESTRICTION
    # ========================================================

    @staticmethod
    def revoke(
        restriction_id,
        revoked_by,
        connection
    ):
        """
        Revoke a restriction without deleting its
        historical record.

        The revocation reason should be recorded in
        the audit log by the Logic layer.
        """

        PersonRestriction.validate_id(
            restriction_id
        )

        User.validate_user_id(
            revoked_by
        )

        Role._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            PersonRestriction._authorize(
                cursor,
                revoked_by
            )

            cursor.execute("""
                SELECT
                    is_active,
                    revoked_at
                FROM person_restrictions
                WHERE id = %s
                FOR UPDATE
            """, (
                restriction_id,
            ))

            restriction = cursor.fetchone()

            if restriction is None:
                return False

            if (
                not bool(restriction[0])
                or restriction[1] is not None
            ):

                return False

            cursor.execute("""
                UPDATE person_restrictions
                SET
                    is_active = FALSE,
                    revoked_by = %s,
                    revoked_at = UTC_TIMESTAMP()
                WHERE id = %s
                  AND is_active = TRUE
                  AND revoked_at IS NULL
            """, (
                revoked_by,
                restriction_id
            ))

            return cursor.rowcount == 1


# ============================================================
# END OF PERSON RESTRICTION MODEL
# ============================================================
