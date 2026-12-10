"""Estimated tax on investment income, worked out from the rule files in `tax_rules/`.

A rule file holds one country's rates for one tax year. Every step in it is the same sum: the tax that some income adds
when it sits on top of other income in a table of rates. A flat rate is a table with one row. `tax_rules/README.md`
describes the format, so a country can be added without changing this module.
"""
import json
from decimal import Decimal, ROUND_HALF_UP
from functools import cache
from itertools import product
from pathlib import Path

KINDS = ("employment", "interest", "dividends", "rental", "other", "gains")
# Where a country taxes long-held sales differently, a step names the two sides of `gains` instead.
TERMS = ("gains_long", "gains_short")
UNKNOWN = ("unknown_gains", "unknown_losses")
MAX_AMOUNT = 10 ** 13
RULES = Path(__file__).parent / "tax_rules"


def pick(pack, group, name, answers):
    """A table or amount. A rule file may give one per answer, such as one per filing status."""
    entry = pack[group][name]
    return entry["values"][answers[entry["by"]]] if isinstance(entry, dict) else entry


def table_tax(table, amount):
    """Tax on `amount`, in minor units, under rows of [upper limit in whole units, rate]. The last row has no limit."""
    tax, floor = Decimal(0), 0
    for limit, rate in table:
        ceiling = amount if limit is None else min(amount, limit * 100)
        if ceiling > floor:
            tax += (ceiling - floor) * Decimal(str(rate))
            floor = ceiling
    return tax


def total(terms, pack, answers, amounts):
    """Add up a step's terms: a kind of income, `input:<id>`, or `amount:<name>`. A leading `-` subtracts."""
    value = 0
    for term in terms:
        source, _, name = term.lstrip("-").rpartition(":")
        if source == "input":
            part = answers[name]
        elif source == "amount":
            part = pick(pack, "amounts", name, answers) * 100
        else:
            # A negative total, such as a net loss on sales, counts as zero.
            part = max(0, amounts[name])
        value += -part if term.startswith("-") else part
    return value


def by_term(scenario, amounts):
    """The long- and short-term results for one scenario.

    Sales Daymark could not date join the side the scenario names, gains and losses apart. Then a net loss on one
    side reduces the gain on the other.
    """
    sides = scenario.get("unknownTerm")
    if sides is None:
        return amounts
    net = {"long": amounts["gains_long"], "short": amounts["gains_short"]}
    net[sides["gains"]] += amounts["unknown_gains"]
    net[sides["losses"]] += amounts["unknown_losses"]
    for loss, gain in (("long", "short"), ("short", "long")):
        if net[loss] < 0 < net[gain]:
            net[gain], net[loss] = net[gain] + net[loss], 0
    return {**amounts, "gains_long": net["long"], "gains_short": net["short"]}


def applicable(pack, answers):
    """The scenarios open to someone who gave these answers."""
    return [scenario for scenario in pack["scenarios"]
            if all(answers[key] == value for key, value in scenario.get("when", {}).items())]


def scenarios(pack, answers, amounts):
    found = []
    undated = any(amounts[name] for name in UNKNOWN)
    for scenario in applicable(pack, answers):
        lines, sums = [], by_term(scenario, amounts)
        for step in scenario["steps"]:
            table = pick(pack, "tables", step["table"], answers)
            under = total(step.get("under", ()), pack, answers, sums)
            on = max(0, total(step["on"], pack, answers, sums))
            tax = table_tax(table, max(0, under + on)) - table_tax(table, max(0, under))
            cents = int(tax.quantize(1, rounding=ROUND_HALF_UP))
            # A step with income shows even at no tax, so the working accounts for all of it. A surcharge does not.
            if on and (cents or not step.get("hideWhenZero")):
                lines.append({"label": step["label"], "base": on, "tax": cents})
        label = scenario.get("labelUnknown", scenario["label"]) if undated else scenario["label"]
        found.append({"id": scenario["id"], "label": label, "total": sum(line["tax"] for line in lines), "lines": lines})
    return found


def field_options(field):
    return [option["value"] for option in field.get("options", ())]


def field_default(field, scope):
    options = field_options(field)
    return field.get("defaultByScope", {}).get(scope, field.get("default", options[0] if options else 0))


def valid_answer(field, value):
    options = field_options(field)
    return value in options if options else type(value) is int and 0 <= value <= MAX_AMOUNT


def covered_kinds(pack):
    """The kinds of income the rule file taxes, in the order Daymark lists them."""
    used = {"gains" if term in TERMS else term for scenario in pack["scenarios"] for step in scenario["steps"]
            for term in step["on"]}
    return [kind for kind in KINDS if kind in used]


