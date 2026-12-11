"""Read-only account information clients for Enable Banking and Teller."""

import base64
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re
import ssl
from tempfile import NamedTemporaryFile
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_der_public_key, load_pem_private_key, load_pem_public_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
import httpx
import jwt

from .db import now

ENABLE_SOURCE = "enablebank"
TELLER_SOURCE = "teller"
BANK_SOURCES = (ENABLE_SOURCE, TELLER_SOURCE)
HISTORY_DAYS = 90
PAGE_SIZE = 100


class BankProviderError(Exception):
    def __init__(self, code, *, reconnect=False):
        super().__init__(code)
        self.code = code
        self.reconnect = reconnect


def provider_json(client, method, path, provider, **kwargs):
    try:
        with client.stream(method, path, **kwargs) as response:
            chunks = bytearray()
            for chunk in response.iter_bytes():
                chunks.extend(chunk)
                if len(chunks) > 8_000_000:
                    raise BankProviderError(provider + "_RESPONSE_TOO_LARGE")
            if response.is_success:
                return json.loads(chunks, parse_float=Decimal) if chunks else None
            try:
                error = json.loads(chunks) if chunks else {}
            except ValueError:
                error = {}
            error = error if isinstance(error, dict) else {}
            code = error.get("error") or error.get("code")
            if isinstance(code, dict):
                code = code.get("code")
            if response.status_code in {401, 403} or str(code) in {
                "EXPIRED_SESSION", "EXPIREDSESSION", "REVOKED_SESSION", "CLOSED_SESSION", "SESSION_DOES_NOT_EXIST",
                "ASPSP_PSU_ACTION_REQUIRED",
            }:
                raise BankProviderError(provider + "_AUTHORIZATION_REQUIRED", reconnect=True)
            if response.status_code == 429 or code == "ASPSP_RATE_LIMIT_EXCEEDED":
                raise BankProviderError(provider + "_RATE_LIMIT")
            raise BankProviderError(provider + "_UNAVAILABLE")
    except (httpx.HTTPError, ValueError):
        raise BankProviderError(provider + "_BAD_RESPONSE") from None


def text_value(value, default=""):
    return value.strip() if isinstance(value, str) and value.strip() else default


def required_id(value, pattern):
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError("Invalid provider identifier")
    return value


def currency_code(value):
    return required_id(value, r"[A-Z]{3}")


