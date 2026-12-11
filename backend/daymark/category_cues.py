"""Conservative fallback categories for ledger entries without a provider match."""

import re
import unicodedata


# ISO 18245 merchant categories. Use narrowly identifiable merchant types.
MERCHANT_CATEGORIES = {
    "4111": "Public Transit", "4112": "Public Transit", "4511": "Flights",
    "5411": "Groceries", "5541": "Gas", "5542": "Gas", "5651": "Clothing",
    "5732": "Electronics", "5812": "Restaurants & Bars", "5813": "Restaurants & Bars",
    "5814": "Restaurants & Bars", "5912": "Pharmacy", "7011": "Hotels", "8021": "Medical Visits",
}

# ISO 20022 family and sub-family pairs with a specific meaning even when the
# feed omits the domain. The sign is the direction in Daymark's ledger.
BANK_TRANSACTION_CATEGORIES = {
    "RCDT:SALA": (1, "Paychecks"),
    "MCOP:INTR": (1, "Interest"),
    "CORP:DVCA": (1, "Dividends & Capital Gains"),
    "CUST:DVCA": (1, "Dividends & Capital Gains"),
    "MDOP:INTR": (-1, "Bank Fees"),
    "MDOP:CHRG": (-1, "Bank Fees"),
    "MDOP:FEES": (-1, "Bank Fees"),
}


def normalize(value):
    chars = unicodedata.normalize("NFKD", value).lower()
    text = "".join(char for char in chars if not unicodedata.category(char).startswith("M"))
    return " ".join(re.findall(r"[^\W_]+", text, re.UNICODE))


def bank_code_category(code, amount, choices):
    operation = BANK_TRANSACTION_CATEGORIES.get(code)
    if not operation:
        return None
    direction, category = operation
    if amount * direction <= 0:
        return None
    return choices.get(category) or (choices.get("Miscellaneous") if category == "Bank Fees" else None)


_CARD_PAYMENT = re.compile(r"\b(?:credit card (?:payment|repayment)|(?:pagamento|pagto|pag) (?:do |de )?cartao (?:de )?credito)\b")
_INTERNAL_TRANSFER = re.compile(r"\b(?:internal transfer|(?:transfer(?:encia)?|transf|trf) entre (?:as )?(?:minhas |proprias )?contas|transferencia interna)\b")
_PAYROLL = re.compile(r"\b(?:payroll|salary payment|ordenado|salario|pagamento de vencimento)\b")
_INTEREST_CREDIT = re.compile(r"\b(?:interest (?:paid|earned)|juros (?:credores|creditados|de deposito))\b")
_TAX = re.compile(r"\b(?:imposto (?:do |de )?selo|stamp duty)\b")
_BANK_FEE = re.compile(r"\b(?:bank (?:charge|fee)|monthly account fee|(?:comissao|comissoes) (?:de )?(?:transferencia|manutencao|processamento|cartao)|juros devedores)\b")

# Named merchants and specific merchant-type terms form a separate cue from bank
# operation labels. A generic payment rail such as SEPA, MB WAY, or TRF is ambiguous.
_EXPENSE_CUES = (
    ("Groceries", re.compile(r"\b(?:pingo doce|continente|mercadona|lidl|aldi|auchan|intermarche|costco|whole foods|trader joe s|supermercado)\b")),
    ("Pharmacy", re.compile(r"\b(?:farmacia|pharmacy|walgreens)\b")),
    ("Restaurants & Bars", re.compile(r"\b(?:uber eats|bolt food|mcdonald s|burger king|restaurante|restaurant)\b")),
    ("Public Transit", re.compile(r"\b(?:comboios de portugal|metro de lisboa|metropolitano de lisboa|metro do porto|carris metropolitana)\b")),
    ("Gas & Electric", re.compile(r"\b(?:edp comercial|goldenergy|endesa energia)\b")),
    ("Internet & Cable", re.compile(r"\b(?:meo servicos de comunicacoes|nos comunicacoes)\b")),
    ("Flights", re.compile(r"\b(?:tap air portugal|ryanair|easyjet)\b")),
)


def cue_category(merchant, description, amount, choices, *, known_transfer=False):
    """Return a category ID only when one specific cue has a usable category."""
    fields = (normalize(merchant), normalize(description))

    def has(pattern):
        return any(pattern.search(field) for field in fields)

    if amount < 0 and has(_TAX):
        return choices.get("Taxes") or choices.get("Miscellaneous")
    if amount < 0 and has(_BANK_FEE):
        return choices.get("Bank Fees") or choices.get("Miscellaneous")
    if has(_CARD_PAYMENT):
        return choices.get("Credit Card Payment")
    if has(_INTERNAL_TRANSFER):
        return choices.get("Transfer")
    if known_transfer:
        return None
    if amount > 0:
        if has(_PAYROLL):
            return choices.get("Paychecks")
        return choices.get("Interest") if has(_INTEREST_CREDIT) else None
    if amount >= 0:
        return None
    matches = [name for name, pattern in _EXPENSE_CUES if has(pattern)]
    return choices.get(matches[0]) if len(matches) == 1 else None
