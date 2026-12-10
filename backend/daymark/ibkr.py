"""Read account valuations from a saved Interactive Brokers Flex report."""

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from time import sleep
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from sqlalchemy import func, select

from .db import Account, BalanceSnapshot, BankItem, Profile, now
from .investments import save_investments
from .ledger import money_minor, sync_item

IBKR_SOURCE = "ibkr"
BASE_URL = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService"
REPORT_LIMIT = 5_000_000
CONFIGURATION_CODES = {"1010", "1011", "1012", "1013", "1014", "1015", "1016", "1020"}


class FlexError(Exception):
    def __init__(self, code, reconnect=False):
        super().__init__(code)
        self.code = code
        self.reconnect = reconnect


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_xml(path, token, query):
    params = urlencode({"t": token, "q": query, "v": "3"})
    request = Request(f"{BASE_URL}/{path}?{params}", headers={"User-Agent": "Daymark/1.0"})
    try:
        # Avoid request logging and redirects because IBKR requires the token in the URL.
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            body = response.read(REPORT_LIMIT + 1)
    except (OSError, URLError, HTTPException):
        raise FlexError("IBKR_UNAVAILABLE") from None
    if len(body) > REPORT_LIMIT or b"<!DOCTYPE" in body or b"<!ENTITY" in body or b"\x00" in body:
        raise FlexError("IBKR_BAD_REPORT", reconnect=True)
    try:
        return ElementTree.fromstring(body)
    except ElementTree.ParseError:
        raise FlexError("IBKR_XML_REQUIRED", reconnect=True) from None


def report(token, query):
    request = read_xml("SendRequest", token, query)
    if request.findtext("Status") != "Success":
        raise provider_error(request)
    reference = request.findtext("ReferenceCode", "")
    if not re.fullmatch(r"[0-9]{1,40}", reference):
        raise FlexError("IBKR_BAD_RESPONSE")
    for pause in (1, 2, 4):
        sleep(pause)
        result = read_xml("GetStatement", token, reference)
        if result.tag == "FlexQueryResponse":
            return result
        if result.findtext("ErrorCode") != "1019":
            raise provider_error(result)
    raise FlexError("IBKR_REPORT_PENDING")


def provider_error(response):
    code = response.findtext("ErrorCode", "")
    if not re.fullmatch(r"10[0-9]{2}", code):
        return FlexError("IBKR_BAD_RESPONSE")
    return FlexError(f"IBKR_{code}", reconnect=code in CONFIGURATION_CODES)


@dataclass(frozen=True)
class Valuation:
    account: str
    alias: str
    currency: str
    day: date
    balance: int


def valuations(document):
    results = {}
    for statement in document.findall("./FlexStatements/FlexStatement"):
        info = statement.find("./AccountInformation")
        rows = statement.findall("./EquitySummaryInBase/EquitySummaryByReportDateInBase")
        for entry in rows:
            if entry.get("model") not in (None, "", "All", "Total"):
                continue
            account = entry.get("accountId") or statement.get("accountId", "")
            # Consolidated totals cannot be assigned to an individual account.
            if not re.fullmatch(r"[A-Z][A-Z0-9]{2,31}", account) or account in {"ALL", "TOTAL", "CONSOLIDATED"}:
                continue
            currency = entry.get("currency") or (info.get("currency", "") if info is not None else "")
            if not re.fullmatch(r"[A-Z]{3}", currency):
                raise FlexError("IBKR_REPORT_FIELDS", reconnect=True)
            try:
                day = date.fromisoformat(entry.get("reportDate", ""))
                if not date(1900, 1, 1) <= day <= now().date():
                    raise ValueError
                total = Decimal(entry.attrib["total"])
                if not total.is_finite() or abs(total) >= Decimal("1e16"):
                    raise ValueError
                balance = money_minor(total)
            except (KeyError, ValueError, InvalidOperation):
                raise FlexError("IBKR_REPORT_FIELDS", reconnect=True) from None
            alias = (entry.get("acctAlias") or entry.get("accountAlias") or "").strip()
            row = Valuation(account, alias[:200], currency, day, balance)
            previous = results.get((account, day))
            if previous and (previous.balance, previous.currency) != (balance, currency):
                raise FlexError("IBKR_REPORT_FIELDS", reconnect=True)
            results[(account, day)] = row
    if not results:
        raise FlexError("IBKR_REPORT_FIELDS", reconnect=True)
    return sorted(results.values(), key=lambda row: row.day)