def safe_amount(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or abs(amount) >= Decimal("1e16"):
        raise ValueError("Invalid amount")
    return amount


def day_string(value):
    return date.fromisoformat(value).isoformat()


def fingerprint(*values):
    body = json.dumps(values, separators=(",", ":"), ensure_ascii=False)
    return sha256(body.encode()).hexdigest()


def account_entry(identity, name, currency, amount, *, country, kind="depository", subtype=None, mask=None):
    return {"account_id": identity, "name": name, "type": kind, "subtype": subtype, "mask": mask,
            "country": country, "balances": {"current": amount, "iso_currency_code": currency}}


def transaction_entry(account, identity, day, amount, currency, merchant, description):
    # The shared ledger importer uses a positive outflow amount from its feed.
    return {"account_id": account, "transaction_id": fingerprint(account, identity), "date": day_string(day),
            "amount": amount, "iso_currency_code": currency, "name": merchant, "original_description": description}


def parse_enable_key(pem):
    key = load_pem_private_key(pem.strip().replace("\\n", "\n").encode(), password=None)
    if not isinstance(key, RSAPrivateKey) or key.key_size < 2048:
        raise ValueError("Expected an RSA private key")
    return key


class EnableBanking:
    def __init__(self, application_id, private_key):
        self.application_id = application_id
        self.key = parse_enable_key(private_key)

    def request(self, method, path, **kwargs):
        issued = int(now().timestamp())
        token = jwt.encode({"iss": "enablebanking.com", "aud": "api.enablebanking.com", "iat": issued,
                            "exp": issued + 300}, self.key, algorithm="RS256",
                           headers={"kid": self.application_id})
        with httpx.Client(base_url="https://api.enablebanking.com", timeout=12, trust_env=False,
                          headers={"Authorization": "Bearer " + token}) as client:
            return provider_json(client, method, path, "ENABLE_BANKING", **kwargs)

    def banks(self, country):
        result = self.request("GET", "/aspsps", params={"country": country, "psu_type": "personal"})
        return [row for row in result["aspsps"] if "personal" in row.get("psu_types", ["personal"]) and row.get("country") == country]

    def authorize(self, bank, state, callback):
        duration = int(bank["maximum_consent_validity"])
        if duration < 1:
            raise BankProviderError("ENABLE_BANKING_CONSENT_UNAVAILABLE")
        return self.request("POST", "/auth", json={
            "access": {"balances": True, "transactions": True, "transactions_extended_history": False,
                       "valid_until": (now() + timedelta(seconds=min(duration, 180 * 86400))).isoformat(timespec="seconds")},
            "aspsp": {"name": bank["name"], "country": bank["country"]}, "state": state,
            "redirect_url": callback, "psu_type": "personal",
        })

    def complete(self, code):
        return self.request("POST", "/sessions", json={"code": code})

    def revoke(self, session_id):
        self.request("DELETE", f"/sessions/{UUID(session_id)}")

    def fetch(self, credential, since):
        accounts, transactions = [], []
        for entry in credential["accounts"]:
            uid = UUID(entry["uid"])
            base = f"/accounts/{uid}"
            balances = self.request("GET", base + "/balances")["balances"]
            currency = entry["currency"]
            if not currency:
                reported = {row.get("balance_amount", {}).get("currency") for row in balances} - {None, "XXX"}
                if len(reported) != 1:
                    raise BankProviderError("ENABLE_BANKING_ACCOUNT_CURRENCY_UNAVAILABLE")
                currency = currency_code(next(iter(reported)))
            chosen = next((row for kind in ("ITBD", "CLBD", "ITAV", "CLAV", "OPBD")
                           for row in balances if row.get("balance_type") == kind and
                           row.get("balance_amount", {}).get("currency") == currency), None)
            balance = safe_amount(chosen["balance_amount"]["amount"]) if chosen else None
            kind = {"SVGS": "savings", "CARD": "credit card", "LOAN": "loan"}.get(entry.get("type"))
            if balance is not None and kind in {"credit card", "loan"}:
                balance = -balance
            accounts.append(account_entry(entry["id"], entry["name"], currency, balance,
                                          country=credential["country"], subtype=kind, mask=entry.get("mask"),
                                          kind={"credit card": "credit", "loan": "loan"}.get(kind, "depository")))
            params = {"date_from": since.isoformat(), "transaction_status": "BOOK"}
            seen = set()
            duplicates = Counter()
            for _ in range(100):
                page = self.request("GET", base + "/transactions", params=params)
                for row in page["transactions"]:
                    if row.get("status") not in (None, "BOOK"):
                        continue
                    indicator = row["credit_debit_indicator"]
                    if indicator not in {"CRDT", "DBIT"}:
                        raise ValueError("Invalid transaction direction")
                    amount_data = row["transaction_amount"]
                    amount = abs(safe_amount(amount_data["amount"])) * (1 if indicator == "DBIT" else -1)
                    day = row.get("booking_date") or row.get("value_date") or row.get("transaction_date")
                    transaction_currency = currency_code(amount_data["currency"])
                    description = " · ".join(text_value(line) for line in row.get("remittance_information") or ()).strip(" ·")
                    counterparty = row.get("creditor" if indicator == "DBIT" else "debtor") or {}
                    merchant = text_value(counterparty.get("name"), description or "Bank transaction")
                    identity = row.get("entry_reference") or row.get("transaction_id")
                    if not identity:
                        base_id = fingerprint(day, str(amount), transaction_currency, merchant, description)
                        duplicates[base_id] += 1
                        identity = f"{base_id}:{duplicates[base_id]}"
                    transactions.append(transaction_entry(entry["id"], identity, day, amount, transaction_currency,
                                                          merchant, description or merchant))
                continuation = page.get("continuation_key")
                if not continuation:
                    break
                if continuation in seen:
                    raise BankProviderError("ENABLE_BANKING_PAGINATION")
                seen.add(continuation)
                params["continuation_key"] = continuation
            else:
                raise BankProviderError("ENABLE_BANKING_PAGINATION")
        return accounts, transactions


def teller_configured(settings):
    live = settings.teller_environment != "sandbox"
    return bool(settings.teller_application_id and settings.teller_signing_key and
                (not live or (settings.teller_certificate and settings.teller_private_key)))


def decode_b64(value):
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def teller_signing_key(value):
    key_data = value.strip().replace("\\n", "\n")
    if key_data.startswith("-----BEGIN"):
        key = load_pem_public_key(key_data.encode())
    else:
        raw = decode_b64(key_data)
        key = Ed25519PublicKey.from_public_bytes(raw) if len(raw) == 32 else load_der_public_key(raw)
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("Expected an Ed25519 public key")
    return key


def verify_teller_enrollment(settings, nonce, body, access_token):
    try:
        key = teller_signing_key(settings.teller_signing_key.get_secret_value())
        message = ".".join((nonce, access_token, body.user_id, body.enrollment_id, settings.teller_environment))
        for signature in body.signatures:
            try:
                key.verify(decode_b64(signature), sha256(message.encode()).digest())
                return True
            except (ValueError, InvalidSignature):
                continue
    except (ValueError, TypeError):
        raise BankProviderError("TELLER_SIGNING_KEY_INVALID") from None
    return False


class Teller:
    def __init__(self, settings, token):
        self.settings = settings
        self.token = token

    def client(self):
        context = ssl.create_default_context()
        if self.settings.teller_environment != "sandbox":
            if not teller_configured(self.settings):
                raise BankProviderError("TELLER_NOT_CONFIGURED")
            try:
                with NamedTemporaryFile() as cert, NamedTemporaryFile() as key:
                    for target, value in ((cert, self.settings.teller_certificate), (key, self.settings.teller_private_key)):
                        target.write(value.get_secret_value().replace("\\n", "\n").encode())
                        target.flush()
                    context.load_cert_chain(cert.name, key.name)
            except (OSError, ValueError):
                raise BankProviderError("TELLER_CERTIFICATE_INVALID") from None
        return httpx.Client(base_url="https://api.teller.io", auth=(self.token, ""),
                            verify=context, timeout=12, trust_env=False)

    def accounts(self, client, enrollment):
        rows = provider_json(client, "GET", "/accounts", "TELLER")
        return [row for row in rows if row.get("enrollment_id") == enrollment and row.get("status") != "closed"]

    def revoke(self):
        with self.client() as client:
            provider_json(client, "DELETE", "/accounts", "TELLER")

    def fetch(self, enrollment, since):
        accounts, transactions = [], []
        with self.client() as client:
            for row in self.accounts(client, enrollment):
                identity = required_id(row["id"], r"acc_[A-Za-z0-9_-]{1,150}")
                currency = currency_code(row["currency"])
                base = f"/accounts/{identity}"
                kind = row.get("type", "depository")
                links = row.get("links") or {}
                balance = None
                if links.get("balances"):
                    payload = provider_json(client, "GET", base + "/balances", "TELLER")
                    value = payload.get("ledger")
                    balance = safe_amount(value) if value is not None else None
                subtype = text_value(row.get("subtype")).replace("_", " ") or None
                accounts.append(account_entry(identity, text_value(row.get("name"), "Bank account"),
                                               currency, balance, country="US", kind=kind,
                                               subtype=subtype, mask=text_value(row.get("last_four"))[:4] or None))
                if not links.get("transactions"):
                    continue
                params = {"start_date": since.isoformat(), "count": PAGE_SIZE}
                seen = set()
                for _ in range(100):
                    page = provider_json(client, "GET", base + "/transactions", "TELLER", params=params)
                    for transaction in page:
                        if transaction.get("account_id") != identity:
                            raise ValueError("Mismatched transaction account")
                        if transaction.get("status") != "posted":
                            continue
                        description = text_value(transaction.get("description"), "Bank transaction")
                        counterparty = (transaction.get("details") or {}).get("counterparty") or {}
                        transactions.append(transaction_entry(identity, transaction["id"], transaction["date"],
                                                              safe_amount(transaction["amount"]), currency,
                                                              text_value(counterparty.get("name"), description), description))
                    if len(page) < PAGE_SIZE:
                        break
                    cursor = page[-1]["id"]
                    if cursor in seen:
                        raise BankProviderError("TELLER_PAGINATION")
                    seen.add(cursor)
                    params["from_id"] = cursor
                else:
                    raise BankProviderError("TELLER_PAGINATION")
        if not accounts:
            raise BankProviderError("TELLER_NO_ACCOUNTS", reconnect=True)
        return accounts, transactions


PROVIDER_PAYLOAD_ERRORS = (ValueError, KeyError, TypeError, AttributeError, InvalidOperation)
