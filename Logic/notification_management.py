"""Personal notifications and trusted email queue processing."""
import os
from contextlib import contextmanager
from Logic.authentication import validate_session
from Logic.logic_utils import (AuthenticationError, ValidationError, NotFoundError,
                               logic_transaction)
from Logic.email_delivery import (send_notification_email, get_email_config)
from Model.user_model import User
from Model.notification_model import Notification
from Model.user_event_preferences_model import UserEventPreferences
from Model.user_event_subscription_model import UserEventSubscription


@contextmanager
def _personal_transaction(user_id, session_version):
    with logic_transaction() as connection:
        # Validate types before acquiring the account lock; recheck after locking.
        if type(user_id) is not int or not 1 <= user_id <= 2147483647:
            raise AuthenticationError('Your session is no longer valid.')
        User.get_by_id(user_id, connection=connection, for_update=True)
        identity = validate_session(user_id, session_version, connection=connection)
        if not identity.has_full_access:
            raise AuthenticationError('Full account access is required.')
        try:
            yield connection
        except ValueError as error:
            raise ValidationError(str(error)) from error


def get_my_notifications(user_id, session_version, unread_only=False,
                         notification_type=None, event_id=None, limit=100, offset=0):
    with _personal_transaction(user_id, session_version) as connection:
        return Notification.get_user_notifications(user_id, unread_only=unread_only,
            notification_type=notification_type, event_id=event_id, limit=limit,
            offset=offset, connection=connection)


def get_my_notification(user_id, session_version, notification_id):
    with _personal_transaction(user_id, session_version) as connection:
        record = Notification.get_by_id(notification_id, user_id, connection=connection)
        if record is None:
            raise NotFoundError('Notification not found.')
        return record


def count_my_unread_notifications(user_id, session_version):
    with _personal_transaction(user_id, session_version) as connection:
        return Notification.count_unread_notifications(user_id, connection=connection)


def set_my_notification_read(user_id, session_version, notification_id, is_read):
    with _personal_transaction(user_id, session_version) as connection:
        is_read = Notification.validate_boolean(is_read, 'Read status')
        method = Notification.mark_as_read if is_read else Notification.mark_as_unread
        if not method(notification_id, user_id, connection=connection):
            raise NotFoundError('Notification not found.')
        return True


def mark_my_notification_as_read(user_id, session_version, notification_id):
    return set_my_notification_read(user_id, session_version, notification_id, True)


def mark_my_notification_as_unread(user_id, session_version, notification_id):
    return set_my_notification_read(user_id, session_version, notification_id, False)


def mark_all_my_notifications_as_read(user_id, session_version):
    with _personal_transaction(user_id, session_version) as connection:
        return Notification.mark_all_as_read(user_id, connection=connection)


def get_my_event_preferences(user_id, session_version):
    with _personal_transaction(user_id, session_version) as connection:
        return UserEventPreferences.get_by_user_id(user_id, connection=connection)


def set_my_event_subscription(user_id, session_version, event_type_id, notify_enabled):
    with _personal_transaction(user_id, session_version) as connection:
        return UserEventPreferences.set_notification_preference(user_id, event_type_id,
            notify_enabled, connection=connection)


def add_my_event_interest(user_id, session_version, event_type_id):
    with _personal_transaction(user_id, session_version) as connection:
        return UserEventPreferences.add_interest(user_id, event_type_id, connection=connection)


def remove_my_event_interest(user_id, session_version, event_type_id):
    with _personal_transaction(user_id, session_version) as connection:
        return UserEventPreferences.remove_interest(user_id, event_type_id, connection=connection)


def get_my_event_subscriptions(user_id, session_version):
    """Return the caller's individual and inherited event subscription states."""
    with _personal_transaction(user_id, session_version) as connection:
        return UserEventSubscription.get_by_user_id(user_id, connection=connection)


def get_my_individual_event_subscription(user_id, session_version, event_id):
    """Return the caller's effective subscription state for one event."""
    with _personal_transaction(user_id, session_version) as connection:
        state = UserEventSubscription.get_subscription_state(
            user_id, event_id, connection=connection)
        if state is None:
            raise NotFoundError('Event not found.')
        return state


