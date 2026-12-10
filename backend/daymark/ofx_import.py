"""Read bank and credit-card OFX/QFX statements without resolving external entities."""
import re
from datetime import date
from html import unescape

from fastapi import HTTPException


TRANSACTION = re.compile(r"<STMTTRN\s*>(.*?)</STMTTRN\s*>", re.IGNORECASE | re.DOTALL)
FIELD = re.compile(r"<(DTPOSTED|TRNAMT|FITID|NAME|MEMO|PAYEEID)\s*>([^<\r\n]*)", re.IGNORECASE)


def statement_transactions(text, max_rows):
    if not re.search(r"<OFX\s*>", text, flags=re.IGNORECASE) or re.search(r"<!DOCTYPE|<!ENTITY", text, re.IGNORECASE):
        raise HTTPException(422, "Choose a bank or credit-card OFX statement.")
    statements = re.findall(r"<(?:STMTRS|CCSTMTRS)\s*>", text, flags=re.IGNORECASE)
    if len(statements) != 1:
        raise HTTPException(422, "Import one bank or credit-card statement at a time.")
    currency = re.search(r"<CURDEF\s*>\s*([A-Z]{3})\b", text, re.IGNORECASE)
    if not currency:
        raise HTTPException(422, "The OFX statement must specify its currency.")
    starts = len(re.findall(r"<STMTTRN\s*>", text, flags=re.IGNORECASE))
    if starts > max_rows:
        raise HTTPException(422, f"Choose an OFX statement with up to {max_rows:,} transactions.")
    records = TRANSACTION.findall(text)
    if not records or len(records) != starts:
        raise HTTPException(422, "The OFX statement has no complete transactions.")
    return currency[1].upper(), records


def statement_row(record):
    fields = {key.upper(): unescape(value.strip()) for key, value in FIELD.findall(record)}
    identifier = fields.get("FITID", "")
    posted = fields.get("DTPOSTED", "")[:8]
    if not identifier or len(identifier) > 160 or not re.fullmatch(r"[0-9]{8}", posted):
        raise ValueError("The OFX transaction needs a posted date and transaction ID.")
    day = date(int(posted[:4]), int(posted[4:6]), int(posted[6:]))
    name = fields.get("NAME") or fields.get("PAYEEID") or fields.get("MEMO") or "Unknown merchant"
    memo = fields.get("MEMO") or name
    if "\x00" in name or "\x00" in memo:
        raise ValueError("This OFX transaction contains an unsupported character.")
    return day, fields.get("TRNAMT", ""), identifier, name[:250], memo[:4000]
