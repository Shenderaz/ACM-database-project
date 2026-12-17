"""Public support contact information and authorized organization settings."""

from Logic.authorization import require_transaction_permission
from Logic.logic_utils import ValidationError, logic_transaction
from Model.organization_settings_model import OrganizationSettings
from Model.audit_model import AuditAction, AuditEntity, AuditLog


# ORGANIZATION SETTINGS

ORGANIZATION_SETTINGS_PERMISSION = "organization.manage_settings"


def get_public_support_contact():

    settings = OrganizationSettings.get()

    return {
        "support_email": settings["support_email"] if settings["support_contact_visible"] else None,
        "support_phone": settings["support_phone"] if settings["support_contact_visible"] else None,
        "support_contact_visible": bool(settings["support_contact_visible"]),
        "support_status": settings["support_status"]
    }


def _authorize_settings(user_id, session_version, connection):

    require_transaction_permission(
        user_id=user_id,
        session_version=session_version,
        permission_name=ORGANIZATION_SETTINGS_PERMISSION,
        connection=connection,
        admin_required=True
    )


def get_organization_settings(user_id, session_version):

    with logic_transaction() as connection:

        _authorize_settings(user_id, session_version, connection)

        return OrganizationSettings.get(connection=connection)


def update_organization_settings(
    user_id,
    session_version,
    support_email,
    support_phone,
    *,
    support_contact_visible,
    support_status
):
    """Return True when contact information changes, otherwise False."""

    with logic_transaction() as connection:

        _authorize_settings(user_id, session_version, connection)

        try:

            email, phone = OrganizationSettings.validate_contact(
                support_email,
                support_phone
            )

            OrganizationSettings.validate_availability(
                support_contact_visible, support_status
            )

        except ValueError as error:

            raise ValidationError(str(error)) from error

        current = OrganizationSettings.get(
            connection=connection,
            for_update=True
        )

        old_values = {
            "support_email": current["support_email"],
            "support_phone": current["support_phone"],
            "support_contact_visible": bool(current["support_contact_visible"]),
            "support_status": current["support_status"]
        }

        new_values = {
            "support_email": email,
            "support_phone": phone,
            "support_contact_visible": support_contact_visible,
            "support_status": support_status
        }

        if old_values == new_values:

            return False

        changed = OrganizationSettings.update(
            support_email=email,
            support_phone=phone,
            support_contact_visible=support_contact_visible,
            support_status=support_status,
            updated_by=user_id,
            connection=connection
        )

        if not changed:

            raise RuntimeError("Organization settings update failed.")

        AuditLog.record_changes(
            action=AuditAction.ORGANIZATION_SETTINGS_UPDATED,
            entity_type=AuditEntity.ORGANIZATION_SETTINGS,
            old_values=old_values,
            new_values=new_values,
            connection=connection,
            performed_by=user_id,
            entity_id=current["id"]
        )

        return True
