import httpx
from cryptography.fernet import Fernet

from .config import Settings
from .runtime_integrations import PLAID_FIELDS, provider_value, server_value


class PlaidError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Plaid:
    def __init__(self, settings: Settings, *, transport=None, factory=None):
        self.settings = settings
        self.origin = f"https://{settings.plaid_environment}.plaid.com"
        self.transport = transport
        self.factory = factory
        self.cipher = Fernet(settings.encryption_key.get_secret_value())

    def seal(self, value):
        return self.cipher.encrypt(value.encode()).decode()

    def open(self, ciphertext):
        return self.cipher.decrypt(ciphertext.encode()).decode()

    def call(self, path, **data):
        if self.factory is None:
            client_id, secret = (server_value(self.settings, key) for key in PLAID_FIELDS)
        else:
            with self.factory() as db:
                client_id, secret = (provider_value(db, self.settings, key) for key in PLAID_FIELDS)
        if not client_id or not secret:
            raise PlaidError("PLAID_NOT_CONFIGURED")
        try:
            with httpx.Client(base_url=self.origin, timeout=20, transport=self.transport, trust_env=False) as client:
                response = client.post(path, json={
                    **data, "client_id": client_id, "secret": secret,
                })
            body = response.json()
        except (httpx.RequestError, ValueError):
            raise PlaidError("PLAID_UNAVAILABLE") from None
        if not isinstance(body, dict):
            raise PlaidError("PLAID_BAD_RESPONSE")
        if response.is_error:
            code = body.get("error_code")
            raise PlaidError(code if isinstance(code, str) and code.isascii() and code.replace("_", "").isalnum()
                             and len(code) <= 100 else "PLAID_ERROR")
        return body

    def start_link(self, profile_id, completion_url=None, *, access_token=None):
        hosted = {"url_lifetime_seconds": 1800}
        if completion_url:
            hosted["completion_redirect_uri"] = completion_url
        mode = {"access_token": access_token} if access_token else {
            "products": ["transactions"], "transactions": {"days_requested": 730},
        }
        if self.settings.plaid_webhook_url and not access_token:
            mode["webhook"] = self.settings.plaid_webhook_url
        if self.settings.plaid_liabilities and not access_token:
            mode["optional_products"] = ["liabilities"]
        return self.call("/link/token/create", client_name="Daymark", language="en",
                         country_codes=list(self.settings.plaid_country_codes), user={"client_user_id": profile_id},
                         hosted_link=hosted, **mode)

    def restored(self, token, item_id):
        item = self.call("/item/get", access_token=token).get("item")
        if not isinstance(item, dict) or item.get("item_id") != item_id:
            raise PlaidError("PLAID_BAD_RESPONSE")
        return "error" in item and item["error"] is None

    def link_result(self, token):
        result = self.call("/link/token/get", link_token=token)
        finished = False
        for session in reversed(result.get("link_sessions") or []):
            finished = finished or bool(session.get("finished_at"))
            for item in (session.get("results") or {}).get("item_add_results") or []:
                if item.get("public_token"):
                    return item, True
            legacy = session.get("on_success")
            if legacy and legacy.get("public_token"):
                return legacy, True
        return None, finished

    def exchange(self, token):
        return self.call("/item/public_token/exchange", public_token=token)

    def remove(self, token):
        try:
            self.call("/item/remove", access_token=token)
        except PlaidError as error:
            # A retry after a successful remote removal may see an invalidated token.
            if error.code not in {"ITEM_NOT_FOUND", "INVALID_ACCESS_TOKEN"}:
                raise

    def changes(self, token, initial_cursor):
        for attempt in range(3):
            cursor = initial_cursor
            pages = []
            try:
                while True:
                    options = {"cursor": cursor} if cursor is not None else {}
                    page = self.call("/transactions/sync", access_token=token, count=500, **options)
                    pages.append(page)
                    next_cursor = page["next_cursor"]
                    if not page["has_more"]:
                        return pages, next_cursor
                    if next_cursor == cursor:
                        raise PlaidError("PLAID_BAD_CURSOR")
                    cursor = next_cursor
            except PlaidError as error:
                if error.code != "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION" or attempt == 2:
                    raise
        raise AssertionError("Unreachable")

    def transactions_between(self, token, start, end):
        records = []
        while True:
            page = self.call("/transactions/get", access_token=token, start_date=start.isoformat(),
                             end_date=end.isoformat(), options={"count": 500, "offset": len(records)})
            records.extend(page["transactions"])
            if len(records) >= page["total_transactions"]:
                return records
            if not page["transactions"]:
                raise PlaidError("PLAID_BAD_RESPONSE")
