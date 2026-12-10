"""Choose and use Daymark's outgoing email transport: saved SMTP, server SMTP, then Brevo."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
import json
import logging
import smtplib
import ssl

from cryptography.fernet import InvalidToken
import httpx

from .config import smtp_problem
from .db import InstanceSecret
from .market_credentials import cipher
from .runtime_integrations import brevo_settings

SMTP_CONFIG = "smtp_config"
TIMEOUT = 10
logger = logging.getLogger(__name__)


class EmailUnavailable(Exception):
    """The mail service refused or could not be reached. Carries no server response or credentials."""


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    security: str
    username: str | None
    password: str | None = field(repr=False)
    sender: str
    ca_bundle: str | None = None

    @property
    def problem(self):
        return smtp_problem(self.host, self.port, self.security, self.username, self.password, self.sender)


@dataclass(frozen=True)
class Transport:
    source: str  # "daymark" (saved in Admin), "server" (environment), or "brevo"
    smtp: SmtpConfig | None = None
    brevo_key: str | None = field(default=None, repr=False)
    brevo_sender: str | None = None

    @property
    def name(self):
        return "The SMTP server" if self.smtp else "Brevo"


def saved_smtp(db, settings):
    stored = db.get(InstanceSecret, SMTP_CONFIG)
    if stored is None:
        return None
    try:
        config = SmtpConfig(**json.loads(cipher(settings).decrypt(stored.ciphertext.encode())))
        if config.problem:
            raise ValueError
    except (InvalidToken, TypeError, ValueError):
        logger.warning("The saved SMTP configuration could not be read and is being ignored")
        return None
    return config


def save_smtp(db, settings, config):
    values = asdict(config)
    values.pop("ca_bundle")
    ciphertext = cipher(settings).encrypt(json.dumps(values).encode()).decode()
    stored = db.get(InstanceSecret, SMTP_CONFIG)
    if stored is None:
        db.add(InstanceSecret(name=SMTP_CONFIG, ciphertext=ciphertext))
    else:
        stored.ciphertext = ciphertext


def server_smtp(settings):
    if not (settings.smtp_host and settings.smtp_sender_email):
        return None
    return SmtpConfig(
        host=settings.smtp_host, port=settings.smtp_port, security=settings.smtp_security,
        username=settings.smtp_username or None,
        password=settings.smtp_password.get_secret_value() if settings.smtp_password else None,
        sender=settings.smtp_sender_email,
        ca_bundle=settings.smtp_ca_bundle,
    )


def email_transport(db, settings):
    if config := saved_smtp(db, settings):
        return Transport("daymark", config)
    if config := server_smtp(settings):
        return Transport("server", config)
    key, sender = brevo_settings(db, settings)
    if key and sender:
        return Transport("brevo", brevo_key=key, brevo_sender=sender)
    return None


def notification_email_available(db, settings):
    """Scheduled email needs a transport and the worker that sends it."""
    return bool(settings.broker_url) and email_transport(db, settings) is not None


def connect(config):
    """Open an authenticated SMTP session. The caller closes it."""
    context = ssl.create_default_context()
    if config.ca_bundle:
        context.load_verify_locations(cafile=config.ca_bundle)
    if config.security == "tls":
        client = smtplib.SMTP_SSL(config.host, config.port, timeout=TIMEOUT, context=context)
    else:
        client = smtplib.SMTP(config.host, config.port, timeout=TIMEOUT)
    try:
        if config.security == "starttls":
            client.starttls(context=context)
        client.ehlo_or_helo_if_needed()
        if config.username:
            client.login(config.username, config.password)
    except BaseException:
        client.close()
        raise
    return client


def verify_smtp(config):
    """Connect and sign in without sending a message."""
    try:
        with connect(config):
            pass
    except (OSError, ValueError):  # smtplib and TLS errors are OSError; unencodable credentials are ValueError
        raise EmailUnavailable from None


def send_smtp(config, to, subject, text):
    try:
        message = EmailMessage()
        message["From"] = formataddr(("Daymark", config.sender))
        message["To"] = to
        message["Subject"] = subject
        message["Date"] = formatdate(usegmt=True)
        message["Message-ID"] = make_msgid(domain=config.sender.rpartition("@")[2])
        message.set_content(text)
        with connect(config) as client:
            client.send_message(message)
    except (OSError, ValueError):
        raise EmailUnavailable from None


def send_brevo(http, transport, to, subject, text, key=None):
    try:
        http.post("https://api.brevo.com/v3/smtp/email", headers={
            "api-key": transport.brevo_key,
        }, json={
            "sender": {"name": "Daymark", "email": transport.brevo_sender},
            "to": [{"email": to}], "subject": subject, "textContent": text,
            **({"headers": {"IdempotencyKey": key}} if key else {}),
        }).raise_for_status()
    except httpx.HTTPError:
        raise EmailUnavailable from None


@contextmanager
def email_sender(settings, transport):
    """Yield send(to, subject, text, key=None), which raises EmailUnavailable when a message is not accepted."""
    if transport.smtp:
        yield lambda to, subject, text, key=None: send_smtp(transport.smtp, to, subject, text)
    else:
        with httpx.Client(timeout=TIMEOUT, trust_env=False) as http:
            yield lambda to, subject, text, key=None: send_brevo(http, transport, to, subject, text, key)
