"""Internal SMTP delivery; callers must commit database changes first."""
import os
import ssl
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.headerregistry import Address
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / '.env')


class EmailConfigurationError(RuntimeError):
    """Invalid email configuration (never includes credential values)."""


@dataclass(frozen=True)
class EmailDeliveryResult:
    status: str
    error_code: str = ''

    @property
    def sent(self):
        return self.status == 'Sent'


@dataclass(frozen=True)
class SMTPConfig:
    host: str
    port: int
    username: str = field(repr=False)
    password: str = field(repr=False)
    security: str
    timeout: int
    sender: str
    sender_name: str


def _flag(name):
    value = os.getenv(name, '0')
    if value not in ('0', '1'):
        raise EmailConfigurationError(f'{name} must be 0 or 1.')
    return value == '1'


def _address(value):
    if not isinstance(value, str) or any(c in value for c in '\r\n'):
        raise ValueError('Invalid email address.')
    try:
        address = Address(addr_spec=value)
        if not address.username or not address.domain or not address.addr_spec.isascii():
            raise ValueError
        return address
    except Exception:
        raise ValueError('Invalid email address.') from None


def get_email_config():
    try:
        host = os.getenv('SMTP_HOST', '').strip()
        port = int(os.getenv('SMTP_PORT', '587'))
        timeout = int(os.getenv('SMTP_TIMEOUT', '10'))
        security = os.getenv('SMTP_SECURITY', 'STARTTLS').upper()
        username = os.getenv('SMTP_USERNAME', '')
        password = os.getenv('SMTP_PASSWORD', '')
        sender = _address(os.getenv('EMAIL_FROM_ADDRESS', '')).addr_spec
        name = os.getenv('EMAIL_FROM_NAME', 'ACM')
        if (not host or not 1 <= port <= 65535 or not 1 <= timeout <= 120
                or security not in ('STARTTLS', 'TLS') or bool(username) != bool(password)
                or '\r' in name or '\n' in name):
            raise ValueError
        return SMTPConfig(host, port, username, password, security, timeout, sender, name)
    except (ValueError, TypeError):
        raise EmailConfigurationError('Invalid SMTP configuration.') from None


def send_email(recipient, subject, body):
    """Return a sanitized outcome; Sent means SMTP accepted, not inbox delivery."""
    recipient = _address(recipient)
    if not isinstance(subject, str) or not subject.strip() or any(c in subject for c in '\r\n'):
        raise ValueError('Invalid email subject.')
    if not isinstance(body, str) or not body.strip():
        raise ValueError('Invalid email body.')
    try:
        if _flag('ACM_TEST_MODE'):
            return EmailDeliveryResult('Skipped', 'TestMode')
        if not _flag('EMAIL_ENABLED'):
            return EmailDeliveryResult('Skipped', 'Disabled')
        config = get_email_config()
    except EmailConfigurationError:
        return EmailDeliveryResult('Failed', 'ConfigurationError')
    message = EmailMessage()
    message['From'] = Address(display_name=config.sender_name, addr_spec=config.sender)
    message['To'] = recipient
    message['Subject'] = subject
    message.set_content(body)
    client = None
    try:
        context = ssl.create_default_context()
        if config.security == 'TLS':
            client = smtplib.SMTP_SSL(config.host, config.port, timeout=config.timeout, context=context)
        else:
            client = smtplib.SMTP(config.host, config.port, timeout=config.timeout)
            client.ehlo()
            client.starttls(context=context)
            client.ehlo()
        if config.username:
            client.login(config.username, config.password)
        refused = client.send_message(message)
        if refused:
            return EmailDeliveryResult('Failed', 'RecipientRejected')
        return EmailDeliveryResult('Sent')
    except smtplib.SMTPAuthenticationError:
        return EmailDeliveryResult('Failed', 'AuthenticationFailed')
    except smtplib.SMTPRecipientsRefused:
        return EmailDeliveryResult('Failed', 'RecipientRejected')
    except (smtplib.SMTPException, OSError):
        return EmailDeliveryResult('Failed', 'TransportError')
    finally:
        if client is not None:
            try:
                client.quit()
            except (smtplib.SMTPException, OSError):
                client.close()


def _action_url(url):
    """Accept only HTTPS links on the configured trusted origin."""
    try:
        if not isinstance(url, str) or any(c.isspace() or c == '\\' for c in url):
            raise ValueError
        base = urlsplit(os.getenv('APP_BASE_URL', ''))
        target = urlsplit(url)
        def origin(p):
            if p.scheme != 'https' or not p.hostname or p.username is not None or p.password is not None:
                raise ValueError
            return p.hostname.lower(), p.port or 443
        if origin(base) != origin(target) or target.fragment:
            raise ValueError
        return url
    except (ValueError, TypeError):
        raise EmailConfigurationError('Invalid application action URL.') from None


def send_verification_email(recipient, verification_url):
    url = _action_url(verification_url)
    return send_email(recipient, 'Verify your ACM email address',
                      f'Confirm your email address using this link:\n\n{url}\n\nIf you did not request this, ignore this message.')


def send_password_reset_email(recipient, reset_url):
    url = _action_url(reset_url)
    return send_email(recipient, 'Reset your ACM password',
                      f'Reset your password using this link:\n\n{url}\n\nIf you did not request this, ignore this message.')


def send_application_decision_email(recipient, approved):
    if type(approved) is not bool:
        raise ValueError('Invalid application decision.')
    decision = 'approved' if approved else 'rejected'
    return send_email(recipient, 'ACM volunteer application update',
                      f'Your volunteer application has been {decision}. Sign in to ACM for details.')


def send_notification_email(recipient, title, message):
    return send_email(recipient, title, message)
