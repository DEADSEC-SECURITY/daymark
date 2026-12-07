from datetime import date

from daymark.debt_payoff import HORIZON_MONTHS, PayoffDebt, project_payoff


def test_strategies_compare_priority_and_roll_over_freed_payments():
    debts = [
        PayoffDebt("card", 100_000, 2400, 10_000),
        PayoffDebt("loan", 20_000, 0, 10_000),
    ]
    start = date(2027, 1, 31)
    scheduled = project_payoff(debts, start, "scheduled")
    avalanche = project_payoff(debts, start, "avalanche", 5_000, 5_000)
    snowball = project_payoff(debts, start, "snowball", 5_000, 5_000)
    assert scheduled["balances"][:3] == [120_000, 102_000, 83_840]
    assert avalanche["balances"][:3] == [120_000, 92_000, 68_640]
    assert snowball["balances"][:3] == [120_000, 92_000, 68_840]
    assert snowball["debts"][1]["payoffOn"] == date(2027, 2, 28)
    assert avalanche["debts"][1]["payoffOn"] == date(2027, 3, 31)
    assert avalanche["months"] < scheduled["months"]
    assert avalanche["interest"] < snowball["interest"] < scheduled["interest"]
    for result in (scheduled, avalanche, snowball):
        assert result["paid"] == 120_000 + result["interest"]
        assert result["remaining"] == 0


def test_personal_grace_and_no_false_payoff_date():
    personal = PayoffDebt("personal", 10_000, 3650, 1020, personal=True, grace_through=date(2027, 2, 1))
    result = project_payoff([personal], date(2027, 1, 3), "scheduled")
    assert result["balances"][:2] == [10_000, 9_000]
    card = PayoffDebt("card", 100_000, 2400, 1_000)
    result = project_payoff([card], date(2027, 1, 3), "scheduled")
    assert result["remaining"] == 100_000 + 1_000 * HORIZON_MONTHS
    assert result["payoffOn"] is None and result["months"] is None
