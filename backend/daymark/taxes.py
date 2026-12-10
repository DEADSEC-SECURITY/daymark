"""Tax-year totals for each country the owner reports to.

Daymark adds up income and realized investment results in each tax place's own currency. Where it has a country's
rates it also estimates the tax on investment income (`tax_estimate`), and it finds when each sale's shares were
bought (`tax_lots`). It does not fill in a return.
"""
import csv
import re
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO
from typing import Literal

from fastapi import HTTPException, Query, Response
from pydantic import BaseModel, Field, StrictInt, StrictStr
from sqlalchemy import and_, delete, func, or_, select

from .db import Account, BankItem, Category, InvestmentSnapshot, InvestmentTrade, TaxPlace, TaxRule, Transaction, now
from .exports import spreadsheet_text
from .fx import REFERENCE_CURRENCIES, CurrencyConversion
from .ledger import account_json
from .reporting_ledger import effective_ledger
from .security import require_profile
from .tax_estimate import checked_answers, estimate, pack_for
from .tax_lots import fifo_matches, result_cents, sale_lots, term_split

MAX_PLACES = 6
TERM_LABELS = {"long": "Long-term", "short": "Short-term", "mixed": "Long-term and short-term", "unknown": "Not known"}
MAX_ITEMS = 500
INCOME_TYPES = ("employment", "interest", "dividends", "rental", "other")
STARTER_TYPES = {"Paychecks": "employment", "Interest": "interest", "Dividends & Capital Gains": "dividends"}
# Owner-made income categories are grouped by the words in their names. A hint matches the start of a word,
# so "rent" finds "Rental income" but not "Current account".
NAME_TYPES = tuple((kind, re.compile(r"\b(?:" + "|".join(hints) + ")")) for kind, hints in (
    ("rental", ("rent", "renda", "arrend")), ("employment", ("salary", "paycheck", "wage", "payroll")),
    ("interest", ("interest", "juro")), ("dividends", ("dividend",))))
TYPE_LABELS = {"employment": "Employment", "interest": "Interest", "dividends": "Dividends", "rental": "Rental",
               "other": "Other income", "gain": "Gain", "loss": "Loss"}
# A broker's report usually ends a day or two back, so a year in progress is flagged only after a longer silence.
REPORT_LAG = timedelta(days=7)
RULE_SUBJECTS = {"account": Account, "category": Category, "transaction": Transaction}


