# One basis point is 1/10,000 of principal. Use an Actual/365 day count.
DENOMINATOR = 3_650_000


def debt_totals(debt, as_of, repayments=None):
    principal = debt.principal
    interest = interest_paid = 0
    cursor = max(debt.opened_on, debt.grace_through or debt.opened_on)
    history = []

    def advance(day):
        nonlocal interest, cursor
        if day > cursor:
            interest += principal * debt.interest_bps * (day - cursor).days
            cursor = day

    def interest_cents():
        return max(0, (interest + DENOMINATOR // 2) // DENOMINATOR)

    rows = debt.repayments if repayments is None else repayments
    for row in sorted(rows, key=lambda entry: (entry.paid_on, entry.id)):
        advance(row.paid_on)
        paid_interest = min(row.amount, interest_cents())
        interest -= paid_interest * DENOMINATOR
        interest_paid += paid_interest
        principal -= row.amount - paid_interest
        if principal < 0:
            raise ValueError("A repayment exceeds the balance on its recorded date.")
        if not principal and not interest_cents():
            interest = 0
        history.append({"id": row.id, "paidOn": row.paid_on, "amount": row.amount, "note": row.note,
                        "interestPaid": paid_interest, "principalPaid": row.amount - paid_interest,
                        "balanceAfter": principal + interest_cents()})

    advance(as_of)
    interest_due = interest_cents()
    return {"outstanding": principal + interest_due, "principalOutstanding": principal,
            "interestOutstanding": interest_due, "interestPaid": interest_paid,
            "interestAccrued": interest_paid + interest_due, "asOf": as_of,
            "amountRepaid": debt.principal - principal + interest_paid,
            "repayments": list(reversed(history))}
