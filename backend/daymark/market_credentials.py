"""Read Finnhub credentials from Daymark's encrypted store or server configuration."""

from cryptography.fernet import Fernet

from .db import InstanceSecret

FINNHUB_KEY = "finnhub_api_key"


def finnhub_key(db, settings):
    stored = read_instance_secret(db, settings, FINNHUB_KEY)
    return stored if stored is not None else settings.finnhub_api_key.get_secret_value() if settings.finnhub_api_key else None


def save_finnhub_key(db, settings, key):
    save_instance_secret(db, settings, FINNHUB_KEY, key)


def read_instance_secret(db, settings, name):
    stored = db.get(InstanceSecret, name)
    return cipher(settings).decrypt(stored.ciphertext.encode()).decode() if stored is not None else None


def save_instance_secret(db, settings, name, value):
    ciphertext = cipher(settings).encrypt(value.encode()).decode()
    stored = db.get(InstanceSecret, name)
    if stored is None:
        db.add(InstanceSecret(name=name, ciphertext=ciphertext))
    else:
        stored.ciphertext = ciphertext


def cipher(settings):
    return Fernet(settings.encryption_key.get_secret_value())
