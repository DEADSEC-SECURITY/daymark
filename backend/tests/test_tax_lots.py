"""Purchase dates for sales: the broker's closed lots, first in first out without them, and the long-term rule."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from xml.etree import ElementTree

from daymark.investments import executions, sections
from daymark.tax_lots import fifo_matches, long_term, sale_lots, term_split
from daymark.taxes import entries

YEAR = {"moreThanYears": 1}


def trade(key, day, side, quantity, result=None, account="a", symbol="SAMPLE", **more):
    return SimpleNamespace(account_id=account, provider_id=key, date=date.fromisoformat(day), details={
        "symbol": symbol, "currency": "USD", "side": side, "quantity": str(quantity), "realizedPnl": result, **more})


def test_sales_close_the_oldest_purchases_first():
    history = [
        trade("b1", "2023-01-10", "BUY", 10, "0"), trade("b2", "2025-03-01", "BUY", 10, "0"),
        trade("other", "2023-01-10", "BUY", 10, "0", symbol="ELSE"), trade("held", "2023-01-10", "BUY", 5, "0", account="b"),
        trade("s1", "2025-06-01", "SELL", "-15", "40"), trade("s2", "2025-07-01", "SELL", 5, "-3"),
        # Nothing is left to sell, so this closed shares bought before Daymark's records. It is left without a date.
        trade("early", "2025-08-01", "SELL", 4, "9"),
        # That sale opened nothing: the next purchase and sale match each other. A same-day purchase is counted first.
        trade("s3", "2025-09-01", "SELL", 2, "1"), trade("b3", "2025-09-01", "BUY", 2),
    ]
    assert fifo_matches(history) == {
        ("a", "s1"): [(date(2023, 1, 10), 10), (date(2025, 3, 1), 5)], ("a", "s2"): [(date(2025, 3, 1), 5)],
        ("a", "s3"): [(date(2025, 9, 1), 2)]}
    # A sale larger than the purchases on record is not matched in part.
    assert fifo_matches([trade("b", "2024-01-02", "BUY", 3, "0"), trade("s", "2025-01-02", "SELL", 5, "8")]) == {}
    # Buying back a short sale is not dated.
    short = [trade("s", "2024-01-02", "SELL", 3, "0"), trade("b", "2025-01-02", "BUY", 3, "8")]
    assert fifo_matches(short) == {} and sale_lots(short[1], {}) == ([], None)


def test_a_sale_is_long_term_after_more_than_a_year():
    assert not long_term(YEAR, date(2025, 1, 5), date(2026, 1, 5)) and long_term(YEAR, date(2025, 1, 5), date(2026, 1, 6))
    assert not long_term(YEAR, date(2024, 2, 29), date(2025, 2, 28)) and long_term(YEAR, date(2024, 2, 29), date(2025, 3, 1))
    sold = date(2026, 6, 1)
    old, new = date(2024, 5, 1), date(2026, 2, 1)
    assert term_split(YEAR, [(old, 5, None), (date(2025, 5, 31), 5, None)], sold, 900) == ("long", 900)
    assert term_split(YEAR, [(new, 5, None)], sold, 900) == ("short", 0)
    assert term_split(YEAR, [], sold, 900) == ("unknown", None)
    # Only the broker's lots carry each lot's result, so only they can split a sale that is part long, part short.
    assert term_split(YEAR, [(old, 5, 1200), (new, 5, -300)], sold, 900) == ("mixed", 1200)
    # The two parts can cancel, which leaves a sale with no result and a gain on one side.
    assert term_split(YEAR, [(old, 5, 1000), (new, 5, -1000)], sold, 0) == ("mixed", 1000)
    assert term_split(YEAR, [(old, 5, None), (new, 5, None)], sold, 900) == ("mixed", None)
    assert term_split(YEAR, [(old, 5, 1200), (new, 5, 300)], sold, 900) == ("mixed", None)


def test_broker_lots_win_over_first_in_first_out():
    sale = trade("s", "2026-06-01", "SELL", 10, "9", lots=[
        {"opened": "2024-05-01", "quantity": "4", "realizedPnl": "12.00"}, {"opened": "2026-02-01", "quantity": "6", "realizedPnl": "-3"}])
    fifo = {("a", "s"): [(date(2025, 1, 1), 10)]}
    assert sale_lots(sale, fifo) == ([(date(2024, 5, 1), 4, 1200), (date(2026, 2, 1), 6, -300)], "broker")
    assert sale_lots(trade("s", "2026-06-01", "SELL", 10, "9"), fifo) == ([(date(2025, 1, 1), 10, None)], "fifo")
    # A lot dated after its sale is not believed, and neither are lots Daymark cannot read.
    assert sale_lots(trade("s", "2026-06-01", "SELL", 10, "9", lots=[{"opened": "2026-07-01", "quantity": "10"}]), {}) == ([], None)
    assert sale_lots(trade("s", "2026-06-01", "SELL", 10, "9", lots=[{"opened": "soon"}]), fifo)[1] == "fifo"


def test_purchases_a_broker_lot_closed_are_not_matched_again():
    bought = [trade("b1", "2023-01-10", "BUY", 10, "0"), trade("b2", "2026-01-05", "BUY", 10, "0")]
    # The broker closed the newer purchase first. The next sale, without lots, closes what is left of the older one.
    named = trade("s1", "2026-02-02", "SELL", 10, "5", lots=[{"opened": "2026-01-05", "quantity": "10", "realizedPnl": "5"}])
    later = [trade("s2", "2026-03-02", "SELL", 6, "7"), trade("s3", "2026-03-03", "SELL", 4, "2")]
    assert fifo_matches([*bought, named, *later]) == {
        ("a", "s2"): [(date(2023, 1, 10), 6)], ("a", "s3"): [(date(2023, 1, 10), 4)]}
    # Lots that name a purchase Daymark has no record of show a gap in the history. Later sales stay undated.
    unknown = trade("s1", "2026-02-02", "SELL", 10, "5", lots=[{"opened": "2020-06-01", "quantity": "10", "realizedPnl": "5"}])
    assert fifo_matches([*bought, unknown, *later]) == {}
    assert fifo_matches([*bought, unknown, *later, trade("s4", "2026-03-04", "SELL", 3, "1", symbol="ELSE"),
                         trade("b3", "2026-03-01", "BUY", 3, "0", symbol="ELSE")]) == {("a", "s4"): [(date(2026, 3, 1), 3)]}


def test_a_sale_with_no_net_result_keeps_its_long_and_short_term_parts():
    place = SimpleNamespace(id="p", country="US", currency="USD", scope="worldwide")
    accounts = {"a": SimpleNamespace(name="Broker", nickname=None, country="US")}
    conversion = SimpleNamespace(value=lambda amount, source, day: (Decimal(amount), None))
    history = [
        trade("open", "2026-02-01", "BUY", 5, "0"),
        trade("even", "2026-06-01", "SELL", 10, "0", lots=[
            {"opened": "2024-05-01", "quantity": "5", "realizedPnl": "1000"},
            {"opened": "2026-02-01", "quantity": "5", "realizedPnl": "-1000"}]),
        # Lots with no result on either side add nothing, so this sale stays out like any trade without a result.
        trade("flat", "2026-06-02", "SELL", 5, "0", lots=[{"opened": "2024-05-01", "quantity": "5", "realizedPnl": "0"}]),
    ]

    def rows(country):
        found = entries(SimpleNamespace(**{**vars(place), "country": country}), (date(2026, 1, 1), date(2026, 12, 31)), [],
                        history, {}, accounts, {}, conversion)
        return [(row["id"], row["amount"], row.get("term"), row.get("longTerm"), row.get("shortTerm")) for row in found]

    assert rows("US") == [("even", 0, "mixed", 100000, -100000)]
    # A country that taxes every gain the same way has nothing to keep.
    assert rows("PT") == []


def report(rows):
    document = ElementTree.fromstring(
        f'<FlexQueryResponse><FlexStatements><FlexStatement accountId="U1"><Trades>{rows}</Trades></FlexStatement>'
        "</FlexStatements></FlexQueryResponse>")
    return executions(sections(document, {"U1"})["U1"]["Trades"], date(2026, 6, 30))


def test_closed_lot_rows_are_read_with_the_sale_they_follow():
    sale = ('<Trade symbol="SAMPLE" currency="USD" tradeID="{}" buySell="SELL" levelOfDetail="EXECUTION" tradeDate="2026-06-01"'
            ' quantity="-10" tradePrice="12" fifoPnlRealized="9"/>')
    lot = '<Lot symbol="SAMPLE" currency="USD" levelOfDetail="CLOSED_LOT" quantity="{}" openDateTime="{}" fifoPnlRealized="{}"/>'
    found = report(lot.format(10, "20240501", 1) + sale.format(1) + lot.format(6, "2026-02-01T09:30:00", -3)
                   + lot.format(-4, "20240501;093000", 12) + '<WashSale symbol="SAMPLE" currency="USD" quantity="1"/>'
                   + sale.format(2) + lot.format(4, "20240501", 12)
                   + sale.format(3) + lot.format(10, "", 9)
                   + sale.format(4) + lot.format(10, "20240501", 9).replace("SAMPLE", "ELSE"))
    # A lot before any sale is ignored. Lots that do not cover the sale, or have no date, are dropped and the trade kept.
    assert [(key, details.get("lots")) for key, (_, details) in found.items()] == [
        ("1", [{"opened": "2024-05-01", "quantity": "4", "realizedPnl": "12"},
               {"opened": "2026-02-01", "quantity": "6", "realizedPnl": "-3"}]), ("2", None), ("3", None), ("4", None)]
