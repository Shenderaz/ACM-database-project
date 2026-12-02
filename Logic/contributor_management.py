"""Authorized contributor administration. Controllers supply session identity."""
from contextlib import contextmanager
from mysql.connector import IntegrityError
from mysql.connector.errorcode import ER_DUP_ENTRY
from Logic.authorization import require_transaction_permission
from Logic.logic_utils import (logic_transaction, ValidationError, AuthorizationError,
                               NotFoundError, ConflictError)
from Model.contributor_role_model import ContributorRole, ContributorCategory
from Model.user_model import User
from Model.restriction_model import PersonRestriction
from Model.audit_model import AuditLog, AuditAction, AuditEntity

MANAGE = 'contributors.manage_roles'
ASSIGN = 'contributors.assign_roles'
PERMISSIONS = 'contributors.manage_permissions'

@contextmanager
def _authorized(user_id, session_version, permission, target=None):
    try:
        with logic_transaction() as connection:
            require_transaction_permission(user_id=user_id, session_version=session_version,
                permission_name=permission, connection=connection, admin_required=True,
                target_user_ids=() if target is None else (target,))
            yield connection
    except IntegrityError as exc:
        if exc.errno == ER_DUP_ENTRY:
            raise ConflictError('A contributor record with this unique value already exists.') from exc
        raise
    except PermissionError as exc:
        raise AuthorizationError(str(exc)) from exc
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


def _audit(connection, actor, action, entity, record_id, old=None, new=None, target=None):
    AuditLog.record(action=getattr(AuditAction, action), entity_type=getattr(AuditEntity, entity),
                    connection=connection, performed_by=actor, target_user_id=target,
                    entity_id=record_id, old_values=old, new_values=new)


def _existing(model, record_id, connection):
    row = model.get_by_id(record_id, connection=connection)
    if row is None:
        raise NotFoundError('Contributor record not found.')
    return row


def _prevent_self(actor, target):
    if actor == target:
        raise AuthorizationError('Administrators cannot modify their own contributor assignments.')


def _prevent_indirect(actor, role_id, connection):
    if any(row['id'] == role_id for row in ContributorRole.get_user_roles(actor, connection=connection)):
        raise AuthorizationError('Cannot grant access through your own contributor role.')


def _eligible(target, connection):
    row = User.get_by_id(target, connection=connection, for_update=True)
    if row is None:
        raise NotFoundError('User not found.')
    if row['account_status'] != 'Active' or not row['email_verified_at']:
        raise AuthorizationError('An active, verified account is required.')
    if PersonRestriction.is_user_restricted(target, 'Volunteer', connection=connection):
        raise AuthorizationError('User is restricted from volunteer participation.')
    # Model additionally enforces Volunteer/Admin authorization role.


def get_contributor_categories(user_id, session_version):
    with _authorized(user_id, session_version, MANAGE) as c:
        return ContributorCategory.get_all(connection=c)


def get_contributor_roles(user_id, session_version, category_id=None, active_only=True):
    with _authorized(user_id, session_version, MANAGE) as c:
        return ContributorRole.get_all(category_id=category_id, active_only=active_only, connection=c)


def get_contributor_role(user_id, session_version, role_id):
    with _authorized(user_id, session_version, MANAGE) as c:
        return dict(_existing(ContributorRole, role_id, c), categories=ContributorRole.get_categories(role_id, connection=c))


def get_user_contributor_roles(user_id, session_version, target_user_id, active_only=False):
    with _authorized(user_id, session_version, ASSIGN, target_user_id) as c:
        return ContributorRole.get_user_roles(target_user_id, active_only=active_only, connection=c)


def get_contributor_assigned_users(user_id, session_version, role_id, limit=100, offset=0):
    with _authorized(user_id, session_version, ASSIGN) as c:
        _existing(ContributorRole, role_id, c)
        return ContributorRole.get_assigned_users(role_id, limit=limit, offset=offset, connection=c)


def get_contributor_permissions(user_id, session_version, role_id):
    with _authorized(user_id, session_version, PERMISSIONS) as c:
        _existing(ContributorRole, role_id, c)
        return ContributorRole.get_permissions(role_id, connection=c)


def _save(actor, version, model, entity, record_id, fields):
    with _authorized(actor, version, MANAGE) as c:
        old = _existing(model, record_id, c) if record_id is not None else None
        obj = model(id=record_id, **fields)
        saved = obj.save(actor, c)
        changed = [key for key in fields if old is None or old[key] != getattr(obj, key)]
        if changed:
            _audit(c, actor, entity + ('_CREATED' if old is None else '_UPDATED'), entity,
                   saved, new={'changed_fields': changed})
        return saved


def create_contributor_category(user_id, session_version, name, category_type='Program', description=None):
    return _save(user_id, session_version, ContributorCategory, 'CONTRIBUTOR_CATEGORY', None,
                 dict(name=name, category_type=category_type, description=description))


