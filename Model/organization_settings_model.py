import re

from Model.user_model import User, user_cursor
from Model.role_model import Role


# ORGANIZATION SETTINGS MODEL

class OrganizationSettings:

    @staticmethod
    def validate_contact(support_email, support_phone):

        values = []

        for value, limit in ((support_email, 255), (support_phone, 30)):

            if value is not None and not isinstance(value, str):

                raise ValueError("Contact information must be text.")

            value = value.strip() if value is not None else ""

            if len(value) > limit:

                raise ValueError("Contact information is too long.")

            values.append(value or None)

        email, phone = values

        if email and not re.fullmatch(
            r"[A-Za-z0-9_+.-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", email
        ):

            raise ValueError("Invalid support email address.")

        if phone and (not re.fullmatch(r"\+?[0-9 ().-]+", phone)
                      or not 7 <= sum(c.isdigit() for c in phone) <= 15):

            raise ValueError("Invalid support phone number.")

        if not email and not phone:

            raise ValueError("At least one support contact is required.")

        return email, phone

    @staticmethod
    def validate_availability(support_contact_visible, support_status):

        if type(support_contact_visible) is not bool:

            raise ValueError("Invalid support contact visibility.")

        if support_status not in ("Available", "Temporarily Down", "Unavailable"):

            raise ValueError("Invalid support availability.")

    @staticmethod
    def get(connection=None, for_update=False):

        if for_update:

            Role._require_transaction(connection)

        with user_cursor(connection=connection, dictionary=True) as cursor:
            query = """
                SELECT id, support_email, support_phone, support_contact_visible,
                       support_status, updated_by, updated_at
                FROM organization_settings WHERE id = 1
            """

            if for_update:

                query += " FOR UPDATE"

            cursor.execute(query)

            record = cursor.fetchone()

            if record is None:

                raise RuntimeError("Organization settings not found.")

            return record

    @staticmethod
    def update(
        support_email, support_phone, updated_by, connection,
        *, support_contact_visible, support_status
    ):
        """Trusted Logic must authorize and audit within this transaction."""

        User.validate_user_id(updated_by)

        Role._require_transaction(connection)

        email, phone = OrganizationSettings.validate_contact(
            support_email, support_phone
        )

        OrganizationSettings.validate_availability(support_contact_visible, support_status)

        current = OrganizationSettings.get(connection=connection, for_update=True)

        if (
            current["support_email"], current["support_phone"],
            current["support_contact_visible"], current["support_status"]
        ) == (email, phone, support_contact_visible, support_status):

            return False

        with user_cursor(connection=connection, write=True) as cursor:
            cursor.execute("""
                UPDATE organization_settings
                SET support_email = %s, support_phone = %s,
                    support_contact_visible = %s, support_status = %s,
                    updated_by = %s, updated_at = UTC_TIMESTAMP()
                WHERE id = 1
            """, (email, phone, support_contact_visible, support_status, updated_by))

            if cursor.rowcount != 1:

                raise RuntimeError("Organization settings update failed.")

        return True
