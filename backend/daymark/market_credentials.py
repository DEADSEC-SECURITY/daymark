"""Read Finnhub credentials from Daymark's encrypted store or server configuration."""

from cryptography.fernet import Fernet

from .db import InstanceSecret

FINNHUB_KEY = "finnhub_api_key"


def finnhub_key(db, settings):
    stored = db.get(InstanceSecret, FINNHUB_KEY)
    if stored is not None:
        return cipher(settings).decrypt(stored.ciphertext.encode()).decode()
    return settings.finnhub_api_key.get_secret_value() if settings.finnhub_api_key else None


def save_finnhub_key(db, settings, key):
    ciphertext = cipher(settings).encrypt(key.encode()).decode()
    stored = db.get(InstanceSecret, FINNHUB_KEY)
    if stored is None:
        db.add(InstanceSecret(name=FINNHUB_KEY, ciphertext=ciphertext))
    else:
        stored.ciphertext = ciphertext


def cipher(settings):
    return Fernet(settings.encryption_key.get_secret_value())