def update_contributor_category(user_id, session_version, category_id, name, category_type, description=None):
    return _save(user_id, session_version, ContributorCategory, 'CONTRIBUTOR_CATEGORY', category_id,
                 dict(name=name, category_type=category_type, description=description))


def create_contributor_role(user_id, session_version, name, staffing_type='Multiple', description=None, staffing_notes=None):
    return _save(user_id, session_version, ContributorRole, 'CONTRIBUTOR_ROLE', None,
                 dict(name=name, staffing_type=staffing_type, description=description, staffing_notes=staffing_notes))


def update_contributor_role(user_id, session_version, role_id, name, staffing_type, description=None, staffing_notes=None):
    return _save(user_id, session_version, ContributorRole, 'CONTRIBUTOR_ROLE', role_id,
                 dict(name=name, staffing_type=staffing_type, description=description, staffing_notes=staffing_notes))


def _boolean(value):
    if type(value) is not bool:
        raise ValidationError('Expected a boolean value.')


def set_contributor_role_active(user_id, session_version, role_id, is_active):
    _boolean(is_active)
    with _authorized(user_id, session_version, MANAGE) as c:
        row = _existing(ContributorRole, role_id, c)
        if bool(row['is_active']) == is_active:
            return False
        if is_active:
            _prevent_indirect(user_id, role_id, c)
        changed = ContributorRole.set_active(role_id, is_active, user_id, c)
        if changed:
            _audit(c, user_id, 'CONTRIBUTOR_ROLE_REACTIVATED' if is_active else 'CONTRIBUTOR_ROLE_DEACTIVATED',
                   'CONTRIBUTOR_ROLE', role_id, old={'is_active': not is_active}, new={'is_active': is_active})
        return changed


def set_contributor_role_category(user_id, session_version, role_id, category_id, assigned):
    _boolean(assigned)
    with _authorized(user_id, session_version, MANAGE) as c:
        changed = ContributorRole.set_category(role_id, category_id, assigned, user_id, c)
        if changed:
            _audit(c, user_id, 'CONTRIBUTOR_CATEGORY_ASSIGNED' if assigned else 'CONTRIBUTOR_CATEGORY_REMOVED',
                   'CONTRIBUTOR_ROLE_CATEGORY', role_id, new={'category_id': category_id})
        return changed


def _primary(target, c):
    return next((r['id'] for r in ContributorRole.get_user_roles(target, connection=c) if r['is_primary']), None)


def _assignment(actor, version, target, role_id, operation, primary=False):
    _boolean(primary)
    with _authorized(actor, version, ASSIGN, target) as c:
        _prevent_self(actor, target)
        _existing(ContributorRole, role_id, c)
        if operation == 'assign' or (operation == 'primary' and primary):
            _eligible(target, c)
        before = _primary(target, c)
        if operation == 'assign':
            changed = ContributorRole.assign_role(target, role_id, actor, c, is_primary=primary)
            action = 'CONTRIBUTOR_ROLE_ASSIGNED'
        elif operation == 'remove':
            changed = ContributorRole.remove_role(target, role_id, actor, c)
            action = 'CONTRIBUTOR_ROLE_REMOVED'
        else:
            changed = ContributorRole.set_primary(target, role_id, primary, actor, c)
            action = 'PRIMARY_CONTRIBUTOR_ROLE_CHANGED'
        if changed:
            after = _primary(target, c)
            _audit(c, actor, action, 'USER_CONTRIBUTOR_ROLE', role_id,
                   old={'primary_role_id': before}, new={'contributor_role_id': role_id, 'primary_role_id': after}, target=target)
        return changed


def assign_contributor_role(user_id, session_version, target_user_id, role_id, is_primary=False):
    return _assignment(user_id, session_version, target_user_id, role_id, 'assign', is_primary)


def remove_contributor_role(user_id, session_version, target_user_id, role_id):
    return _assignment(user_id, session_version, target_user_id, role_id, 'remove')


def set_primary_contributor_role(user_id, session_version, target_user_id, role_id, is_primary):
    return _assignment(user_id, session_version, target_user_id, role_id, 'primary', is_primary)


def set_contributor_role_permission(user_id, session_version, role_id, permission_name, granted):
    _boolean(granted)
    with _authorized(user_id, session_version, PERMISSIONS) as c:
        if granted:
            _prevent_indirect(user_id, role_id, c)
        changed = ContributorRole.set_permission(role_id, permission_name, granted, user_id, c)
        if changed:
            _audit(c, user_id, 'CONTRIBUTOR_PERMISSION_GRANTED' if granted else 'CONTRIBUTOR_PERMISSION_REVOKED',
                   'CONTRIBUTOR_ROLE_PERMISSION', role_id, new={'permission_name': permission_name})
        return changed
