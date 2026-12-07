from calendar import monthrange
from dataclasses import dataclass
from datetime import date


HORIZON_MONTHS = 600


@dataclass(frozen=True)
class PayoffDebt:
    key: str
    principal: int
    apr_bps: int
    payment: int
    interest_due: int = 0
    personal: bool = False
    grace_through: date | None = None


@dataclass
class Position:
    debt: PayoffDebt
    principal: int
    interest_due: int
    interest: int = 0
    paid: int = 0
    payoff_on: date | None = None

    @property
    def balance(self):
        return self.principal + self.interest_due

    def accrue(self, start, end):
        numerator = self.principal * self.debt.apr_bps
        denominator = 120_000
        if self.debt.personal:
            numerator *= max(0, (end - max(start, self.debt.grace_through or start)).days)
            denominator = 3_650_000
        charge = (numerator + denominator // 2) // denominator
        self.interest_due += charge
        self.interest += charge

    def pay(self, amount, day):
        payment = min(amount, self.balance)
        applied_to_interest = min(payment, self.interest_due)
        self.interest_due -= applied_to_interest
        self.principal -= payment - applied_to_interest
        self.paid += payment
        if self.balance == 0:
            self.payoff_on = day
        return payment


def payment_date(start, offset):
    year, month = divmod(start.year * 12 + start.month - 1 + offset, 12)
    month += 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def project_payoff(debts, start, strategy, monthly_extra=0, one_time=0):
    positions = [Position(debt, debt.principal, debt.interest_due) for debt in debts]
    recurring = sum(row.debt.payment for row in positions) + monthly_extra
    curve = [sum(row.balance for row in positions)]
    previous = start
    for month in range(1, HORIZON_MONTHS + 1):
        day = payment_date(start, month)
        active = [row for row in positions if row.balance]
        if strategy == "snowball":
            active.sort(key=lambda row: (row.balance, -row.debt.apr_bps, row.debt.key))
        elif strategy == "avalanche":
            active.sort(key=lambda row: (-row.debt.apr_bps, row.balance, row.debt.key))
        available = recurring + (one_time if month == 1 else 0)
        for row in active:
            row.accrue(previous, day)
            available -= row.pay(row.debt.payment, day)
        if strategy != "scheduled":
            for row in active:
                if row.balance and available:
                    available -= row.pay(available, day)
        curve.append(sum(row.balance for row in positions))
        if not curve[-1]:
            break
        previous = day
    return {"strategy": strategy, "months": month if not curve[-1] else None,
            "payoffOn": day if not curve[-1] else None, "interest": sum(row.interest for row in positions),
            "paid": sum(row.paid for row in positions), "remaining": curve[-1], "balances": curve,
            "debts": [{"key": row.debt.key, "payoffOn": row.payoff_on, "interest": row.interest,
                       "paid": row.paid, "remaining": row.balance} for row in positions]}
