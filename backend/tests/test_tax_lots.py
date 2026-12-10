"""Purchase dates for sales: the broker's closed lots, first in first out without them, and the long-term rule."""
from datetime import date
from fractions import Fraction
from types import SimpleNamespace
from xml.etree import ElementTree

from daymark.investments import executions, sections
from daymark.tax_lots import fifo_matches, long_term, sale_lots, term_split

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
    assert term_split(YEAR, [(old, 5, None), (date(2025, 5, 31), 5, None)], sold, 900) == ("long", Fraction(1))
    assert term_split(YEAR, [(new, 5, None)], sold, 900) == ("short", Fraction(0))
    assert term_split(YEAR, [], sold, 900) == ("unknown", None)
    # Only the broker's lots carry each lot's result, so only they can split a sale that is part long, part short.
    assert term_split(YEAR, [(old, 5, 1200), (new, 5, -300)], sold, 900) == ("mixed", Fraction(4, 3))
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