def save_valuations(db, item, entries):
    accounts = {row.provider_id: row for row in db.scalars(select(Account).where(Account.item_id == item.id))}
    if item.cursor and not {entry.account for entry in entries}.issubset(accounts):
        # A changed query must not silently import an unrelated account into this profile.
        raise FlexError("IBKR_ACCOUNT_SELECTION_CHANGED", reconnect=True)
    latest_days = {account_id: day for account_id, day in db.execute(
        select(BalanceSnapshot.account_id, func.max(BalanceSnapshot.date))
        .where(BalanceSnapshot.profile_id == item.profile_id,
               BalanceSnapshot.account_id.in_([row.id for row in accounts.values()]),
               BalanceSnapshot.source == IBKR_SOURCE)
        .group_by(BalanceSnapshot.account_id))}
    for entry in entries:
        account = accounts.get(entry.account)
        if account is None:
            account = Account(profile_id=item.profile_id, item_id=item.id, provider_id=entry.account,
                              name=entry.alias or f"IBKR account {entry.account[-4:]}", mask=entry.account[-4:],
                              kind="investment", currency=entry.currency, balance=entry.balance)
            db.add(account)
            db.flush()
            accounts[entry.account] = account
        if entry.day >= latest_days.get(account.id, date.min):
            account.balance, account.currency = entry.balance, entry.currency
            if entry.alias:
                account.name = entry.alias
            latest_days[account.id] = entry.day
        snapshot = db.get(BalanceSnapshot, (item.profile_id, account.id, entry.day))
        if snapshot is None:
            db.add(BalanceSnapshot(profile_id=item.profile_id, account_id=account.id, date=entry.day,
                                   balance=entry.balance, currency=entry.currency, source=IBKR_SOURCE))
        elif snapshot.source == IBKR_SOURCE:
            snapshot.balance, snapshot.currency = entry.balance, entry.currency
    return accounts


def sync_connection(factory, plaid, item_id):
    with factory() as db:
        item = db.get(BankItem, item_id)
        if not item:
            return False
        is_ibkr = item.environment == IBKR_SOURCE
        profile_id = item.profile_id
    if not is_ibkr:
        return sync_item(factory, plaid, item_id)

    # Claim the due job before fetching. A crashed worker leaves it due again
    # after the lease expires, and a new credential supersedes an in-flight job.
    with factory.begin() as db:
        db.scalar(select(Profile).where(Profile.id == profile_id).with_for_update())
        item = db.scalar(select(BankItem).where(BankItem.id == item_id).with_for_update())
        if not item or item.status == "disconnected" or not due(item):
            return False
        credential = item.token_ciphertext
        lease = now() + timedelta(minutes=3)
        item.next_sync_at = lease

    failure = None
    try:
        args = json.loads(plaid.open(credential))
        document = report(args["token"], args["query"])
        entries = valuations(document)
    except FlexError as error:
        failure = error
    with factory.begin() as db:
        db.scalar(select(Profile).where(Profile.id == profile_id).with_for_update())
        item = db.scalar(select(BankItem).where(BankItem.id == item_id).with_for_update())
        if (not item or item.token_ciphertext != credential
                or item.next_sync_at.replace(tzinfo=timezone.utc) != lease):
            return False
        if failure is None:
            try:
                accounts = save_valuations(db, item, entries)
                save_investments(db, document, accounts, entries)
            except FlexError as error:
                failure = error
        if failure is not None:
            item.status = "reconnect" if failure.reconnect else "retry"
            item.error_code = failure.code
            item.next_sync_at = now() + timedelta(minutes=30)
            return False
        as_of = datetime.combine(entries[-1].day, time.min, timezone.utc)
        if item.source_updated_at is None or as_of > item.source_updated_at.replace(tzinfo=timezone.utc):
            item.source_updated_at = as_of
        item.last_import_at = now()
        item.cursor = "validated"
        item.status, item.error_code = "ready", None
        item.next_sync_at = now() + timedelta(days=1)
        return True


def due(item):
    return item.status != "reconnect" and item.next_sync_at.replace(tzinfo=timezone.utc) <= now()