def set_my_individual_event_subscription(user_id, session_version, event_id, notify_enabled):
    """Save an explicit override and return the resulting subscription state."""
    with _personal_transaction(user_id, session_version) as connection:
        UserEventSubscription.validate_event_id(event_id)
        notify_enabled = Notification.validate_boolean(notify_enabled, 'Notify enabled')
        try:
            return UserEventSubscription.set_subscription(
                user_id, event_id, notify_enabled, connection=connection)
        except ValueError as error:
            if str(error) == 'Event not found.':
                raise NotFoundError('Event not found.') from error
            raise


def reset_my_individual_event_subscription(user_id, session_version, event_id):
    """Remove an override and return the restored inherited state."""
    with _personal_transaction(user_id, session_version) as connection:
        UserEventSubscription.validate_event_id(event_id)
        try:
            return UserEventSubscription.remove_override(
                user_id, event_id, connection=connection)
        except ValueError as error:
            if str(error) == 'Event not found.':
                raise NotFoundError('Event not found.') from error
            raise


def create_notification(user_id, title, message, notification_type='System',
                        event_id=None, channels=('InApp', 'Email'), connection=None):
    """Trusted callers only. Never expose as a generic user-facing route.

    Do not include secrets or sensitive account data in notification content.
    A supplied transaction is owned by the caller.
    """
    try:
        channels = Notification.validate_channels(channels)
        if 'SMS' in channels:
            raise ValueError('SMS delivery is not supported in this release.')
        if connection is not None:
            if not connection.in_transaction:
                raise RuntimeError('An active transaction is required.')
            return Notification.create(user_id, title, message, notification_type,
                event_id, channels, connection=connection)
        with logic_transaction() as connection:
            return Notification.create(user_id, title, message, notification_type,
                event_id, channels, connection=connection)
    except ValueError as error:
        raise ValidationError(str(error)) from error


def recover_abandoned_email_deliveries(limit=100):
    """Never automatically retransmit an abandoned claim."""
    recovered = 0
    for row in Notification.get_abandoned_deliveries(limit=limit):
        if row['channel'] != 'Email':
            continue
        with logic_transaction() as connection:
            changed = Notification.recover_abandoned_delivery(row['id'], connection,
                                                               retryable=False)
        recovered += int(changed)
    return recovered


def process_email_deliveries(limit=100):
    """Trusted worker; no SMTP inside a database transaction."""
    Notification.validate_pagination(limit, 0)
    counts = dict(sent=0, failed=0, skipped=0, uncertain=0)
    if os.getenv('ACM_TEST_MODE', '0') != '0' or os.getenv('EMAIL_ENABLED', '0') != '1':
        return counts
    get_email_config()  # Fail before claiming work if configuration is invalid.
    for row in Notification.get_eligible_deliveries(channel='Email', limit=limit):
        with logic_transaction() as connection:
            claim = Notification.claim_delivery(row['id'], connection)
        if claim is None or claim.channel != 'Email':
            counts['skipped'] += 1
            continue
        with logic_transaction() as connection:
            valid = Notification.validate_delivery_claim(claim.id, claim.claim_token,
                                                          claim.recipient, connection)
        if not valid:
            counts['skipped'] += 1
            continue
        try:
            result = send_notification_email(claim.recipient, claim.title, claim.message)
            sent = result.sent
            code = {'RecipientRejected': 'ProviderRejected',
                    'AuthenticationFailed': 'AuthenticationFailed',
                    'ConfigurationError': 'ConfigurationError',
                    'TransportError': 'UnknownError'}.get(result.error_code, 'UnknownError')
            if result.status == 'Skipped':
                code = 'ConfigurationError'
        except Exception:
            sent, code = False, 'UnknownError'
        with logic_transaction() as connection:
            if sent:
                changed = Notification.mark_delivery_sent(claim.id, claim.claim_token, connection)
            else:
                # SMTP currently cannot distinguish pre-send failures from ambiguous acceptance.
                changed = Notification.mark_delivery_failed(claim.id, claim.claim_token,
                    code, connection, retryable=False)
        counts['sent' if sent and changed else 'failed' if changed else 'uncertain'] += 1
    return counts
