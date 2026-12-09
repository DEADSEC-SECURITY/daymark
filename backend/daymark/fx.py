"""Public ECB reference rates for estimated portfolio valuations."""

import csv
from bisect import bisect_right
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from http.client import HTTPException
from io import BytesIO, StringIO
from threading import Lock
from time import monotonic
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

RATES_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
MAX_RATE_AGE = timedelta(days=7)
REFERENCE_CURRENCIES = (
    "AUD", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "EUR", "GBP", "HKD", "HUF",
    "IDR", "ILS", "INR", "ISK", "JPY", "KRW", "MXN", "MYR", "NOK", "NZD", "PHP",
    "PLN", "RON", "SEK", "SGD", "THB", "TRY", "USD", "ZAR",
)


class ReferenceRates:
    def __init__(self, rates):
        self.rates = rates
        self.dates = sorted(rates)

    def reference(self, day, currencies):
        index = bisect_right(self.dates, day)
        while index:
            published = self.dates[index - 1]
            if day - published > MAX_RATE_AGE:
                break
            rates = self.rates[published]
            if currencies <= rates.keys():
                return published, rates
            index -= 1
        return None


def download_rates(today):
    with urlopen(RATES_URL, timeout=4) as response:
        content = response.read(1_000_001)
    if len(content) > 1_000_000:
        raise ValueError("Unexpected ECB archive size")
    with ZipFile(BytesIO(content)) as archive:
        entry = archive.getinfo("eurofxref-hist.csv")
        if entry.file_size > 4_000_000:
            raise ValueError("Unexpected ECB data size")
        rows = csv.DictReader(StringIO(archive.read(entry).decode("utf-8-sig")))

    result = {}
    for row in rows:
        day = date.fromisoformat(row.pop("Date"))
        if day > today:
            continue
        rates = {"EUR": Decimal(1)}
        for currency, value in row.items():
            if currency and len(currency) == 3 and currency.isupper() and value and value != "N/A":
                rate = Decimal(value)
                if rate.is_finite() and rate > 0:
                    rates[currency] = rate
        if len(rates) > 1:
            result[day] = rates
    if not result:
        raise ValueError("ECB data contains no recent rates")
    return ReferenceRates(result)


_lock = Lock()
_cached = ReferenceRates({})
_retry_at = 0.0


def reference_rates(today):
    global _cached, _retry_at
    with _lock:
        if monotonic() >= _retry_at:
            try:
                _cached = download_rates(today)
            except (OSError, HTTPException, ValueError, KeyError, ArithmeticError, BadZipFile, csv.Error):
                # Keep the last published data during outages. The date lookup still enforces freshness.
                _retry_at = monotonic() + 300
            else:
                _retry_at = monotonic() + 3600
        return _cached


class CurrencyConversion:
    """Read-only conversion using the dated ECB rate and the native amount."""

    def __init__(self, currency, today):
        self.currency = currency
        self.today = today
        self.table = None

    def value(self, amount, source, as_of):
        if source == self.currency:
            return Decimal(amount), None
        if as_of > self.today:
            as_of = self.today
        if self.table is None:
            self.table = reference_rates(self.today)
        reference = self.table.reference(as_of, {source, self.currency})
        if reference is None:
            return None
        rate_date, rates = reference
        return Decimal(amount) * rates[self.currency] / rates[source], rate_date

    def minor(self, amount, source, as_of):
        result = self.value(amount, source, as_of)
        if result is None:
            return None
        value, rate_date = result
        return {"amount": int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
                "currency": self.currency, "rateDate": rate_date}


def primary_conversion(user, today):
    return CurrencyConversion(user.primary_currency, today) if user.show_primary_currency else None


def currency_preferences(user):
    return {"currency": user.primary_currency, "enabled": user.show_primary_currency,
            "supported": REFERENCE_CURRENCIES}
