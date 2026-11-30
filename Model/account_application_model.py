
from dataclasses import dataclass

from Model.user_model import User, user_cursor
from Model.role_model import Role
from Model.permission_model import Permission


# ============================================================
# ACCOUNT APPLICATION CONFIGURATION
# ============================================================

APPLICATION_STATUSES = (
    "Pending",
    "Approved",
    "Rejected"
)

REQUESTABLE_ROLES = (
    "Volunteer",
)

APPLICATION_COLUMNS = """
    aa.id,
    aa.user_id,
    aa.requested_role_id,
    r.name AS requested_role,
    aa.application_status,
    aa.application_notes,
    aa.reviewed_by,
    aa.review_notes,
    aa.submitted_at,
    aa.reviewed_at
"""


# ============================================================
# ACCOUNT APPLICATION MODEL
# ============================================================

@dataclass
class AccountApplication:

    user_id: int

    requested_role: str = "Volunteer"

    application_notes: str | None = None

    id: int | None = None

    # ========================================================
    # VALIDATION
    # ========================================================

    @staticmethod
    def validate_application_id(application_id):

        if (
            type(application_id) is not int
            or application_id <= 0
        ):

            raise ValueError(
                "Invalid account application ID."
            )

        return application_id

    @staticmethod
    def validate_requested_role(requested_role):

        requested_role = Role.validate_role_name(
            requested_role
        )

        if requested_role not in REQUESTABLE_ROLES:

            raise ValueError(
                "Only the Volunteer role can be requested."
            )

        return requested_role

    @staticmethod
    def validate_application_status(application_status):

        if application_status not in APPLICATION_STATUSES:

            raise ValueError(
                "Invalid application status."
            )

        return application_status

    @staticmethod
    def validate_notes(
        notes,
        field_name="Notes",
        required=False
    ):

        if notes is None:

            if required:

                raise ValueError(
                    f"{field_name} are required."
                )

            return None

        if not isinstance(notes, str):

            raise ValueError(
                f"{field_name} must be a string."
            )

        notes = notes.strip()

        if not notes:

            if required:

                raise ValueError(
                    f"{field_name} are required."
                )

            return None

        if len(notes) > 10000:

            raise ValueError(
                f"{field_name} cannot exceed "
                "10000 characters."
            )

        return notes

    def validate(self):

        User.validate_user_id(self.user_id)

        self.requested_role = (
            self.validate_requested_role(
                self.requested_role
            )
        )

        self.application_notes = (
            self.validate_notes(
                self.application_notes,
                "Application notes"
            )
        )

    # ========================================================
    # SUBMIT ACCOUNT APPLICATION
    # ========================================================

    def save(self, connection=None):
        """
        Submit a Volunteer application.

        Pending registration accounts and existing active
        accounts may submit applications.

        Existing roles and pending applications are checked
        while holding the user's account lock.
        """

        if self.id is not None:

            raise ValueError(
                "This application already exists."
            )

        self.validate()

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            # --------------------------------------------
            # Lock user account
            # --------------------------------------------

            cursor.execute("""
                SELECT
                    account_status,
                    email_verified_at
                FROM users
                WHERE id = %s
                FOR UPDATE
            """, (
                self.user_id,
            ))

            user = cursor.fetchone()

            if user is None:

                raise ValueError(
                    "User account not found."
                )

            account_status = user[0]
            email_verified_at = user[1]

            if account_status not in (
                "Pending",
                "Active"
            ):

                raise PermissionError(
                    "This account cannot submit "
                    "a Volunteer application."
                )

            # --------------------------------------------
            # Existing active accounts must be verified
            # --------------------------------------------

            if (
                account_status == "Active"
                and email_verified_at is None
            ):

                raise PermissionError(
                    "Verify your email address before "
                    "submitting a Volunteer application."
                )

            # --------------------------------------------
            # Retrieve requested role
            # --------------------------------------------

            role_id = Role._get_role_id(
                cursor,
                self.requested_role
            )

            # --------------------------------------------
            # Prevent applications for existing roles
            # --------------------------------------------

            if Role._has_locked_role(
                cursor,
                self.user_id,
                role_id
            ):

                raise ValueError(
                    "This user already holds "
                    "the Volunteer role."
                )

            # --------------------------------------------
            # Prevent duplicate pending applications
            # --------------------------------------------

            cursor.execute("""
                SELECT id
                FROM account_applications
                WHERE user_id = %s
                  AND requested_role_id = %s
                  AND application_status = 'Pending'
                LIMIT 1
                FOR UPDATE
            """, (
                self.user_id,
                role_id
            ))

            if cursor.fetchone() is not None:

                raise ValueError(
                    "A pending Volunteer application "
                    "already exists for this account."
                )

            # --------------------------------------------
            # Create application
            # --------------------------------------------

            cursor.execute("""
                INSERT INTO account_applications (
                    user_id,
                    requested_role_id,
                    application_status,
                    application_notes
                )
                VALUES (
                    %s,
                    %s,
                    'Pending',
                    %s
                )
            """, (
                self.user_id,
                role_id,
                self.application_notes
            ))

            application_id = cursor.lastrowid

        self.id = application_id

        return self.id

    # ========================================================
    # APPLICATION SUBMISSION HELPER
    # ========================================================

    @staticmethod
    def submit(
        user_id,
        application_notes=None,
        connection=None
    ):
        """
        Submit a Volunteer application without exposing
        a user-selectable authorization role.
        """

        application = AccountApplication(
            user_id=user_id,
            requested_role="Volunteer",
            application_notes=application_notes
        )

        application.save(
            connection=connection
        )

        return application

    # ========================================================
    # RETRIEVE ACCOUNT APPLICATIONS
    # ========================================================

    @staticmethod
    def get_by_id(
        application_id,
        connection=None
    ):

        AccountApplication.validate_application_id(
            application_id
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {APPLICATION_COLUMNS}
                FROM account_applications aa
                JOIN roles r
                  ON r.id = aa.requested_role_id
                WHERE aa.id = %s
            """, (
                application_id,
            ))

            return cursor.fetchone()

    @staticmethod
    def get_by_user_id(
        user_id,
        application_status=None,
        connection=None
    ):

        User.validate_user_id(user_id)

        conditions = [
            "aa.user_id = %s"
        ]

        parameters = [
            user_id
        ]

        if application_status is not None:

            AccountApplication.validate_application_status(
                application_status
            )

            conditions.append(
                "aa.application_status = %s"
            )

            parameters.append(
                application_status
            )

        where_clause = " AND ".join(
            conditions
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {APPLICATION_COLUMNS}
                FROM account_applications aa
                JOIN roles r
                  ON r.id = aa.requested_role_id
                WHERE {where_clause}
                ORDER BY
                    aa.submitted_at DESC,
                    aa.id DESC
            """, tuple(parameters))

            return cursor.fetchall()

    @staticmethod
    def get_latest_application(
        user_id,
        connection=None
    ):

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {APPLICATION_COLUMNS}
                FROM account_applications aa
                JOIN roles r
                  ON r.id = aa.requested_role_id
                WHERE aa.user_id = %s
                  AND r.name = 'Volunteer'
                ORDER BY
                    aa.submitted_at DESC,
                    aa.id DESC
                LIMIT 1
            """, (
                user_id,
            ))

            return cursor.fetchone()

    @staticmethod
    def get_pending_application(
        user_id,
        connection=None
    ):

        User.validate_user_id(user_id)

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT {APPLICATION_COLUMNS}
                FROM account_applications aa
                JOIN roles r
                  ON r.id = aa.requested_role_id
                WHERE aa.user_id = %s
                  AND r.name = 'Volunteer'
                  AND aa.application_status = 'Pending'
                ORDER BY
                    aa.submitted_at DESC,
                    aa.id DESC
                LIMIT 1
            """, (
                user_id,
            ))

            return cursor.fetchone()

    @staticmethod
    def has_pending_application(
        user_id,
        connection=None
    ):

        return (
            AccountApplication.get_pending_application(
                user_id,
                connection=connection
            )
            is not None
        )

    # ========================================================
    # APPLICATION SEARCH AND FILTERING
    # ========================================================

    @staticmethod
    def _build_search_filters(
        search="",
        application_status=None,
        account_status=None
    ):

        if not isinstance(search, str):

            raise ValueError(
                "Search must be a string."
            )

        search = search.strip()

        if len(search) > 255:

            raise ValueError(
                "Search cannot exceed 255 characters."
            )

        conditions = [
            "r.name = 'Volunteer'"
        ]

        parameters = []

        if search:

            search_value = f"%{search}%"

            conditions.append("""
                (
                    u.username LIKE %s
                    OR u.email LIKE %s
                    OR up.first_name LIKE %s
                    OR up.last_name LIKE %s
                    OR CONCAT_WS(
                        ' ',
                        up.first_name,
                        up.last_name
                    ) LIKE %s
                )
            """)

            parameters.extend([
                search_value,
                search_value,
                search_value,
                search_value,
                search_value
            ])

        if application_status is not None:

            AccountApplication.validate_application_status(
                application_status
            )

            conditions.append(
                "aa.application_status = %s"
            )

            parameters.append(
                application_status
            )

        if account_status is not None:

            User.validate_account_status(
                account_status
            )

            conditions.append(
                "u.account_status = %s"
            )

            parameters.append(
                account_status
            )

        where_clause = " AND ".join(
            conditions
        )

        return where_clause, parameters

    # ========================================================
    # RETRIEVE ALL APPLICATIONS
    # ========================================================

    @staticmethod
    def get_all(
        search="",
        application_status=None,
        account_status=None,
        sort="pending_first",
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

        sort_options = {
            "pending_first": """
                CASE
                    WHEN aa.application_status = 'Pending'
                    THEN 0
                    ELSE 1
                END ASC,
                aa.submitted_at DESC,
                aa.id DESC
            """,
            "newest": """
                aa.submitted_at DESC,
                aa.id DESC
            """,
            "oldest": """
                aa.submitted_at ASC,
                aa.id ASC
            """,
            "name": """
                up.last_name ASC,
                up.first_name ASC,
                aa.id ASC
            """,
            "reviewed": """
                aa.reviewed_at DESC,
                aa.id DESC
            """
        }

        if (
            not isinstance(sort, str)
            or sort not in sort_options
        ):

            raise ValueError(
                "Invalid application sorting option."
            )

        where_clause, parameters = (
            AccountApplication._build_search_filters(
                search,
                application_status,
                account_status
            )
        )

        order_by = sort_options[sort]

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
                    {APPLICATION_COLUMNS},

                    u.username,
                    u.email,
                    u.account_status,
                    u.email_verified_at,

                    up.first_name,
                    up.last_name,

                    reviewer.username
                        AS reviewer_username,

                    reviewer_profile.first_name
                        AS reviewer_first_name,

                    reviewer_profile.last_name
                        AS reviewer_last_name

                FROM account_applications aa

                JOIN users u
                  ON u.id = aa.user_id

                JOIN roles r
                  ON r.id = aa.requested_role_id

                LEFT JOIN user_profiles up
                  ON up.user_id = u.id

                LEFT JOIN users reviewer
                  ON reviewer.id = aa.reviewed_by

                LEFT JOIN user_profiles reviewer_profile
                  ON reviewer_profile.user_id = reviewer.id

                WHERE {where_clause}

                ORDER BY {order_by}

                LIMIT %s OFFSET %s
            """, tuple(parameters))

            return cursor.fetchall()

    # ========================================================
    # APPLICATION COUNTS
    # ========================================================

    @staticmethod
    def count(
        search="",
        application_status=None,
        account_status=None,
        connection=None
    ):

        where_clause, parameters = (
            AccountApplication._build_search_filters(
                search,
                application_status,
                account_status
            )
        )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT COUNT(*)
                FROM account_applications aa

                JOIN users u
                  ON u.id = aa.user_id

                JOIN roles r
                  ON r.id = aa.requested_role_id

                LEFT JOIN user_profiles up
                  ON up.user_id = u.id

                WHERE {where_clause}
            """, tuple(parameters))

            return cursor.fetchone()[0]

    @staticmethod
    def count_pending(connection=None):

        return AccountApplication.count(
            application_status="Pending",
            connection=connection
        )

    @staticmethod
    def get_status_counts(connection=None):

        counts = {
            "Pending": 0,
            "Approved": 0,
            "Rejected": 0
        }

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute("""
                SELECT
                    aa.application_status,
                    COUNT(*)
                FROM account_applications aa
                JOIN roles r
                  ON r.id = aa.requested_role_id
                WHERE r.name = 'Volunteer'
                GROUP BY aa.application_status
            """)

            for status, count in cursor.fetchall():

                counts[status] = count

        return counts

    # ========================================================
    # INTERNAL APPLICATION REVIEW SECURITY
    # ========================================================

    @staticmethod
    def _require_reviewer(
        cursor,
        reviewer_id,
        accounts,
        admin_role_id,
        permission_name
    ):
        """
        Verify the reviewer using current, locking reads.

        Approval and rejection require their corresponding
        administrative permissions.
        """

        Role._require_active_admin(
            cursor,
            reviewer_id,
            accounts,
            admin_role_id
        )

        permission_id = Permission._get_permission_id(
            cursor,
            permission_name
        )

        cursor.execute("""
            SELECT is_allowed
            FROM user_permissions
            WHERE user_id = %s
              AND permission_id = %s
            FOR UPDATE
        """, (
            reviewer_id,
            permission_id
        ))

        override = cursor.fetchone()

        if override is not None:

            if not bool(override[0]):

                raise PermissionError(
                    "Application review access denied."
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
            reviewer_id,
            permission_id
        ))

        if cursor.fetchone() is None:

            raise PermissionError(
                "Application review access denied."
            )

        return True

    # ========================================================
    # LOCK APPLICATION FOR REVIEW
    # ========================================================

    @staticmethod
    def _lock_for_review(
        cursor,
        application_id,
        reviewer_id,
        permission_name
    ):
        """
        Acquire the administrative guard, lock accounts,
        and retrieve the current application state.
        """

        admin_role_id = Role._lock_admin_guard(
            cursor
        )

        # --------------------------------------------
        # Identify the application owner
        # --------------------------------------------

        cursor.execute("""
            SELECT user_id
            FROM account_applications
            WHERE id = %s
        """, (
            application_id,
        ))

        application_owner = cursor.fetchone()

        if application_owner is None:

            raise ValueError(
                "Account application not found."
            )

        user_id = application_owner[0]

        if user_id == reviewer_id:

            raise PermissionError(
                "Users cannot review their own "
                "Volunteer applications."
            )

        # --------------------------------------------
        # Lock applicant and reviewer accounts
        # --------------------------------------------

        accounts = Role._lock_accounts(
            cursor,
            [user_id, reviewer_id]
        )

        AccountApplication._require_reviewer(
            cursor,
            reviewer_id,
            accounts,
            admin_role_id,
            permission_name
        )

        # --------------------------------------------
        # Retrieve current application
        # --------------------------------------------

        cursor.execute("""
            SELECT
                aa.user_id,
                aa.requested_role_id,
                aa.application_status,
                r.name
            FROM account_applications aa
            JOIN roles r
              ON r.id = aa.requested_role_id
            WHERE aa.id = %s
            FOR UPDATE
        """, (
            application_id,
        ))

        application = cursor.fetchone()

        if application is None:

            raise ValueError(
                "Account application not found."
            )

        if application[0] != user_id:

            raise RuntimeError(
                "Application ownership mismatch."
            )

        if application[3] != "Volunteer":

            raise PermissionError(
                "Only Volunteer applications "
                "can be reviewed."
            )

        if application[2] != "Pending":

            raise ValueError(
                "This application has already "
                "been reviewed."
            )

        return {
            "user_id": user_id,
            "requested_role_id": application[1],
            "account_status": accounts[user_id]
        }

    # ========================================================
    # APPROVE VOLUNTEER APPLICATION
    # ========================================================

    @staticmethod
    def approve(
        application_id,
        reviewed_by,
        connection,
        review_notes=None
    ):
        """
        Approve a Volunteer application and assign the role.

        New pending accounts are activated.
        Existing active accounts retain their current status.

        All changes must occur within one shared transaction.
        """

        AccountApplication.validate_application_id(
            application_id
        )

        User.validate_user_id(reviewed_by)

        review_notes = AccountApplication.validate_notes(
            review_notes,
            "Review notes"
        )

        Role._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            application = (
                AccountApplication._lock_for_review(
                    cursor,
                    application_id,
                    reviewed_by,
                    "users.approve"
                )
            )

            user_id = application["user_id"]

            role_id = application["requested_role_id"]

            account_status = application["account_status"]

            if account_status not in (
                "Pending",
                "Active"
            ):

                raise PermissionError(
                    "Applications belonging to inactive "
                    "accounts cannot be approved."
                )

            # --------------------------------------------
            # Require verified email before approval
            # --------------------------------------------

            cursor.execute("""
                SELECT email_verified_at
                FROM users
                WHERE id = %s
                FOR UPDATE
            """, (
                user_id,
            ))

            verification = cursor.fetchone()

            if (
                verification is None
                or verification[0] is None
            ):

                raise PermissionError(
                    "The applicant must verify their "
                    "email address before approval."
                )

            # --------------------------------------------
            # Prevent duplicate role assignment
            # --------------------------------------------

            if Role._has_locked_role(
                cursor,
                user_id,
                role_id
            ):

                raise ValueError(
                    "The applicant already holds "
                    "the Volunteer role."
                )

            # --------------------------------------------
            # Record application approval
            # --------------------------------------------

            cursor.execute("""
                UPDATE account_applications
                SET
                    application_status = 'Approved',
                    reviewed_by = %s,
                    review_notes = %s,
                    reviewed_at = UTC_TIMESTAMP()
                WHERE id = %s
                  AND application_status = 'Pending'
            """, (
                reviewed_by,
                review_notes,
                application_id
            ))

            if cursor.rowcount != 1:

                raise RuntimeError(
                    "Unable to approve application."
                )

            # --------------------------------------------
            # Assign Volunteer authorization role
            # --------------------------------------------

            assigned = Role.assign_role(
                user_id=user_id,
                role_name="Volunteer",
                assigned_by=reviewed_by,
                connection=connection
            )

            if not assigned:

                raise RuntimeError(
                    "Unable to assign Volunteer role."
                )

            # --------------------------------------------
            # Activate newly registered accounts
            # --------------------------------------------

            account_activated = False

            if account_status == "Pending":

                account_activated = User.approve(
                    user_id=user_id,
                    approved_by=reviewed_by,
                    connection=connection
                )

                if not account_activated:

                    raise RuntimeError(
                        "Unable to activate "
                        "the approved account."
                    )

            return {
                "application_id": application_id,
                "user_id": user_id,
                "application_status": "Approved",
                "assigned_role": "Volunteer",
                "account_status": "Active",
                "account_activated": account_activated
            }

    # ========================================================
    # REJECT VOLUNTEER APPLICATION
    # ========================================================

    @staticmethod
    def reject(
        application_id,
        reviewed_by,
        review_notes,
        connection
    ):
        """
        Reject a pending Volunteer application.

        New pending accounts become Rejected.
        Existing active accounts remain Active.
        """

        AccountApplication.validate_application_id(
            application_id
        )

        User.validate_user_id(reviewed_by)

        review_notes = AccountApplication.validate_notes(
            review_notes,
            "Rejection notes",
            required=True
        )

        Role._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            application = (
                AccountApplication._lock_for_review(
                    cursor,
                    application_id,
                    reviewed_by,
                    "users.reject"
                )
            )

            user_id = application["user_id"]

            account_status = application["account_status"]

            # --------------------------------------------
            # Record application rejection
            # --------------------------------------------

            cursor.execute("""
                UPDATE account_applications
                SET
                    application_status = 'Rejected',
                    reviewed_by = %s,
                    review_notes = %s,
                    reviewed_at = UTC_TIMESTAMP()
                WHERE id = %s
                  AND application_status = 'Pending'
            """, (
                reviewed_by,
                review_notes,
                application_id
            ))

            if cursor.rowcount != 1:

                raise RuntimeError(
                    "Unable to reject application."
                )

            # --------------------------------------------
            # Reject newly registered pending accounts
            # --------------------------------------------

            account_rejected = False

            if account_status == "Pending":

                account_rejected = (
                    User.update_account_status(
                        user_id=user_id,
                        account_status="Rejected",
                        connection=connection
                    )
                )

                if not account_rejected:

                    raise RuntimeError(
                        "Unable to reject pending account."
                    )

                account_status = "Rejected"

            return {
                "application_id": application_id,
                "user_id": user_id,
                "application_status": "Rejected",
                "account_status": account_status,
                "account_rejected": account_rejected
            }


# ============================================================
# END OF ACCOUNT APPLICATION MODEL
# ============================================================
