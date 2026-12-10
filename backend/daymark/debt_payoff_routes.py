from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import Account, BankItem, PersonalDebt, now
from .debt_payoff import HORIZON_MONTHS, PayoffDebt, project_payoff
from .debts import MAX_DEBT_AMOUNT, calculate
from .ledger import is_credit_card
from .security import lock_owned_profile, require_profile

LIABILITY_KINDS = ("credit", "loan")


class Terms(BaseModel):
    apr_bps: int | None = Field(None, strict=True, ge=0, le=100_000)
    minimum: int | None = Field(None, strict=True, ge=0, le=MAX_DEBT_AMOUNT)
    planned: int | None = Field(None, strict=True, ge=0, le=MAX_DEBT_AMOUNT)
    excluded: bool = False


class Scenario(BaseModel):
    currency: str = Field(min_length=1, max_length=12)
    monthly_extra: int = Field(0, strict=True, ge=0, le=MAX_DEBT_AMOUNT)
    one_time: int = Field(0, strict=True, ge=0, le=MAX_DEBT_AMOUNT)


def terms_json(row, apr_bps):
    return {"aprBps": apr_bps, "minimum": row.payoff_minimum, "planned": row.payoff_planned,
            "excluded": row.payoff_excluded}


def collect_debts(db, profile_id):
    rows = []
    for account, item in db.execute(select(Account, BankItem).join(BankItem, Account.item_id == BankItem.id)
                                    .where(Account.profile_id == profile_id, Account.kind.in_(LIABILITY_KINDS))):
        apr = account.payoff_apr_bps if account.payoff_apr_bps is not None else account.provider_apr_bps
        minimum = account.payoff_minimum if account.payoff_minimum is not None else account.provider_minimum
        rows.append({"id": account.id, "key": "account/" + account.id, "source": "account",
                     "name": account.nickname or account.name, "subtitle": item.institution,
                     "kind": "Credit card" if is_credit_card(account) else "Loan / line of credit",
                     "currency": account.currency,
                     "balance": account.balance, "principal": max(0, account.balance or 0), "interestDue": 0,
                     "graceThrough": None, **terms_json(account, apr), "minimum": minimum,
                     "manualAprBps": account.payoff_apr_bps, "manualMinimum": account.payoff_minimum,
                     "providerAprBps": account.provider_apr_bps, "providerMinimum": account.provider_minimum})
    for debt in db.scalars(select(PersonalDebt).where(PersonalDebt.profile_id == profile_id,
                                                       PersonalDebt.direction == "borrowed")):
        totals = calculate(debt)
        rows.append({"id": debt.id, "key": "personal/" + debt.id, "source": "personal",
                     "name": debt.counterparty, "subtitle": "", "kind": "Personal loan",
                     "currency": debt.currency, "balance": totals["outstanding"],
                     "principal": totals["principalOutstanding"], "interestDue": totals["interestOutstanding"],
                     "graceThrough": debt.grace_through, **terms_json(debt, debt.interest_bps)})
    return sorted(rows, key=lambda row: (row["name"].casefold(), row["key"]))


def eligible(row):
    return (not row["excluded"] and (row["balance"] or 0) > 0 and row["aprBps"] is not None
            and (row["minimum"] is not None or row["planned"] is not None))


def mount_debt_payoff(app, Database, ReadUser, WriteUser):
    prefix = "/api/profiles/{profile_id}/debt-payoff"

    @app.get(prefix)
    def payoff_inputs(profile_id: str, db: Database, user: ReadUser):
        require_profile(db, user, profile_id, owner=True)
        return collect_debts(db, profile_id)

    @app.put(prefix + "/{source}/{item_id}", status_code=204)
    def save_terms(profile_id: str, source: Literal["account", "personal"], item_id: UUID, body: Terms,
                   db: Database, user: WriteUser):
        lock_owned_profile(db, user, profile_id)
        if body.planned is not None and body.planned < (body.minimum or 0):
            raise HTTPException(422, "Planned payment must cover the minimum payment.")
        key = str(item_id)
        if source == "account":
            row = db.scalar(select(Account).where(Account.profile_id == profile_id, Account.id == key,
                                                  Account.kind.in_(LIABILITY_KINDS)))
            if row is None:
                raise HTTPException(404, "Liability account not found.")
            if body.minimum is None and body.planned is not None and body.planned < (row.provider_minimum or 0):
                raise HTTPException(422, "Planned payment must cover the minimum reported by the bank.")
            row.payoff_apr_bps = body.apr_bps
        else:
            row = db.get(PersonalDebt, (profile_id, key))
            if not row or row.direction != "borrowed":
                raise HTTPException(404, "Borrowed debt not found.")
        row.payoff_minimum, row.payoff_planned, row.payoff_excluded = body.minimum, body.planned, body.excluded
        db.commit()

    @app.post(prefix + "/simulation")
    def compare(profile_id: str, body: Scenario, db: Database, user: WriteUser):
        require_profile(db, user, profile_id, owner=True)
        rows = [row for row in collect_debts(db, profile_id) if row["currency"] == body.currency]
        debts = [PayoffDebt(row["key"], row["principal"], row["aprBps"],
                            max(row["planned"] or 0, row["minimum"] or 0),
                            row["interestDue"], row["source"] == "personal", row["graceThrough"])
                 for row in rows if eligible(row)]
        if not debts:
            raise HTTPException(422, "Add an interest rate and a monthly payment for a debt with a balance.")
        today = now().date()
        return {"asOf": today, "currency": body.currency, "horizon": HORIZON_MONTHS,
                "startingBalance": sum(debt.principal + debt.interest_due for debt in debts),
                "scheduledMonthly": sum(debt.payment for debt in debts),
                "excluded": [row["key"] for row in rows if (row["balance"] or 0) > 0 and not eligible(row)],
                "scenarios": [
                    project_payoff(debts, today, "scheduled"),
                    project_payoff(debts, today, "avalanche", body.monthly_extra, body.one_time),
                    project_payoff(debts, today, "snowball", body.monthly_extra, body.one_time),
                ]}
