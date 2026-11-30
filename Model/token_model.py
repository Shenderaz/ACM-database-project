
import hashlib
import re
import secrets

from dataclasses import dataclass, field

from Model.user_model import User, user_cursor
from Model.role_model import Role


# ============================================================
# TOKEN CONFIGURATION
# ============================================================

TOKEN_RANDOM_BYTES = 32

PASSWORD_RESET_EXPIRATION_MINUTES = 30

EMAIL_VERIFICATION_EXPIRATION_MINUTES = 1440

TOKEN_TYPES = (
    "PasswordReset",
    "EmailVerification"
)

TOKEN_TABLES = {
    "PasswordReset": "password_reset_tokens",
    "EmailVerification": "email_verification_tokens"
}

TOKEN_EXPIRATION_MINUTES = {
    "PasswordReset": PASSWORD_RESET_EXPIRATION_MINUTES,
    "EmailVerification": EMAIL_VERIFICATION_EXPIRATION_MINUTES
}

TOKEN_ACCOUNT_STATUSES = {
    "PasswordReset": (
        "Active",
    ),
    "EmailVerification": (
        "Pending",
        "Active"
    )
}

TOKEN_COLUMNS = """
    t.id,
    t.user_id,
    t.created_at,
    t.expires_at,
    t.used_at,
    t.invalidated_at
"""

TOKEN_STATUS_EXPRESSION = """
    CASE
        WHEN t.used_at IS NOT NULL
            THEN 'Used'
        WHEN t.invalidated_at IS NOT NULL
            THEN 'Invalidated'
        WHEN t.expires_at <= UTC_TIMESTAMP()
            THEN 'Expired'
        ELSE 'Valid'
    END
"""

VALID_TOKEN_FILTER = """
    t.used_at IS NULL
    AND t.invalidated_at IS NULL
    AND t.expires_at > UTC_TIMESTAMP()
"""

RAW_TOKEN_PATTERN = re.compile(
    r"[A-Za-z0-9_-]{43}"
)

TOKEN_HASH_PATTERN = re.compile(
    r"[a-f0-9]{64}"
)


# ============================================================
# ISSUED TOKEN RESULT
# ============================================================

@dataclass(frozen=True)
class IssuedToken:
    """
    Represents a newly issued token.

    The raw token is available only to trusted
    server-side code for secure delivery.

    Do not log or serialize this object directly.
    """

    id: int
    user_id: int
    token_type: str

    raw_token: str = field(repr=False)

    email: str = field(repr=False)

    expires_at: object


# ============================================================
# TOKEN MODEL
# ============================================================

