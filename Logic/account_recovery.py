"""Account recovery. Public request responses must not expose delivery outcomes."""
import os
from urllib.parse import urlencode

from Logic.authentication import hash_password, validate_session
from Logic.logic_utils import AuthenticationError, ValidationError, ConflictError, logic_transaction
from Logic import email_delivery as mail
from Model.user_model import User
from Model.token_model import Token
from Model.role_model import Role
from Model.audit_model import AuditAction, AuditEntity, AuditLog

RESET_RESPONSE = 'If an eligible account exists, password reset instructions will be sent.'
INVALID_TOKEN = 'This link is invalid or expired.'


def deliver_issued_token(issued, route_path):
    """Internal only; call after commit. Path must be a server-defined route."""
    if issued.token_type not in ('PasswordReset', 'EmailVerification'):
        raise ValidationError('Unsupported token type.')
    if (not isinstance(route_path, str) or not route_path.startswith('/')
            or route_path.startswith('//') or any(c in route_path for c in '?#\\')
            or any(c.isspace() for c in route_path)):
        raise ValidationError('Invalid action route.')
    try:
        if mail._flag('ACM_TEST_MODE'):
            return mail.EmailDeliveryResult('Skipped', 'TestMode')
        if not mail._flag('EMAIL_ENABLED'):
            result = mail.EmailDeliveryResult('Skipped', 'Disabled')
        else:
            url = os.getenv('APP_BASE_URL', '').rstrip('/') + route_path + '?' + urlencode({'token': issued.raw_token})
            sender = (mail.send_password_reset_email if issued.token_type == 'PasswordReset'
                      else mail.send_verification_email)
            result = sender(issued.email, url)
    except (mail.EmailConfigurationError, ValueError, UnicodeError):
        result = mail.EmailDeliveryResult('Failed', 'ConfigurationOrAddressError')
    if not result.sent:
        _print_dev_link(issued, route_path)
    return result


def _print_dev_link(issued, route_path):
    """Local development only: show the link in the server terminal when no
    email went out. Off unless .env has ACM_DEV_PRINT_LINKS=1. Never enable it
    on a shared or public server: the link lets anyone use the token."""
    try:
        if os.getenv('ACM_DEV_PRINT_LINKS', '0') != '1':
            return
        base = os.getenv('APP_BASE_URL', '').rstrip('/') or 'http://127.0.0.1:5000'
        url = base + route_path + '?' + urlencode({'token': issued.raw_token})
        label = 'Password reset' if issued.token_type == 'PasswordReset' else 'Email verification'
        print(f'\n[DEV] {label} link for {issued.email} (no email was sent):\n      {url}\n', flush=True)
    except Exception:
        pass


def request_password_reset(email, route_path):
    try:
        email = User.validate_email(email)
    except ValueError:
        return RESET_RESPONSE
    candidate = User.get_by_email(email)
    if candidate is None:
        return RESET_RESPONSE
    issued = None
    with logic_transaction() as connection:
        account = User.get_by_id(candidate['id'], connection=connection, for_update=True)
        if account and account['email'] == email and account['account_status'] == 'Active':
            issued = Token.issue_password_reset(account['id'], connection=connection)
            AuditLog.record(action=AuditAction.PASSWORD_RESET_REQUESTED, entity_type=AuditEntity.USER,
                            connection=connection, target_user_id=account['id'], entity_id=account['id'])
    if issued is not None:
        deliver_issued_token(issued, route_path)
    return RESET_RESPONSE


def validate_password_reset_token(raw_token):
    return Token.get_valid_token(raw_token, 'PasswordReset') is not None


def validate_email_verification_token(raw_token):
    return Token.get_valid_token(raw_token, 'EmailVerification') is not None


def complete_password_reset(raw_token, new_password):
    if not validate_password_reset_token(raw_token):
        raise ValidationError(INVALID_TOKEN)
    password_hash = hash_password(new_password)
    with logic_transaction() as connection:
        token = Token.consume_password_reset(raw_token, connection=connection)
        if token is None:
            raise ValidationError(INVALID_TOKEN)
        uid = token['user_id']
        if not User.update_password_hash(uid, password_hash, connection=connection):
            raise ConflictError('Password could not be updated.')
        AuditLog.record(action=AuditAction.PASSWORD_RESET_COMPLETED, entity_type=AuditEntity.USER,
                        connection=connection, target_user_id=uid, entity_id=uid)
    return True


def resend_verification_email(user_id, session_version, route_path):
    validate_session(user_id, session_version)
    with logic_transaction() as connection:
        account = User.get_by_id(user_id, connection=connection, for_update=True)
        if (not account or account['session_version'] != session_version
                or account['account_status'] not in ('Active', 'Pending')):
            raise AuthenticationError('Your session is no longer valid.')
        if account['email_verified_at'] is not None:
            return mail.EmailDeliveryResult('Skipped', 'AlreadyVerified')
        issued = Token.issue_email_verification(user_id, connection=connection)
    return deliver_issued_token(issued, route_path)


def complete_email_verification(raw_token):
    with logic_transaction() as connection:
        Role.lock_admin_guard(connection)
        token = Token.consume_email_verification(raw_token, connection=connection)
        if token is None:
            raise ValidationError(INVALID_TOKEN)
        uid = token['user_id']
        if not User.verify_email(uid, token['email'], connection=connection):
            raise ConflictError('Email could not be verified.')
        AuditLog.record(action=AuditAction.EMAIL_VERIFIED, entity_type=AuditEntity.USER,
                        connection=connection, target_user_id=uid, entity_id=uid)
    return True