class PlaceInput(BaseModel):
    country: str = Field(pattern=r"^[A-Z]{2}$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    scope: Literal["worldwide", "source"]
    year_start: str = Field(default="01-01", pattern=r"^\d{2}-\d{2}$")


class RuleInput(BaseModel):
    subject: Literal["account", "category", "transaction"]
    subject_id: str = Field(min_length=1, max_length=36)
    # None returns the subject to what the tax place's reach decides.
    included: bool | None


class IncomeTypeInput(BaseModel):
    # None returns the category to the type Daymark picks from its name.
    type: Literal["employment", "interest", "dividends", "rental", "other"] | None


class EstimateInput(BaseModel):
    # Each answer is one of a question's options, or an amount in minor units.
    answers: dict[str, StrictInt | StrictStr] = Field(max_length=20)


class CountryInput(BaseModel):
    country: str | None = Field(pattern=r"^[A-Z]{2}$")


def income_type(chosen, automatic_key, name):
    if chosen:
        return chosen
    if automatic_key in STARTER_TYPES:
        return STARTER_TYPES[automatic_key]
    words = (name or "").lower()
    return next((kind for kind, hints in NAME_TYPES if hints.search(words)), "other")


def tax_year(place, year):
    """The tax year that starts in `year`, as inclusive first and last days."""
    month, day = (int(part) for part in place.year_start.split("-"))
    return date(year, month, day), date(year + 1, month, day) - timedelta(days=1)


def first_tax_year(places, first):
    """The earliest tax year that holds `first`, the day of the oldest record, across the places."""
    if first is None:
        return None
    starts = [tuple(int(part) for part in place.year_start.split("-")) for place in places] or [(1, 1)]
    return first.year - ((first.month, first.day) < max(starts))


def decide(place, rules, country, account_id, category_id=None, transaction_id=None):
    """The most specific choice wins: a transaction, then its category, then its account, then the place's reach."""
    for subject, key in (("transaction", transaction_id), ("category", category_id), ("account", account_id)):
        choice = rules.get((place.id, subject, key)) if key else None
        if choice is not None:
            return choice, subject
    return place.scope == "worldwide" or country == place.country, "scope"


def place_json(place):
    return {"id": place.id, "country": place.country, "currency": place.currency, "scope": place.scope,
            "yearStart": place.year_start}


def profile_places(db, profile_id):
    # A place that counts everything comes first: it is usually the country the owner lives in.
    return list(db.scalars(select(TaxPlace).where(TaxPlace.profile_id == profile_id)
                           .order_by(TaxPlace.scope.desc(), TaxPlace.country)))


def place_rules(db, places, subjects=tuple(RULE_SUBJECTS)):
    rows = db.scalars(select(TaxRule).where(TaxRule.place_id.in_([place.id for place in places]),
                                            TaxRule.subject.in_(subjects)))
    return {(row.place_id, row.subject, row.subject_id): row.included for row in rows}


def ledger_rows(db, profile_id, start, end):
    """Posted income, and uncategorized deposits that may be income, with splits expanded."""
    ledger = effective_ledger(profile_id, start, end)
    return db.execute(
        select(ledger.c.transaction_id, ledger.c.date, ledger.c.currency, ledger.c.account_id, ledger.c.category_id,
               ledger.c.amount, ledger.c.merchant, Category.name, Category.automatic_key, Category.tax_type)
        .outerjoin(Category, and_(Category.profile_id == ledger.c.profile_id, Category.id == ledger.c.category_id))
        .where(or_(Category.kind == "income", and_(Category.id.is_(None), ledger.c.amount > 0,
                                                    ledger.c.refund.is_(False), ledger.c.transfer.is_(False))))
        .order_by(ledger.c.date, ledger.c.transaction_id)).all()


def trade_rows(db, profile_id, end):
    """Every trade up to a day. Earlier years are needed to find when a sale's shares were bought."""
    return list(db.scalars(select(InvestmentTrade).where(
        InvestmentTrade.profile_id == profile_id, InvestmentTrade.date <= end,
    ).order_by(InvestmentTrade.date, InvestmentTrade.provider_id)))


def term_rule(place, year):
    """The country's rule for a long-term sale, when Daymark has it."""
    return (pack_for(place.country, year) or {}).get("longTerm")


def entries(place, window, ledger, trades, fifo, accounts, rules, conversion):
    """Every income line and closing trade in the place's tax year, converted at each date's reference rate."""
    start, end = window
    long_rule = term_rule(place, start.year)

    def minor(original, currency, day):
        """An amount in the place's minor units, or None without an exchange rate for that day."""
        converted = conversion.value(original, currency, day)
        return None if converted is None else int(converted[0].quantize(1, rounding=ROUND_HALF_UP))

    def entry(section, kind, key, day, label, account_id, original, currency, choice, **extra):
        return {"section": section, "type": kind, "id": key, "date": day, "label": label, "accountId": account_id,
                "account": accounts[account_id].nickname or accounts[account_id].name, "original": original,
                "currency": currency, "amount": minor(original, currency, day), "included": choice[0],
                "decidedBy": choice[1],
                "estimated": section == "gains" and currency != place.currency, **extra}

    for row in ledger:
        if not start <= row.date <= end or row.account_id not in accounts:
            continue
        country = accounts[row.account_id].country
        if row.category_id is None:
            # A deposit without a category is reported as a gap. It joins a total once it is categorized.
            choice = decide(place, rules, country, row.account_id)
            yield entry("uncategorized", None, row.transaction_id, row.date, row.merchant, row.account_id,
                        row.amount, row.currency, choice, categoryId=None, category=None)
            continue
        choice = decide(place, rules, country, row.account_id, row.category_id, row.transaction_id)
        yield entry("income", income_type(row.tax_type, row.automatic_key, row.name), row.transaction_id, row.date, row.merchant,
                    row.account_id, row.amount, row.currency, choice, categoryId=row.category_id, category=row.name,
                    rule=rules.get((place.id, "transaction", row.transaction_id)))
    for trade in trades:
        details = trade.details
        if not start <= trade.date <= end or trade.account_id not in accounts:
            continue
        result = result_cents(details)
        if result is None and details.get("side") != "SELL":
            continue
        choice = decide(place, rules, accounts[trade.account_id].country, trade.account_id)
        if result is None:
            yield {"section": "unreported", "type": None, "id": trade.provider_id, "date": trade.date,
                   "label": details.get("symbol", ""), "accountId": trade.account_id, "included": choice[0]}
            continue
        lots, matched = sale_lots(trade, fifo)
        term, long_part = term_split(long_rule, lots, trade.date, result) if long_rule else (None, None)
        # A trade that opens a position has no result. A sale with none still counts when a long-term gain and a
        # short-term loss in it cancel, or the reverse: each side is taxed apart.
        if result == 0 and not long_part:
            continue
        detail = f"{details.get('side', '').title()} {details.get('quantity', '')}".strip()
        bought = sorted({opened for opened, _, _ in lots})
        currency = details.get("currency", "")
        row = entry("gains", "gain" if result > 0 else "loss", trade.provider_id, trade.date, details.get("symbol", ""),
                    trade.account_id, result, currency, choice, detail=detail,
                    acquired=[bought[0], bought[-1]] if bought else None, matchedBy=matched)
        if long_rule:
            row["term"] = term
            if long_part is not None and row["amount"] is not None:
                row["longTerm"] = minor(long_part, currency, trade.date)
                row["shortTerm"] = row["amount"] - row["longTerm"]
        yield row


def summarize(place, window, rows, accounts, rules, coverage):
    """Totals and gaps for one tax place. Lines without an exchange rate are counted as a gap, never as zero."""
    income = {kind: {"type": kind, "total": 0, "categories": {}} for kind in INCOME_TYPES}
    brokers = {}
    gains = {"gains": 0, "losses": 0, "net": 0, "trades": 0, "estimated": False}
    # Where the country taxes long-held sales differently: results by term, and the sales Daymark could not date.
    terms = {"long": 0, "short": 0, "unknownGains": 0, "unknownLosses": 0, "unknownTrades": 0}
    uncategorized = {"count": 0, "total": 0}
    missing_rates = unreported = left_out = 0
    unassigned = set()
    for row in rows:
        if row["section"] != "unreported" and row["decidedBy"] == "scope" and accounts[row["accountId"]].country is None \
                and place.scope == "source":
            unassigned.add(row["accountId"])
        if not row["included"]:
            left_out += row["section"] == "income"
            continue
        if row["section"] == "unreported":
            unreported += 1
            continue
        if row["amount"] is None:
            missing_rates += 1
            continue
        if row["section"] == "uncategorized":
            uncategorized["count"] += 1
            uncategorized["total"] += row["amount"]
        elif row["section"] == "income":
            group = income[row["type"]]
            category = group["categories"].setdefault(row["categoryId"], {
                "id": row["categoryId"], "name": row["category"], "total": 0, "count": 0})
            group["total"] += row["amount"]
            category["total"] += row["amount"]
            category["count"] += 1
        else:
            broker = brokers.setdefault(row["accountId"], {
                "id": row["accountId"], "name": row["account"], "gains": 0, "losses": 0, "net": 0, "trades": 0,
                "estimated": False})
            for total in (gains, broker):
                total["gains" if row["amount"] > 0 else "losses"] += row["amount"]
                total["net"] += row["amount"]
                total["trades"] += 1
                total["estimated"] = total["estimated"] or row["estimated"]
            if "longTerm" in row:
                terms["long"] += row["longTerm"]
                terms["short"] += row["shortTerm"]
            else:
                terms["unknownGains" if row["amount"] > 0 else "unknownLosses"] += row["amount"]
                terms["unknownTrades"] += 1
    types = [{**group, "categories": sorted(group["categories"].values(), key=lambda item: (-item["total"], item["name"]))}
             for group in income.values() if group["categories"]]
    start, end = window
    today = now().date()
    expected = end if today > end else today - REPORT_LAG
    long_rule = term_rule(place, start.year)
    return {
        **place_json(place), "start": start, "end": end,
        "income": {"total": sum(group["total"] for group in types), "types": types, "leftOut": left_out},
        "gains": {**gains, "accounts": sorted(brokers.values(), key=lambda item: item["name"]),
                  "terms": {**terms, "moreThanYears": long_rule["moreThanYears"]} if long_rule else None},
        "estimate": estimate(place, start.year, {**{kind: group["total"] for kind, group in income.items()},
                                                 "gains": gains["net"], "gains_long": terms["long"],
                                                 "gains_short": terms["short"], "unknown_gains": terms["unknownGains"],
                                                 "unknown_losses": terms["unknownLosses"]}),
        "gaps": {
            "unassignedAccounts": sorted(({"id": key, "name": accounts[key].nickname or accounts[key].name}
                                          for key in unassigned), key=lambda item: item["name"]),
            "uncategorized": uncategorized, "missingRates": missing_rates, "unreportedSales": unreported,
            # A broker report that stops before the tax year ends leaves later sales out of the totals.
            "tradesThrough": [{"id": key, "name": accounts[key].nickname or accounts[key].name, "through": through}
                              for key, through in sorted(coverage.items(), key=lambda item: item[1])
                              if key in accounts and through < expected
                              and decide(place, rules, accounts[key].country, key)[0]],
        },
    }


def place_entries(db, profile_id, places, year):
    """Read the ledger and trades once for the span that covers every place's tax year."""
    windows = {place.id: tax_year(place, year) for place in places}
    start = min(window[0] for window in windows.values())
    end = max(window[1] for window in windows.values())
    accounts = {row.id: row for row in db.scalars(select(Account).where(Account.profile_id == profile_id))}
    ledger, trades = ledger_rows(db, profile_id, start, end), trade_rows(db, profile_id, end)
    rules, fifo = place_rules(db, places), fifo_matches(trades)
    today = now().date()
    return accounts, rules, {place.id: (windows[place.id], list(entries(
        place, windows[place.id], ledger, trades, fifo, accounts, rules, CurrencyConversion(place.currency, today),
    ))) for place in places}


def export_csv(place, rows):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(("Section", "Type", "Date", "Description", "Account", "Category", "Amount", "Currency",
                     f"Amount ({place.currency})", "Estimated", "Acquired", "Holding period"))
    for row in rows:
        if not row["included"] or row["section"] not in ("income", "gains") or row["amount"] is None:
            continue
        writer.writerow((
            "Income" if row["section"] == "income" else "Realized gains and losses", TYPE_LABELS[row["type"]],
            row["date"].isoformat(),
            spreadsheet_text(" · ".join(filter(None, (row["label"], row.get("detail"))))), spreadsheet_text(row["account"]),
            spreadsheet_text(row.get("category")), format(Decimal(row["original"]) / 100, ".2f"), row["currency"],
            format(Decimal(row["amount"]) / 100, ".2f"), "Yes" if row["estimated"] else "No",
            " to ".join(day.isoformat() for day in dict.fromkeys(row.get("acquired") or ())),
            TERM_LABELS.get(row.get("term"), "")))
    return buffer.getvalue()


def mount_taxes(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}"
    Year = Query(ge=1990, le=2200)

    def owned_place(db, profile_id, place_id):
        place = db.get(TaxPlace, place_id)
        if place is None or place.profile_id != profile_id:
            raise HTTPException(404, "Tax place not found")
        return place

    def validate_place(body):
        if body.currency not in REFERENCE_CURRENCIES:
            raise HTTPException(422, "Choose a currency with ECB reference rates.")
        try:
            date(2001, *(int(part) for part in body.year_start.split("-")))
        except ValueError:
            raise HTTPException(422, "Choose a real day for the start of the tax year.") from None

    @app.get(prefix + "/tax-places")
    def list_places(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        places = profile_places(db, profile_id)
        categories = db.scalars(select(Category).where(
            Category.profile_id == profile_id, Category.kind == "income", Category.group.is_(False),
            Category.archived_at.is_(None)))
        return {"places": [place_json(place) for place in places], "currencies": REFERENCE_CURRENCIES,
                # `chosen` is the owner's pick. `automatic` is what Daymark picks from the name without one.
                "incomeTypes": [{"categoryId": row.id, "chosen": row.tax_type,
                                 "automatic": income_type(None, row.automatic_key, row.name)} for row in categories],
                "rules": [{"placeId": place, "subject": subject, "subjectId": key, "included": included}
                          for (place, subject, key), included in place_rules(db, places, ("account", "category")).items()]}

    @app.post(prefix + "/tax-places", status_code=201)
    def create_place(profile_id: str, body: PlaceInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        validate_place(body)
        places = profile_places(db, profile_id)
        if any(place.country == body.country for place in places):
            raise HTTPException(409, "This country is already one of your tax places.")
        if len(places) >= MAX_PLACES:
            raise HTTPException(422, f"Daymark tracks up to {MAX_PLACES} tax places.")
        place = TaxPlace(profile_id=profile_id, **body.model_dump())
        db.add(place)
        db.commit()
        return place_json(place)

    @app.put(prefix + "/tax-places/{place_id}")
    def update_place(profile_id: str, place_id: str, body: PlaceInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        validate_place(body)
        place = owned_place(db, profile_id, place_id)
        if any(other.country == body.country and other.id != place.id for other in profile_places(db, profile_id)):
            raise HTTPException(409, "This country is already one of your tax places.")
        if place.country != body.country:
            # Another country asks other questions.
            place.estimate_answers = None
        place.country, place.currency, place.scope, place.year_start = body.country, body.currency, body.scope, body.year_start
        db.commit()
        return place_json(place)

    @app.delete(prefix + "/tax-places/{place_id}", status_code=204)
    def delete_place(profile_id: str, place_id: str, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        db.delete(owned_place(db, profile_id, place_id))
        db.commit()

    @app.put(prefix + "/tax-places/{place_id}/rules", status_code=204)
    def set_rule(profile_id: str, place_id: str, body: RuleInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        owned_place(db, profile_id, place_id)
        model = RULE_SUBJECTS[body.subject]
        if db.scalar(select(model.id).where(model.profile_id == profile_id, model.id == body.subject_id)) is None:
            raise HTTPException(404, "Choose an account, category, or transaction from this profile.")
        key = (place_id, body.subject, body.subject_id)
        if body.included is None:
            db.execute(delete(TaxRule).where(TaxRule.place_id == place_id, TaxRule.subject == body.subject,
                                             TaxRule.subject_id == body.subject_id))
        elif (rule := db.get(TaxRule, key)) is not None:
            rule.included = body.included
        else:
            db.add(TaxRule(place_id=place_id, subject=body.subject, subject_id=body.subject_id, included=body.included))
        db.commit()

    @app.put(prefix + "/tax-places/{place_id}/estimate", status_code=204)
    def set_estimate_answers(profile_id: str, place_id: str, body: EstimateInput, db: Database, user: WriteUser,
                             year: int = Year):
        require_profile(db, user, profile_id, owner=True, lock=True)
        place = owned_place(db, profile_id, place_id)
        rules = pack_for(place.country, year)
        if rules is None:
            raise HTTPException(404, "Daymark has no tax rates for this country and year.")
        try:
            answers = checked_answers(rules, body.answers)
        except ValueError:
            raise HTTPException(422, "Choose an answer from the list, or an amount of zero or more.") from None
        place.estimate_answers = {**(place.estimate_answers or {}), **answers}
        db.commit()

    @app.put(prefix + "/categories/{category_id}/tax-type", status_code=204)
    def set_income_type(profile_id: str, category_id: str, body: IncomeTypeInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        category = db.get(Category, category_id)
        if not category or category.profile_id != profile_id or category.kind != "income" or category.group:
            raise HTTPException(404, "Choose an income category from this profile.")
        category.tax_type = body.type
        db.commit()

    @app.put(prefix + "/accounts/{account_id}/country")
    def set_account_country(profile_id: str, account_id: str, body: CountryInput, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True, lock=True)
        account = db.scalar(select(Account).where(Account.profile_id == profile_id, Account.id == account_id))
        if account is None:
            raise HTTPException(404, "Account not found")
        account.country = body.country
        item = db.get(BankItem, account.item_id)
        db.commit()
        return account_json(account, item)

    @app.get(prefix + "/taxes")
    def summary(profile_id: str, db: Database, user: ReadUser, year: int = Year):
        require_profile(db, user, profile_id, owner=True)
        places = profile_places(db, profile_id)
        first = min(filter(None, (
            db.scalar(select(func.min(Transaction.date)).where(Transaction.profile_id == profile_id)),
            db.scalar(select(func.min(InvestmentTrade.date)).where(InvestmentTrade.profile_id == profile_id)),
        )), default=None)
        if not places:
            return {"year": year, "firstYear": first_tax_year(places, first), "places": []}
        accounts, rules, by_place = place_entries(db, profile_id, places, year)
        coverage = dict(db.execute(select(InvestmentSnapshot.account_id, InvestmentSnapshot.trades_through).where(
            InvestmentSnapshot.profile_id == profile_id, InvestmentSnapshot.trades_through.is_not(None))).all())
        return {"year": year, "firstYear": first_tax_year(places, first),
                "places": [summarize(place, *by_place[place.id], accounts, rules, coverage) for place in places]}

    @app.get(prefix + "/taxes/{place_id}/items")
    def items(profile_id: str, place_id: str, db: Database, user: ReadUser, year: int = Year,
              section: Literal["income", "gains", "uncategorized"] = "income",
              category: str | None = Query(None, max_length=36), account: str | None = Query(None, max_length=36),
              included: bool | None = None):
        require_profile(db, user, profile_id, owner=True)
        place = owned_place(db, profile_id, place_id)
        _, _, by_place = place_entries(db, profile_id, [place], year)
        rows = [row for row in by_place[place.id][1] if row["section"] == section
                and (category is None or row.get("categoryId") == category)
                and (account is None or row["accountId"] == account)
                and (included is None or row["included"] == included)]
        rows.sort(key=lambda row: (not row["included"], row["date"], row["id"]))
        return {"currency": place.currency, "truncated": len(rows) > MAX_ITEMS, "items": rows[:MAX_ITEMS]}

    @app.get(prefix + "/taxes/{place_id}/export.csv")
    def export(profile_id: str, place_id: str, db: Database, user: ReadUser, year: int = Year):
        require_profile(db, user, profile_id, owner=True)
        place = owned_place(db, profile_id, place_id)
        _, _, by_place = place_entries(db, profile_id, [place], year)
        return Response(export_csv(place, by_place[place.id][1]), media_type="text/csv", headers={
            "Content-Disposition": f'attachment; filename="daymark-taxes-{place.country}-{year}.csv"',
            "X-Content-Type-Options": "nosniff"})