class Token:

    # ========================================================
    # VALIDATION
    # ========================================================

    @staticmethod
    def validate_token_id(token_id):

        if type(token_id) is not int or token_id <= 0:

            raise ValueError(
                "Invalid token ID."
            )

        return token_id

    @staticmethod
    def validate_token_type(token_type):

        if (
            not isinstance(token_type, str)
            or token_type not in TOKEN_TYPES
        ):

            raise ValueError(
                "Invalid token type."
            )

        return token_type

    @staticmethod
    def validate_raw_token(raw_token):

        if (
            not isinstance(raw_token, str)
            or RAW_TOKEN_PATTERN.fullmatch(
                raw_token
            ) is None
        ):

            raise ValueError(
                "Invalid token format."
            )

        return raw_token

    @staticmethod
    def validate_token_hash(token_hash):

        if (
            not isinstance(token_hash, str)
            or TOKEN_HASH_PATTERN.fullmatch(
                token_hash
            ) is None
        ):

            raise ValueError(
                "Invalid token hash."
            )

        return token_hash

    # ========================================================
    # TOKEN TABLE MANAGEMENT
    # ========================================================

    @staticmethod
    def _get_table_name(token_type):

        token_type = Token.validate_token_type(
            token_type
        )

        return TOKEN_TABLES[token_type]

    @staticmethod
    def get_expiration_minutes(token_type):

        token_type = Token.validate_token_type(
            token_type
        )

        return TOKEN_EXPIRATION_MINUTES[
            token_type
        ]

    # ========================================================
    # TOKEN GENERATION
    # ========================================================

    @staticmethod
    def generate_token():
        """
        Generate a cryptographically secure,
        URL-safe random token.
        """

        return secrets.token_urlsafe(
            TOKEN_RANDOM_BYTES
        )

    @staticmethod
    def hash_token(raw_token):
        """
        Hash a raw token using SHA-256.

        Only the resulting hash is stored
        in the database.
        """

        raw_token = Token.validate_raw_token(
            raw_token
        )

        return hashlib.sha256(
            raw_token.encode("utf-8")
        ).hexdigest()

    # ========================================================
    # ACCOUNT ELIGIBILITY
    # ========================================================

    @staticmethod
    def _lock_user(cursor, user_id):

        User.validate_user_id(user_id)

        cursor.execute("""
            SELECT
                id,
                account_status,
                email,
                email_verified_at
            FROM users
            WHERE id = %s
            FOR UPDATE
        """, (
            user_id,
        ))

        account = cursor.fetchone()

        if account is None:
            return None

        return {
            "id": account[0],
            "account_status": account[1],
            "email": account[2],
            "email_verified_at": account[3]
        }

    @staticmethod
    def _is_account_eligible(
        account,
        token_type
    ):

        token_type = Token.validate_token_type(
            token_type
        )

        if account is None:
            return False

        if (
            account["account_status"]
            not in TOKEN_ACCOUNT_STATUSES[token_type]
        ):

            return False

        if not account["email"]:
            return False

        if token_type == "EmailVerification":

            if account["email_verified_at"] is not None:

                return False

        return True

    # ========================================================
    # INVALIDATE EXISTING TOKENS
    # ========================================================

    @staticmethod
    def _invalidate_with_cursor(
        cursor,
        user_id,
        token_type
    ):

        table_name = Token._get_table_name(
            token_type
        )

        cursor.execute(f"""
            UPDATE `{table_name}`
            SET invalidated_at = UTC_TIMESTAMP()
            WHERE user_id = %s
              AND used_at IS NULL
              AND invalidated_at IS NULL
        """, (
            user_id,
        ))

        return cursor.rowcount

    @staticmethod
    def invalidate_user_tokens(
        user_id,
        token_type,
        connection
    ):
        """
        Invalidate all unused tokens of the
        specified type for a user.
        """

        User.validate_user_id(user_id)

        Token.validate_token_type(
            token_type
        )

        Role._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            account = Token._lock_user(
                cursor,
                user_id
            )

            if account is None:
                return 0

            return Token._invalidate_with_cursor(
                cursor,
                user_id,
                token_type
            )

    @staticmethod
    def invalidate_all_user_tokens(
        user_id,
        connection
    ):
        """
        Invalidate both password reset and
        email verification tokens.
        """

        User.validate_user_id(user_id)

        Role._require_transaction(
            connection
        )

        counts = {
            "PasswordReset": 0,
            "EmailVerification": 0
        }

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            account = Token._lock_user(
                cursor,
                user_id
            )

            if account is None:
                return counts

            for token_type in TOKEN_TYPES:

                counts[token_type] = (
                    Token._invalidate_with_cursor(
                        cursor,
                        user_id,
                        token_type
                    )
                )

        return counts

    # ========================================================
    # ISSUE TOKEN
    # ========================================================

    @staticmethod
    def issue(
        user_id,
        token_type,
        connection
    ):
        """
        Generate and store a new token.

        Existing unused tokens of the same type
        are invalidated within the transaction.

        The raw token is returned to trusted
        server-side code for delivery.
        """

        User.validate_user_id(user_id)

        token_type = Token.validate_token_type(
            token_type
        )

        Role._require_transaction(
            connection
        )

        table_name = Token._get_table_name(
            token_type
        )

        expiration_minutes = (
            Token.get_expiration_minutes(
                token_type
            )
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            # --------------------------------------------
            # Lock the account before modifying tokens
            # --------------------------------------------

            account = Token._lock_user(
                cursor,
                user_id
            )

            if not Token._is_account_eligible(
                account,
                token_type
            ):

                raise ValueError(
                    "Account is not eligible "
                    "for this token."
                )

            # --------------------------------------------
            # Invalidate previously issued tokens
            # --------------------------------------------

            Token._invalidate_with_cursor(
                cursor,
                user_id,
                token_type
            )

            # --------------------------------------------
            # Generate and hash the new token
            # --------------------------------------------

            raw_token = Token.generate_token()

            token_hash = Token.hash_token(
                raw_token
            )

            # --------------------------------------------
            # Store the token hash
            # --------------------------------------------

            cursor.execute(f"""
                INSERT INTO `{table_name}` (
                    user_id,
                    token_hash,
                    created_at,
                    expires_at,
                    used_at,
                    invalidated_at
                )
                VALUES (
                    %s,
                    %s,
                    UTC_TIMESTAMP(),
                    TIMESTAMPADD(
                        MINUTE,
                        %s,
                        UTC_TIMESTAMP()
                    ),
                    NULL,
                    NULL
                )
            """, (
                user_id,
                token_hash,
                expiration_minutes
            ))

            token_id = cursor.lastrowid

            # --------------------------------------------
            # Retrieve the stored expiration timestamp
            # --------------------------------------------

            cursor.execute(f"""
                SELECT expires_at
                FROM `{table_name}`
                WHERE id = %s
            """, (
                token_id,
            ))

            result = cursor.fetchone()

            if result is None:

                raise RuntimeError(
                    "Unable to retrieve issued token."
                )

            expires_at = result[0]

        return IssuedToken(
            id=token_id,
            user_id=user_id,
            token_type=token_type,
            raw_token=raw_token,
            email=account["email"],
            expires_at=expires_at
        )

    # ========================================================
    # PASSWORD RESET TOKEN CREATION
    # ========================================================

    @staticmethod
    def issue_password_reset(
        user_id,
        connection
    ):

        return Token.issue(
            user_id=user_id,
            token_type="PasswordReset",
            connection=connection
        )

    # ========================================================
    # EMAIL VERIFICATION TOKEN CREATION
    # ========================================================

    @staticmethod
    def issue_email_verification(
        user_id,
        connection
    ):

        return Token.issue(
            user_id=user_id,
            token_type="EmailVerification",
            connection=connection
        )

    # ========================================================
    # RETRIEVE TOKEN METADATA
    # ========================================================

    @staticmethod
    def get_by_id(
        token_id,
        token_type,
        connection=None
    ):
        """
        Retrieve token metadata without returning
        the stored hash.
        """

        Token.validate_token_id(
            token_id
        )

        table_name = Token._get_table_name(
            token_type
        )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {TOKEN_COLUMNS},
                    {TOKEN_STATUS_EXPRESSION}
                        AS token_status
                FROM `{table_name}` t
                WHERE t.id = %s
            """, (
                token_id,
            ))

            return cursor.fetchone()

    # ========================================================
    # RETRIEVE USER TOKEN METADATA
    # ========================================================

    @staticmethod
    def get_user_tokens(
        user_id,
        token_type,
        valid_only=False,
        limit=100,
        offset=0,
        connection=None
    ):

        User.validate_user_id(user_id)

        table_name = Token._get_table_name(
            token_type
        )

        if type(valid_only) is not bool:

            raise ValueError(
                "Valid only must be a boolean."
            )

        if type(limit) is not int or not 1 <= limit <= 500:

            raise ValueError(
                "Limit must be between 1 and 500."
            )

        if type(offset) is not int or offset < 0:

            raise ValueError(
                "Invalid pagination offset."
            )

        valid_filter = ""

        if valid_only:

            valid_filter = (
                f" AND ({VALID_TOKEN_FILTER})"
            )

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {TOKEN_COLUMNS},
                    {TOKEN_STATUS_EXPRESSION}
                        AS token_status
                FROM `{table_name}` t
                WHERE t.user_id = %s
                {valid_filter}
                ORDER BY
                    t.created_at DESC,
                    t.id DESC
                LIMIT %s OFFSET %s
            """, (
                user_id,
                limit,
                offset
            ))

            return cursor.fetchall()

    # ========================================================
    # RETRIEVE LATEST TOKEN
    # ========================================================

    @staticmethod
    def get_latest_token(
        user_id,
        token_type,
        connection=None
    ):

        records = Token.get_user_tokens(
            user_id=user_id,
            token_type=token_type,
            limit=1,
            connection=connection
        )

        return records[0] if records else None

    # ========================================================
    # VALID TOKEN LOOKUP
    # ========================================================

    @staticmethod
    def get_valid_token(
        raw_token,
        token_type,
        connection=None
    ):
        """
        Perform a non-consuming token lookup.

        This method may be used to determine whether
        a reset or verification link appears valid.

        It must not be used as the final authorization
        check before completing a protected action.
        """

        token_type = Token.validate_token_type(
            token_type
        )

        table_name = Token._get_table_name(
            token_type
        )

        try:

            token_hash = Token.hash_token(
                raw_token
            )

        except ValueError:

            return None

        statuses = TOKEN_ACCOUNT_STATUSES[
            token_type
        ]

        status_placeholders = ", ".join(
            ["%s"] * len(statuses)
        )

        verification_filter = ""

        if token_type == "EmailVerification":

            verification_filter = (
                " AND u.email_verified_at IS NULL"
            )

        parameters = [
            token_hash,
            *statuses
        ]

        with user_cursor(
            connection=connection,
            dictionary=True
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {TOKEN_COLUMNS}
                FROM `{table_name}` t
                JOIN users u
                  ON u.id = t.user_id
                WHERE t.token_hash = %s
                  AND ({VALID_TOKEN_FILTER})
                  AND u.account_status IN (
                      {status_placeholders}
                  )
                  AND u.email IS NOT NULL
                  AND u.email <> ''
                  {verification_filter}
                LIMIT 1
            """, tuple(parameters))

            return cursor.fetchone()

    @staticmethod
    def is_valid(
        raw_token,
        token_type,
        connection=None
    ):

        return Token.get_valid_token(
            raw_token=raw_token,
            token_type=token_type,
            connection=connection
        ) is not None

    # ========================================================
    # CONSUME TOKEN
    # ========================================================

    @staticmethod
    def consume(
        raw_token,
        token_type,
        connection
    ):
        """
        Validate and consume a token atomically.

        The account and token are locked before
        consumption.

        The caller must complete the associated
        password reset or email verification using
        the same transaction.

        If the protected action fails, the entire
        transaction must be rolled back.
        """

        token_type = Token.validate_token_type(
            token_type
        )

        Role._require_transaction(
            connection
        )

        table_name = Token._get_table_name(
            token_type
        )

        try:

            token_hash = Token.hash_token(
                raw_token
            )

        except ValueError:

            return None

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            # --------------------------------------------
            # Identify the token owner
            # --------------------------------------------

            cursor.execute(f"""
                SELECT user_id
                FROM `{table_name}`
                WHERE token_hash = %s
                LIMIT 1
            """, (
                token_hash,
            ))

            owner = cursor.fetchone()

            if owner is None:
                return None

            user_id = owner[0]

            # --------------------------------------------
            # Lock and validate the account
            # --------------------------------------------

            account = Token._lock_user(
                cursor,
                user_id
            )

            if not Token._is_account_eligible(
                account,
                token_type
            ):

                return None

            # --------------------------------------------
            # Lock and revalidate the token
            # --------------------------------------------

            cursor.execute(f"""
                SELECT
                    t.id,
                    t.user_id,
                    t.expires_at
                FROM `{table_name}` t
                WHERE t.token_hash = %s
                  AND t.user_id = %s
                  AND ({VALID_TOKEN_FILTER})
                FOR UPDATE
            """, (
                token_hash,
                user_id
            ))

            token = cursor.fetchone()

            if token is None:
                return None

            token_id = token[0]

            # --------------------------------------------
            # Mark the token as consumed
            # --------------------------------------------

            cursor.execute(f"""
                UPDATE `{table_name}`
                SET used_at = UTC_TIMESTAMP()
                WHERE id = %s
                  AND user_id = %s
                  AND used_at IS NULL
                  AND invalidated_at IS NULL
                  AND expires_at > UTC_TIMESTAMP()
            """, (
                token_id,
                user_id
            ))

            if cursor.rowcount != 1:
                return None

            return {
                "id": token_id,
                "user_id": user_id,
                "token_type": token_type,
                "email": account["email"],
                "account_status": account[
                    "account_status"
                ]
            }

    # ========================================================
    # CONSUME PASSWORD RESET TOKEN
    # ========================================================

    @staticmethod
    def consume_password_reset(
        raw_token,
        connection
    ):

        return Token.consume(
            raw_token=raw_token,
            token_type="PasswordReset",
            connection=connection
        )

    # ========================================================
    # CONSUME EMAIL VERIFICATION TOKEN
    # ========================================================

    @staticmethod
    def consume_email_verification(
        raw_token,
        connection
    ):

        return Token.consume(
            raw_token=raw_token,
            token_type="EmailVerification",
            connection=connection
        )

    # ========================================================
    # INVALIDATE INDIVIDUAL TOKEN
    # ========================================================

    @staticmethod
    def invalidate_token(
        token_id,
        token_type,
        connection
    ):

        Token.validate_token_id(
            token_id
        )

        table_name = Token._get_table_name(
            token_type
        )

        Role._require_transaction(
            connection
        )

        with user_cursor(
            connection=connection,
            write=True
        ) as cursor:

            cursor.execute(f"""
                SELECT user_id
                FROM `{table_name}`
                WHERE id = %s
            """, (
                token_id,
            ))

            owner = cursor.fetchone()

            if owner is None:
                return False

            user_id = owner[0]

            account = Token._lock_user(
                cursor,
                user_id
            )

            if account is None:
                return False

            cursor.execute(f"""
                UPDATE `{table_name}`
                SET invalidated_at = UTC_TIMESTAMP()
                WHERE id = %s
                  AND user_id = %s
                  AND used_at IS NULL
                  AND invalidated_at IS NULL
            """, (
                token_id,
                user_id
            ))

            return cursor.rowcount == 1

    # ========================================================
    # COUNT USER TOKENS
    # ========================================================

    @staticmethod
    def count_user_tokens(
        user_id,
        token_type,
        valid_only=False,
        connection=None
    ):

        User.validate_user_id(user_id)

        table_name = Token._get_table_name(
            token_type
        )

        if type(valid_only) is not bool:

            raise ValueError(
                "Valid only must be a boolean."
            )

        valid_filter = ""

        if valid_only:

            valid_filter = (
                f" AND ({VALID_TOKEN_FILTER})"
            )

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT COUNT(*)
                FROM `{table_name}` t
                WHERE t.user_id = %s
                {valid_filter}
            """, (
                user_id,
            ))

            return cursor.fetchone()[0]

    # ========================================================
    # CHECK FOR UNUSED UNEXPIRED TOKENS
    # ========================================================

    @staticmethod
    def has_valid_token(
        user_id,
        token_type,
        connection=None
    ):
        """
        Check for unused, unexpired and non-invalidated
        token records.

        This does not independently verify current
        account eligibility.
        """

        return Token.count_user_tokens(
            user_id=user_id,
            token_type=token_type,
            valid_only=True,
            connection=connection
        ) > 0

    # ========================================================
    # TOKEN STATUS COUNTS
    # ========================================================

    @staticmethod
    def get_status_counts(
        token_type,
        connection=None
    ):

        table_name = Token._get_table_name(
            token_type
        )

        counts = {
            "Valid": 0,
            "Expired": 0,
            "Used": 0,
            "Invalidated": 0
        }

        with user_cursor(
            connection=connection
        ) as cursor:

            cursor.execute(f"""
                SELECT
                    {TOKEN_STATUS_EXPRESSION}
                        AS token_status,
                    COUNT(*)
                FROM `{table_name}` t
                GROUP BY token_status
            """)

            for status, count in cursor.fetchall():

                counts[status] = count

        return counts


# ============================================================
# END OF TOKEN MODEL
# ============================================================
