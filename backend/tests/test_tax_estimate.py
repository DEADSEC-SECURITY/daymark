"""The tax estimate, checked against sums worked by hand from each country's published rates."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from daymark.tax_estimate import KINDS, TERMS, UNKNOWN, check_pack, checked_answers, estimate, rule_packs


def run(country, year, answers=None, scope="worldwide", currency=None, **amounts):
    """Estimate for a stand-in tax place. Amounts are whole currency units."""
    place = SimpleNamespace(country=country, currency=currency or {"PT": "EUR", "US": "USD"}[country], scope=scope,
                            estimate_answers=answers)
    sides = (*TERMS, *UNKNOWN)
    # Sales given by term add up to the net gain. Given as `gains` alone, they are sales without a purchase date.
    names = (*KINDS, *sides) if any(side in amounts for side in sides) else KINDS
    cents = {name: round(amounts.get(name, 0) * 100) for name in names}
    return estimate(place, year, {**cents, "gains": cents["gains"] + sum(cents.get(side, 0) for side in sides)})


def totals(result):
    return {scenario["id"]: scenario["total"] for scenario in result["scenarios"]}


def test_portugal_compares_flat_rates_with_englobamento():
    # 2026 general rates: 23.6% to 23,089, 30.6% to 29,397, 34.6% to 43,090.
    result = run("PT", 2026, {"other_income": 2_000_000}, interest=119, dividends=1000, gains=3000, rental=5600)
    # Flat: 4,119 x 28% = 1,153.32, and 5,600 x 25% = 1,400.
    # Englobamento on 9,719 above 20,000: 3,089 x 23.6% + 6,308 x 30.6% + 322 x 34.6% = 729.00 + 1,930.25 + 111.41.
    assert totals(result) == {"flat": 255332, "aggregate": 277066} and result["best"] == "flat"
    assert result["scenarios"][0]["lines"] == [
        {"label": "Interest, dividends and gains at 28%", "base": 411900, "tax": 115332},
        {"label": "Rental income at 25%", "base": 560000, "tax": 140000}]
    assert result["covered"] == {"kinds": ["interest", "dividends", "rental", "gains"], "total": 971900}
    assert (result["compare"], result["ratesYear"], result["title"]) == ("choice", 2026, "IRS")
    # With little other income the general rates start at 12.2%, so englobamento wins: 5,000 x 12.2% = 610.
    low = run("PT", 2026, dividends=5000)
    assert totals(low) == {"flat": 140000, "aggregate": 61000} and low["best"] == "aggregate"
    # The 2025 table starts at 12.5%.
    assert totals(run("PT", 2025, dividends=5000)) == {"flat": 140000, "aggregate": 62500}


def test_portugal_surcharge_losses_and_non_residents():
    # Above 86,634 the rate is 48%. The surcharge adds 2.5% from 80,000 and 5% from 250,000:
    # 20,000 x 48% = 9,600, plus 10,000 x 2.5% + 10,000 x 5% = 750.
    high = run("PT", 2026, {"other_income": 24_000_000}, gains=20000)
    assert totals(high) == {"flat": 560000, "aggregate": 1_035_000}
    assert [line["tax"] for line in high["scenarios"][1]["lines"]] == [960000, 75000]
    # A net loss counts as zero and does not reduce other income.
    assert totals(run("PT", 2026, {"residence": "nonresident"}, interest=100, gains=-5000)) == {"flat": 2800}
    # A place that counts only local accounts starts as a non-resident, who has the flat rates only.
    local = run("PT", 2026, scope="source", rental=5600)
    assert totals(local) == {"flat": 140000}
    # Other income changes nothing at flat rates, so the screen does not ask a non-resident for it.
    assert [(field["id"], field["value"], field["answered"], field["used"]) for field in local["inputs"]] == [
        ("residence", "nonresident", False, True), ("other_income", 0, False, False)]
    assert [field["used"] for field in run("PT", 2026, rental=5600)["inputs"]] == [True, True]


def test_united_states_shows_both_ends_of_the_range():
    # The 2026 standard deduction for a single filer is 16,100, which covers all of this income.
    sheltered = run("US", 2026, interest=10000, gains=5000)
    assert totals(sheltered) == {"low": 0, "high": 0}
    # Income taxed at nothing still shows in the working. A surcharge that does not apply is left out.
    assert sheltered["scenarios"][0]["lines"] == [
        {"label": "Interest, rental income and short-term gains at ordinary rates", "base": 1_000_000, "tax": 0},
        {"label": "Dividends and long-term gains at long-term rates", "base": 500_000, "tax": 0}]
    # Wages of 79,200 leave 63,100 taxable, in the 22% bracket (50,400 to 105,700), and above the 0% gains limit of 49,450.
    # Long: 6,610 x 22% = 1,454.20, and 3,355 x 15% = 503.25. Short: 9,965 x 22% = 2,192.30.
    wages = run("US", 2026, {"other_income": 7_920_000}, interest=482, dividends=613, rental=6128, gains=2742)
    assert totals(wages) == {"low": 195745, "high": 219230} and wages["best"] == "low"
    assert (wages["compare"], wages["inputs"][1]["answered"], wages["inputs"][0]["answered"]) == ("range", True, False)
    # Gains that straddle the 0% limit: taxable 43,900, so 5,550 at 0% and 4,450 at 15% = 667.50.
    assert totals(run("US", 2026, {"other_income": 6_000_000}, gains=10000))["low"] == 66750
    # Joint filers: deduction 32,200, 15% gains rate, and 3.8% on investment income above 250,000 of income.
    # Long: 30,000 x 15% = 4,500, plus 20,000 x 3.8% = 760. Short: 3,600 x 22% + 26,400 x 24% = 7,128, plus 760.
    joint = run("US", 2026, {"status": "joint", "other_income": 24_000_000}, gains=30000)
    assert totals(joint) == {"low": 526000, "high": 788800}
    assert joint["scenarios"][0]["lines"][-1] == {"label": "Net investment income tax at 3.8%", "base": 3_000_000, "tax": 76000}
    # 2025 for joint filers: deduction 31,500 and a 12% bracket to 96,950. 1,072.50 x 12% = 128.70.
    assert totals(run("US", 2025, {"status": "joint", "other_income": 9_000_000}, interest=12.5, rental=1000, gains=60)) == {
        "low": 12150, "high": 12870}


def test_united_states_taxes_long_and_short_term_gains_apart():
    # As above: wages of 79,200 put ordinary income in the 22% bracket and long-term gains at 15%.
    wages = {"other_income": 7_920_000}
    dated = run("US", 2026, wages, interest=482, dividends=613, rental=6128, gains_long=2000, gains_short=742)
    # Low: 7,352 x 22% = 1,617.44, and 2,613 x 15% = 391.95. High: 7,965 x 22% = 1,752.30, and 2,000 x 15% = 300.
    assert totals(dated) == {"low": 200939, "high": 205230}
    # With every sale dated, only the dividends differ between the two ends.
    assert [way["label"] for way in dated["scenarios"]] == ["If dividends are qualified", "If dividends are ordinary"]
    assert dated["covered"] == {"kinds": ["interest", "dividends", "rental", "gains"], "total": 996500}
    # A net loss on one side reduces the gain on the other: 3,000 x 15% = 450, or 3,000 x 22% = 660.
    assert totals(run("US", 2026, wages, gains_long=5000, gains_short=-2000)) == {"low": 45000, "high": 45000}
    assert totals(run("US", 2026, wages, gains_long=-2000, gains_short=5000)) == {"low": 66000, "high": 66000}
    assert totals(run("US", 2026, wages, gains_long=1000, gains_short=-2000)) == {"low": 0, "high": 0}
    # A sale without a purchase date goes where it costs least, then where it costs most.
    # Low: gain long, loss short: 4,000 x 22% + 7,000 x 15% = 1,930. High: 7,000 x 22% + 4,000 x 15% = 2,140.
    undated = run("US", 2026, wages, gains_long=5000, gains_short=5000, unknown_gains=2000, unknown_losses=-1000)
    assert totals(undated) == {"low": 193000, "high": 214000}
    assert undated["scenarios"][0]["label"] == "If dividends are qualified and gains without a purchase date are long-term"


def test_estimate_says_why_it_is_missing_and_which_rates_it_used():
    assert run("PT", 2027, dividends=5000)["ratesYear"] == 2026
    assert run("PT", 2024, dividends=5000) == {"available": False, "reason": "year", "firstYear": 2025}
    assert run("PT", 2026, currency="USD") == {"available": False, "reason": "currency", "currency": "EUR"}
    place = SimpleNamespace(country="DK", currency="DKK", scope="worldwide", estimate_answers=None)
    assert estimate(place, 2026, dict.fromkeys(KINDS, 0)) == {"available": False, "reason": "country"}


def test_answers_are_checked_and_stale_ones_fall_back():
    rules = rule_packs()["US"][2026]
    assert checked_answers(rules, {"status": "head", "other_income": 0}) == {"status": "head", "other_income": 0}
    for wrong in ({"status": "widowed"}, {"other_income": -1}, {"other_income": True}, {"other_income": 1.5},
                  {"other_income": "100"}, {"residence": "resident"}, {"other_income": 10 ** 14}):
        with pytest.raises(ValueError):
            checked_answers(rules, wrong)
    # An answer kept from another country's questions is ignored.
    stale = run("US", 2026, {"status": "resident", "other_income": "many"}, gains=1000)
    assert [(field["value"], field["answered"]) for field in stale["inputs"]] == [("single", False), (0, False)]


def test_rule_files_are_checked_when_loaded():
    packs = rule_packs()
    assert {country: sorted(years) for country, years in packs.items()} == {"PT": [2025, 2026], "US": [2025, 2026]}
    path = Path("tax_rules/US/2026.json")
    broken = deepcopy(packs["US"][2026])
    broken["tables"]["preferential"]["values"]["single"][0][0] = 999_999
    with pytest.raises(AssertionError, match="limits in table preferential"):
        check_pack(broken, path)
    broken = deepcopy(packs["US"][2026])
    del broken["amounts"]["deduction"]["values"]["head"]
    with pytest.raises(AssertionError, match="one value for each option"):
        check_pack(broken, path)
    broken = deepcopy(packs["US"][2026])
    broken["scenarios"][0]["steps"][0]["on"] = ["royalties"]
    with pytest.raises(KeyError):
        check_pack(broken, path)
    broken = deepcopy(packs["US"][2026])
    del broken["scenarios"][1]["unknownTerm"]
    with pytest.raises(AssertionError, match="gains by term in scenario high"):
        check_pack(broken, path)
    broken = deepcopy(packs["US"][2026])
    broken["longTerm"] = {"moreThanYears": 0}
    with pytest.raises(AssertionError, match="longTerm"):
        check_pack(broken, path)
    with pytest.raises(AssertionError, match="country or year"):
        check_pack(deepcopy(packs["US"][2026]), Path("tax_rules/PT/2026.json"))