def check_pack(pack, path):
    """Fail when a rule file is malformed, so a mistake shows when Daymark starts and not in someone's estimate."""
    assert (pack["country"], f"{pack['year']}.json") == (path.parent.name, path.name), f"{path}: country or year"
    assert pack["compare"] in ("choice", "range") and pack["scenarios"] and pack["sources"], f"{path}: scenarios"
    fields = {field["id"]: field for field in pack["inputs"]}
    for entry in (*pack["tables"].values(), *pack["amounts"].values()):
        assert not isinstance(entry, dict) or set(entry["values"]) == set(field_options(fields[entry["by"]])), \
            f"{path}: a table or amount needs one value for each option"
    for name, entry in pack["tables"].items():
        for table in (entry["values"].values() if isinstance(entry, dict) else [entry]):
            limits = [row[0] for row in table]
            assert limits[-1] is None and limits[:-1] == sorted(set(limits[:-1])), f"{path}: limits in table {name}"
            assert all(0 <= row[1] <= 1 for row in table), f"{path}: rates in table {name}"
    rule = pack.get("longTerm")
    assert rule is None or (type(rule["moreThanYears"]) is int and rule["moreThanYears"] > 0), f"{path}: longTerm"
    for scenario in pack["scenarios"]:
        assert all(set(field_options(fields[key])) >= {value} for key, value in scenario.get("when", {}).items()), \
            f"{path}: scenario {scenario['id']}"
        named = {term.lstrip("-") for step in scenario["steps"] for term in (*step["on"], *step.get("under", ()))}
        sides = scenario.get("unknownTerm")
        # A scenario taxes gains whole or by term. By term, it says where the sales without a date go.
        assert (sides is not None) == bool(named & set(TERMS)), f"{path}: gains by term in scenario {scenario['id']}"
        assert sides is None or (rule and {sides["gains"], sides["losses"]} <= {"long", "short"}), f"{path}: unknownTerm"
    # Every combination of answers must work out, which also proves each term names something that exists.
    choices = [[(key, option) for option in field_options(field)] for key, field in fields.items() if field_options(field)]
    amounts = dict.fromkeys((*KINDS, *TERMS, *UNKNOWN), 100_000)
    for combination in product(*choices):
        answers = {key: 0 for key in fields} | dict(combination)
        assert scenarios(pack, answers, amounts), f"{path}: no scenario applies to {dict(combination)}"
    return pack


@cache
def rule_packs():
    """Every rule file, as {country: {tax year: rules}}."""
    packs = {}
    for path in sorted(RULES.glob("*/*.json")):
        pack = check_pack(json.loads(path.read_text(encoding="utf-8")), path)
        packs.setdefault(pack["country"], {})[pack["year"]] = pack
    return packs


def pack_for(country, year):
    """The rules for a tax year, or the newest earlier ones when that year is not in Daymark yet."""
    years = [known for known in rule_packs().get(country, {}) if known <= year]
    return rule_packs()[country][max(years)] if years else None


def answers_for(pack, place):
    """The owner's answers, with the rule file's starting value wherever one is missing or no longer fits."""
    stored = place.estimate_answers or {}
    return {field["id"]: stored[field["id"]] if valid_answer(field, stored.get(field["id"])) else
            field_default(field, place.scope) for field in pack["inputs"]}


def checked_answers(pack, answers):
    """The answers that may be stored. Raises ValueError for one the rule file does not know or allow."""
    fields = {field["id"]: field for field in pack["inputs"]}
    for key, value in answers.items():
        if key not in fields or not valid_answer(fields[key], value):
            raise ValueError(key)
    return answers


def estimate(place, year, amounts):
    """The estimate for one tax place and year. `amounts` holds each kind's total in the place's minor units."""
    packs = rule_packs().get(place.country)
    if not packs:
        return {"available": False, "reason": "country"}
    pack = pack_for(place.country, year)
    if pack is None:
        return {"available": False, "reason": "year", "firstYear": min(packs)}
    if pack["currency"] != place.currency:
        return {"available": False, "reason": "currency", "currency": pack["currency"]}
    if "gains_long" not in amounts:
        # Without results by term, every sale counts as one Daymark could not date.
        amounts = {**amounts, "gains_long": 0, "gains_short": 0, "unknown_gains": max(0, amounts["gains"]),
                   "unknown_losses": min(0, amounts["gains"])}
    answers = answers_for(pack, place)
    stored = place.estimate_answers or {}
    results = scenarios(pack, answers, amounts)
    kinds = covered_kinds(pack)
    # An amount matters only when a scenario open to this owner stacks income on it.
    asked = {term.lstrip("-") for scenario in applicable(pack, answers) for step in scenario["steps"]
             for term in step.get("under", ())}
    return {
        "available": True, "title": pack["title"], "ratesYear": pack["year"], "compare": pack["compare"],
        "inputs": [{"id": field["id"], "label": field["label"], "help": field.get("help"),
                    "options": field.get("options"), "value": answers[field["id"]],
                    # Without an answer the estimate rests on the rule file's starting value.
                    "answered": valid_answer(field, stored.get(field["id"])),
                    "used": bool(field.get("options")) or "input:" + field["id"] in asked} for field in pack["inputs"]],
        "scenarios": results, "best": min(results, key=lambda item: item["total"])["id"],
        "covered": {"kinds": kinds, "total": sum(max(0, amounts[kind]) for kind in kinds)},
        "notes": pack.get("notes", []), "sources": pack["sources"],
    }
