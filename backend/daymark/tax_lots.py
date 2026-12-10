"""When what was sold was bought, so a tax place can tell a long-held sale from a short-held one.

A broker's closed lots are used where its report has them. Otherwise each sale is matched to the oldest purchases
Daymark has on record: first in, first out. A sale that cannot be matched in full stays undated and is never guessed.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def result_cents(details):
    """A trade's or a lot's realized result in minor units, or None when the broker did not report one."""
    try:
        return int((Decimal(details["realizedPnl"]) * 100).quantize(1, rounding=ROUND_HALF_UP))
    except (KeyError, TypeError, InvalidOperation):
        return None


def broker_lots(trade):
    """A sale's closed lots as the broker reported them: [(bought on, quantity, result in minor units or None)].

    Empty for a purchase, and for lots Daymark cannot read or that are dated after the sale.
    """
    if trade.details.get("side") != "SELL":
        return []
    try:
        lots = [(date.fromisoformat(lot["opened"]), Decimal(lot["quantity"]), result_cents(lot))
                for lot in trade.details.get("lots") or ()]
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return []
    return [] if any(opened > trade.date for opened, _, _ in lots) else lots


def take(held, opened, quantity):
    """Remove one purchase day's shares from what is held. False when fewer are held than the broker closed."""
    for index, (day, available, sign) in enumerate(held):
        if quantity and day == opened and sign == 1:
            used = min(quantity, available)
            held[index] = (day, available - used, sign)
            quantity -= used
    held[:] = [lot for lot in held if lot[1]]
    return not quantity


def fifo_matches(trades):
    """Match sales to the oldest purchases still held, per account and instrument.

    Returns {(account id, trade id): [(bought on, quantity)]} for each sale matched in full. `trades` must hold the
    whole history, not one tax year. Splits, transfers in and symbol changes are not known, so they leave a sale
    unmatched.
    """
    matched, held, unsure = {}, defaultdict(list), set()
    # The time of day is not stored. Purchases go first within a day, so a same-day sale can close them.
    for trade in sorted(trades, key=lambda row: (row.date, row.details.get("side") != "BUY", row.provider_id)):
        details = trade.details
        key = trade.account_id, details.get("symbol"), details.get("currency")
        if key in unsure:
            continue
        lots = held[key]
        closed = broker_lots(trade)
        if closed:
            # The broker says which purchases this sale closed. They leave what is held, so a later sale cannot
            # close them again. When they are not all on record, the history has a gap and nothing more is matched.
            if not all([take(lots, opened, quantity) for opened, quantity, _ in closed]):
                unsure.add(key)
            continue
        try:
            quantity = abs(Decimal(details["quantity"]))
        except (KeyError, TypeError, InvalidOperation):
            continue
        sign = 1 if details.get("side") == "BUY" else -1
        found = []
        while quantity and lots and lots[0][2] != sign:
            opened, available, _ = lots[0]
            used = min(quantity, available)
            found.append((opened, used))
            quantity -= used
            if used == available:
                del lots[0]
            else:
                lots[0] = (opened, available - used, -sign)
        if quantity:
            # A sale with a result, or with none reported, closed a position from before Daymark's records.
            # It opens nothing.
            result = result_cents(details)
            if result == 0 or (result is None and sign == 1):
                lots.append((trade.date, quantity, sign))
        elif found and sign == -1:
            matched[trade.account_id, trade.provider_id] = found
    return matched


def sale_lots(trade, fifo):
    """([(bought on, quantity, result in minor units or None)], "broker" or "fifo") for a sale, or ([], None).

    Buying back a short sale is left undated: its term does not follow from the dates alone.
    """
    if trade.details.get("side") != "SELL":
        return [], None
    lots, source = broker_lots(trade), "broker"
    if not lots:
        lots, source = [(opened, quantity, None) for opened, quantity in fifo.get((trade.account_id, trade.provider_id), ())], "fifo"
    return (lots, source) if lots else ([], None)


def long_term(rule, opened, sold):
    """Whether a sale is long-term under a rule file's `longTerm`, such as held for more than one year."""
    year = opened.year + rule["moreThanYears"]
    try:
        anniversary = opened.replace(year=year)
    except ValueError:
        # A purchase on 29 February has its anniversary on 28 February.
        anniversary = opened.replace(year=year, day=28)
    return sold > anniversary


def term_split(rule, lots, sold, result):
    """("long" | "short" | "mixed" | "unknown", the long-term part of the result, or None when it is not known)."""
    if not lots:
        return "unknown", None
    held_long = [long_term(rule, opened, sold) for opened, _, _ in lots]
    if all(held_long):
        return "long", result
    if not any(held_long):
        return "short", 0
    results = [part for _, _, part in lots]
    # Only the broker knows each lot's result. Lots that do not add up to the sale's result are not trusted.
    if None in results or abs(sum(results) - result) > len(results):
        return "mixed", None
    return "mixed", sum(part for part, is_long in zip(results, held_long) if is_long)
