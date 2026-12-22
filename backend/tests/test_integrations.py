import asyncio
import base64
import csv
import json
from contextlib import asynccontextmanager
import os
from datetime import date, datetime, time, timedelta, timezone
from importlib import import_module
from io import BytesIO, StringIO
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from joserfc import jwk, jwt
from PIL import Image
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from daymark.app import create_app
from daymark.config import Settings
from daymark.db import Account, ApiCredential, BalanceSnapshot, Base, BankItem, Category, Profile, ReceiptObject, Transaction, TransactionPhoto, User, WarrantyFile, now, session_factory
from daymark.ledger import STARTER_GROUPS, classify, provider_categories, save_accounts, sync_item
from daymark.plaid import Plaid
from daymark.receipt_storage import ReceiptStorage, ReceiptStorageError, clean_receipt_objects
from daymark.receipts import backfill
from daymark.security import COOKIE_NAME, create_oauth, create_session, csrf_token, digest
from daymark.transaction_details import receipt_image
from daymark.warranties import warranty_end


@pytest.fixture
def runtime(tmp_path):
    postgres = os.getenv("DAYMARK_TEST_DATABASE_URL")
    settings = Settings(
        _env_file=None, database_url=postgres or f"sqlite:///{tmp_path / 'test.db'}",
        origin="http://127.0.0.1:4200", session_secret="test-fixture-credentials-are-not-secrets",
        encryption_key=Fernet.generate_key().decode(), oidc_issuer="https://auth.example.test/application/o/daymark/",
        oidc_client_id="example-client", oidc_client_secret="example-client-secret",
        plaid_client_id="example-plaid-client", plaid_secret="example-plaid-secret",
    )
    if postgres:
        engine = create_engine(postgres)
        schema = "test_" + uuid4().hex
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        bound = engine.execution_options(schema_translate_map={None: schema})
        factory = sessionmaker(bound, expire_on_commit=False)
    else:
        factory = session_factory(settings.database_url)
        bound = factory.kw["bind"]
    Base.metadata.create_all(bound)
    yield settings, factory
    if postgres:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()
    else:
        bound.dispose()


def login(runtime, subject, **claims):
    settings, factory = runtime
    with factory.begin() as db:
        cookie = create_session(db, settings, {"iss": settings.oidc_issuer, "sub": subject,
                                "email": subject + "@example.test", "email_verified": True, "name": subject.title(), **claims})
        user = db.scalar(select(User).where(User.subject == subject))
        profile = db.scalar(select(Profile).where(Profile.owner_id == user.id))
        return cookie, {"X-Daymark-CSRF": csrf_token(settings, cookie)}, profile.id, user.id


@asynccontextmanager
async def api_client(app, origin):
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(base_url=origin, transport=httpx.ASGITransport(app=app)) as client:
            yield client


@pytest.mark.asyncio
async def test_browser_push_subscription_encrypts_and_delivers_only_once(runtime, monkeypatch):
    from requests import Response, Session
    from daymark.push import deliver_push

    def encode(data):
        return base64.urlsafe_b64encode(data).decode().rstrip("=")

    settings, factory = runtime
    key = ec.generate_private_key(ec.SECP256R1())
    browser_key = ec.generate_private_key(ec.SECP256R1())
    settings = settings.model_copy(update={
        "broker_url": SecretStr("redis://127.0.0.1:6379/0"),
        "push_private_key": SecretStr(encode(key.private_numbers().private_value.to_bytes(32))),
        "push_contact_email": "ops@example.test",
    })
    owner, other = [login((settings, factory), name) for name in ("push-owner", "push-other")]
    with factory.begin() as db:
        db.add(BankItem(profile_id=owner[2], environment="sandbox", provider_id="push-fixture",
                        token_ciphertext="fixture", institution="Synthetic Bank", status="reconnect"))
    endpoint = "https://fcm.googleapis.com/fcm/send/example-device"
    data = {"endpoint": endpoint, "keys": {
        "p256dh": encode(browser_key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)),
        "auth": encode(os.urandom(16)),
    }}
    sends = []

    def send(_session, url, **kwargs):
        assert url == endpoint and kwargs["allow_redirects"] is False
        assert kwargs["headers"]["content-encoding"] == "aes128gcm"
        assert b"Synthetic Bank" not in kwargs["data"]
        sends.append(url)
        response = Response()
        response.status_code = 201
        return response

    monkeypatch.setattr(Session, "post", send)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        path = f"/api/profiles/{owner[2]}/push"
        use_identity(client, owner)
        assert (await client.get(path)).json()["publicKey"]
        assert (await client.put(path, headers=owner[1], json={
            **data, "endpoint": "https://fcm.googleapis.com@127.0.0.1/unsafe",
        })).status_code == 422
        assert (await client.put(path, headers=owner[1], json=data)).status_code == 204
        digest_id = sha256(endpoint.encode()).hexdigest()
        assert (await client.get(path, params={"device": digest_id})).json()["active"]
        use_identity(client, other)
        assert (await client.get(path, params={"device": digest_id})).status_code == 404
        assert (await client.put(f"/api/profiles/{other[2]}/push", headers=other[1], json=data)).status_code == 409
        deliver_push(factory, settings)
        deliver_push(factory, settings)
        assert sends == [endpoint]
        use_identity(client, owner)
        assert (await client.request("DELETE", path, headers=owner[1], json={"endpoint": endpoint})).status_code == 204
        assert not (await client.get(path, params={"device": digest_id})).json()["active"]


@pytest.mark.asyncio
async def test_plaid_signed_webhook_dispatches_once_and_validates_body(runtime, monkeypatch):
    settings, factory = runtime
    settings = settings.model_copy(update={"origin": "https://daymark.example.test", "plaid_webhooks": True,
                                           "plaid_country_codes": ("US", "PT")})
    owner = login((settings, factory), "webhook-owner")
    key = jwk.generate_key("EC", "P-256", parameters={"kid": "example-key"})
    signature_header = {"alg": "ES256", "kid": "example-key"}
    public_key = {**key.as_dict(), **signature_header, "expired_at": None}
    dispatches = []

    def provider(request):
        body = json.loads(request.content)
        if request.url.path == "/link/token/create":
            assert body["country_codes"] == ["US", "PT"]
            assert body["webhook"] == settings.origin + "/api/webhooks/plaid"
            return httpx.Response(200, json={"link_token": "fixture"})
        assert request.url.path == "/webhook_verification_key/get" and body["key_id"] == "example-key"
        return httpx.Response(200, json={"key": public_key})

    plaid = Plaid(settings, transport=httpx.MockTransport(provider))
    assert plaid.start_link(owner[2])["link_token"] == "fixture"
    with factory.begin() as db:
        row = BankItem(profile_id=owner[2], environment="sandbox", provider_id="fixture-item",
                       token_ciphertext="fixture", institution="Bank", status="ready",
                       next_sync_at=now() + timedelta(hours=1))
        db.add(row)
        db.flush()
        item_id = row.id

    def run_sync(_factory, _plaid, key):
        dispatches.append(key)

    monkeypatch.setattr("daymark.app.sync_connection", run_sync)
    body = b'{"webhook_type":"TRANSACTIONS","webhook_code":"SYNC_UPDATES_AVAILABLE","item_id":"fixture-item"}'

    def sign(issued):
        token = jwt.encode(signature_header, {
            "iat": issued, "request_body_sha256": sha256(body).hexdigest(),
        }, key, algorithms=["ES256"])
        return {"Plaid-Verification": token}

    async with api_client(create_app(settings, factory=factory, plaid=plaid), settings.origin) as client:
        path = "/api/webhooks/plaid"
        issued = int(now().timestamp())
        assert (await client.post(path, content=body)).status_code == 401
        assert (await client.post(path, content=body + b" ", headers=sign(issued))).status_code == 401
        assert (await client.post(path, content=body, headers=sign(issued - 400))).status_code == 401
        assert (await client.post(path, content=body, headers=sign(issued))).status_code == 204
        assert (await client.post(path, content=body, headers=sign(issued))).status_code == 204
    assert dispatches == [item_id]


@pytest.mark.asyncio
async def test_disconnect_archive_export_and_remove_manual_entry(runtime):
    settings, factory = runtime
    owner = login(runtime, "archive-owner")
    other = login(runtime, "archive-other")
    calls = []

    def provider(request):
        calls.append(request.url.path)
        assert request.url.path == "/item/remove"
        assert json.loads(request.content)["access_token"] == "fixture-bank-token"
        return httpx.Response(200, json={"request_id": "fixture"})

    plaid = Plaid(settings, transport=httpx.MockTransport(provider))
    today = now().date()
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="fixture-bank",
                        token_ciphertext=plaid.seal("fixture-bank-token"), institution="Fixture Bank")
        db.add(item)
        db.flush()
        bank_id = item.id
        account = Account(profile_id=owner[2], item_id=item.id, provider_id="checking", name="Fixture Checking",
                          kind="checking", currency="USD", balance=5300)
        db.add(account)
        db.flush()
        account_id = account.id
        entry = Transaction(profile_id=owner[2], item_id=bank_id, account_id=account_id, provider_id="synced",
                            date=today, merchant="=1+1", description="Original statement",
                            amount=-295, currency="USD", pending=False)
        db.add(entry)

    base = "/api/profiles/" + owner[2]
    async with api_client(create_app(settings, plaid=plaid, factory=factory), settings.origin) as client:
        use_identity(client, other)
        assert (await client.delete(base + "/connections/" + bank_id, headers=other[1])).status_code == 404
        assert (await client.get(base + "/export/transactions.csv")).status_code == 404
        use_identity(client, owner)
        for _ in range(2):
            assert (await client.delete(base + "/connections/" + bank_id, headers=owner[1])).status_code == 204
        assert calls == ["/item/remove"]
        assert (await client.post(base + "/sync", headers=owner[1])).json() == {"queued": 0}
        with factory() as db:
            item = db.get(BankItem, bank_id)
            assert item.status == "disconnected" and item.token_ciphertext == ""

        for archived in (True, False):
            result = await client.put(base + f"/accounts/{account_id}/archive", headers=owner[1], json={"archived": archived})
            assert result.json()["archived"] is archived and result.json()["balance"] == 5300
        export = await client.get(base + "/export/transactions.csv")
        assert "attachment" in export.headers["content-disposition"]
        row, = csv.DictReader(StringIO(export.text))
        assert row["Merchant"] == "'=1+1" and row["Amount"] == "-2.95" and row["Currency"] == "USD"

        grant = {"account_id": account_id, "email": "archive-other@example.test"}
        assert (await client.post(base + "/account-shares", headers=owner[1], json=grant)).status_code == 204
        use_identity(client, other)
        shared = "/api/profiles/" + other[2] + "/shared-accounts"
        assert (await client.get(shared)).json() == [{"id": account_id, "name": "Fixture Checking",
                                                     "owner": "Archive-Owner", "balance": 5300, "currency": "USD"}]
        shared_row, = (await client.get(shared + f"/{account_id}/transactions")).json()["rows"]
        assert shared_row["amount"] == -295 and "description" not in shared_row
        assert (await client.get(base + "/snapshot")).status_code == 404
        use_identity(client, owner)
        assert (await client.delete(base + f"/account-shares/{account_id}/{other[3]}", headers=owner[1])).status_code == 204
        use_identity(client, other)
        assert (await client.get(shared + f"/{account_id}/transactions")).status_code == 404
        use_identity(client, owner)

        created = await client.post(base + "/accounts/manual", headers=owner[1], json={
            "request_id": str(uuid4()), "name": "Fixture Cash", "kind": "checking",
            "currency": "USD", "opening_date": today.isoformat(), "opening_balance": 2000,
        })
        account_path = base + "/accounts/" + created.json()["id"]
        receipt = await client.post(account_path + "/manual-entries", headers=owner[1], json={
            "request_id": str(uuid4()), "kind": "expense", "date": today.isoformat(),
            "amount": 400, "description": "Sample expense",
        })
        id_ = receipt.json()["transaction"]["id"]
        assert (await client.delete(account_path + f"/manual-entries/{id_}", headers=owner[1])).status_code == 204
        assert (await client.get(base + f"/transactions/{id_}")).status_code == 404
        snapshot = (await client.get(base + "/snapshot")).json()
        assert next(row for row in snapshot["accounts"] if row["name"] == "Fixture Cash")["balance"] == 2000


def use_identity(client, identity):
    client.cookies.set(COOKIE_NAME, identity[0])


def receipt_fixture():
    data = BytesIO()
    Image.new("RGB", (40, 60), "white").save(data, format="PNG")
    return data.getvalue()


class MemoryReceiptStorage:
    def __init__(self):
        self.objects = {}
        self.fail_writes = False
        self.fail_deletes = False

    def put(self, key, image):
        self.objects[key] = image
        if self.fail_writes:
            raise ReceiptStorageError("Simulated lost upload acknowledgement")

    def put_bytes(self, key, data, content_type):
        self.put(key, data)

    def read(self, key):
        if key not in self.objects:
            raise ReceiptStorageError("Missing simulated receipt")
        return self.objects[key]

    def delete(self, key):
        if self.fail_deletes:
            raise ReceiptStorageError("Simulated storage outage")
        self.objects.pop(key, None)


@pytest.fixture
def photo_storage(runtime):
    endpoint = os.environ.get("DAYMARK_TEST_RUSTFS_ENDPOINT")
    if not endpoint:
        return MemoryReceiptStorage()
    assert urlsplit(endpoint).hostname in {"localhost", "127.0.0.1", "::1"}
    settings = runtime[0].model_copy(update={"receipt_s3_endpoint": endpoint,
        "receipt_s3_bucket": "daymark-test-" + uuid4().hex,
        "receipt_s3_access_key": runtime[0].session_secret, "receipt_s3_secret_key": runtime[0].session_secret})
    storage = ReceiptStorage.from_settings(settings)
    storage.client.create_bucket(Bucket=storage.bucket)
    return storage


async def request_mcp(client, method, params, bearer=None):
    headers = {"Accept": "application/json, text/event-stream"}
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    return await client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


@pytest.mark.asyncio
async def test_sharing_revocation_and_read_only_mcp(runtime):
    settings, factory = runtime
    owner, viewer, stranger = [login(runtime, name) for name in ("owner", "viewer", "stranger")]
    url = "/api/profiles/" + owner[2]
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        assert (await client.get("/api/session")).status_code == 401
        use_identity(client, stranger)
        assert (await client.get(url + "/snapshot")).status_code == 404
        use_identity(client, owner)
        assert (await client.post(url + "/viewers", json={"email": "viewer@example.test"})).status_code == 403
        assert (await client.post(url + "/viewers", headers=owner[1], json={"email": "viewer@example.test"})).status_code == 201
        token = (await client.post(url + "/mcp-tokens", headers=owner[1], json={"label": "Hermes"})).json()
        assert (await client.get(url + "/mcp-tokens")).json()[0].get("token") is None
        use_identity(client, viewer)
        assert (await client.get(url + "/snapshot")).status_code == 200
        assert (await client.post(url + "/sync", headers=viewer[1])).status_code == 403
        assert (await client.get(url + "/mcp-tokens")).status_code == 403
        assert (await request_mcp(client, "tools/list", {})).status_code == 401
        tools = (await request_mcp(client, "tools/list", {}, token["token"])).json()["result"]["tools"]
        assert {tool["name"] for tool in tools} >= {
            "list_accounts", "list_transactions", "spending_summary", "sync_status",
            "search_accounts", "get_account", "search_transactions", "get_budget",
            "reimbursements", "warranties",
        }
        assert "set_budget" not in {tool["name"] for tool in tools}
        assert all(tool["annotations"]["readOnlyHint"] for tool in tools)
        result = (await request_mcp(client, "tools/call", {"name": "list_accounts", "arguments": {}}, token["token"])).json()
        assert result["result"]["structuredContent"]["result"] == []
        use_identity(client, owner)
        role = url + "/viewers/" + viewer[3]
        assert (await client.put(role, headers=owner[1], json={"can_edit": True})).status_code == 204
        use_identity(client, viewer)
        goal_body = {"name": "Household savings", "currency": "USD", "target": 10_000}
        assert (await client.post(url + "/goals", headers=viewer[1], json=goal_body)).status_code == 201
        assert (await client.delete(role, headers=viewer[1])).status_code == 403
        assert (await client.get(url + "/mcp-tokens")).status_code == 403
        assert (await client.get(url + "/export/transactions.csv")).status_code == 403
        assert (await client.post(url + "/sync", headers=viewer[1])).status_code == 403
        use_identity(client, owner)
        assert (await client.put(role, headers=owner[1], json={"can_edit": False})).status_code == 204
        use_identity(client, viewer)
        assert (await client.post(url + "/goals", headers=viewer[1], json=goal_body)).status_code == 403
        use_identity(client, owner)
        assert (await client.delete(url + "/viewers/" + viewer[3], headers=owner[1])).status_code == 204
        assert (await client.delete(url + "/mcp-tokens/" + token["id"], headers=owner[1])).status_code == 204
        assert (await request_mcp(client, "tools/list", {}, token["token"])).status_code == 401
        use_identity(client, viewer)
        assert (await client.get(url + "/snapshot")).status_code == 404


@pytest.mark.asyncio
async def test_rest_api_keys_are_read_only_scoped_and_distinct_from_mcp(runtime):
    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    with factory.begin() as db:
        for identity, name in ((owner, "Owner checking"), (viewer, "Viewer checking")):
            item = BankItem(profile_id=identity[2], environment="sandbox", provider_id=identity[2],
                            token_ciphertext="demo", institution=name, last_import_at=now())
            db.add(item)
            db.flush()
            account = Account(profile_id=identity[2], item_id=item.id, provider_id="checking", name=name,
                              kind="checking", currency="USD", balance=100_00)
            db.add(account)
            db.flush()
            db.add(Transaction(profile_id=identity[2], item_id=item.id, account_id=account.id, provider_id="sample",
                               date=date(2026, 11, 4), merchant=name, description=name, currency="USD", amount=-1200,
                               pending=False, note="Owner-only receipt note", monarch_details={"notes": "Private"}))

    profile = "/api/profiles/" + owner[2]
    keys = profile + "/api-keys"
    accounts = "/api/v1/accounts"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        assert (await client.get(accounts)).status_code == 401
        use_identity(client, owner)
        assert (await client.get(accounts)).status_code == 401
        assert (await client.post(keys, json={"label": "Script"})).status_code == 403
        assert (await client.post(profile + "/viewers", headers=owner[1], json={"email": "viewer@example.test"})).status_code == 201
        created = await client.post(keys, headers=owner[1], json={"label": "Script"})
        assert created.status_code == 201
        assert created.headers["cache-control"] == "no-store"
        key = created.json()
        with factory() as db:
            assert db.get(ApiCredential, key["id"]).digest == digest(key["key"])
        headers = {"Authorization": "Bearer " + key["key"]}
        token = (await client.post(profile + "/mcp-tokens", headers=owner[1], json={"label": "Hermes"})).json()
        assert (await client.get(accounts, headers={"Authorization": "Bearer " + token["token"]})).status_code == 401
        assert (await request_mcp(client, "tools/list", {}, key["key"])).status_code == 401
        assert (await request_mcp(client, "tools/list", {}, token["token"])).status_code == 200
        assert (await client.get(keys)).json() == [{"id": key["id"], "label": "Script", "expiresAt": key["expiresAt"],
                                                  "calls30d": 0, "lastUsedAt": None}]

        use_identity(client, viewer)
        assert (await client.get(keys)).status_code == 403
        assert (await client.post(keys, headers=viewer[1], json={"label": "Forbidden"})).status_code == 403
        assert (await client.delete(keys + "/" + key["id"], headers=viewer[1])).status_code == 403
        client.cookies.clear()
        discovery = (await client.get("/api/v1", headers=headers)).json()
        assert discovery["accounts"] == accounts
        result = await client.get(accounts, headers=headers, params={"profile_id": viewer[2]})
        assert [row["name"] for row in result.json()] == ["Owner checking"]
        assert result.headers["cache-control"] == "no-store"
        assert (await client.post(accounts, headers=headers)).status_code == 405
        assert (await client.get(profile + "/snapshot", headers=headers)).status_code == 401
        bounds = {"start": "2026-11-01", "end": "2026-11-30"}
        history = (await client.get(discovery["transactions"], params=bounds, headers=headers)).json()
        assert len(history) == 1 and history[0]["merchant"] == "Owner checking"
        assert {"note", "monarchDetails", "tags", "photos"}.isdisjoint(history[0])
        assert (await client.get(discovery["transactions"], params={"limit": 101}, headers=headers)).status_code == 422
        assert (await client.get(discovery["spending"], params=bounds, headers=headers)).json() == [
            {"currency": "USD", "category": "Uncategorized", "spending": 1200}]
        assert (await client.get(discovery["syncStatus"], headers=headers)).json()[0]["lastImportAt"]

        use_identity(client, owner)
        expired = (await client.post(keys, headers=owner[1], json={"label": "Expired"})).json()
        with factory.begin() as db:
            db.get(ApiCredential, expired["id"]).expires_at = now() - timedelta(days=1)
        assert (await client.get(accounts, headers={"Authorization": "Bearer " + expired["key"]})).status_code == 401
        assert (await client.delete(keys + "/" + key["id"], headers=owner[1])).status_code == 204
        assert (await client.get(accounts, headers=headers)).status_code == 401
        assert (await client.get(keys)).json() == []


@pytest.mark.asyncio
async def test_health_and_travel_rewards_catalog_migrates_existing_profiles(runtime, monkeypatch):
    settings, factory = runtime
    with monkeypatch.context() as legacy:
        legacy.delitem(STARTER_GROUPS, "Health & Wellness")
        legacy.delitem(STARTER_GROUPS, "Travel")
        owner = login(runtime, "existing")
    fresh = login(runtime, "fresh")
    with factory.begin() as db:
        old = db.scalar(select(Category).where(Category.profile_id == owner[2], Category.automatic_key == "Miscellaneous"))
        pharmacy = Category(profile_id=owner[2], name="Pharmacies", kind="expense")
        retired = Category(profile_id=owner[2], name="Car Rentals", kind="expense", archived_at=now())
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="catalog-upgrade",
                        institution="Example bank", token_ciphertext="demo")
        db.add_all([pharmacy, retired, item])
        db.flush()
        account = Account(profile_id=owner[2], item_id=item.id, name="Sample Card", provider_id="card",
                          kind="credit", provider_subtype="credit card", currency="USD")
        db.add(account)
        db.flush()
        pharmacy_id, account_id, miscellaneous = pharmacy.id, account.id, old.id
        for key, source, primary, detail in (
            ("auto-pharmacy", "provider", "MEDICAL", "MEDICAL_PHARMACIES_AND_SUPPLEMENTS"),
            ("auto-visit", "unassigned", "MEDICAL", "MEDICAL_PRIMARY_CARE"),
            ("auto-hotels", "provider", "TRAVEL", "TRAVEL_LODGING"),
            ("vet", "provider", "MEDICAL", "MEDICAL_VETERINARY_SERVICES"),
            ("retired", "provider", "TRAVEL", "TRAVEL_RENTAL_CARS"),
            ("manual", "manual", "MEDICAL", "MEDICAL_PHARMACIES_AND_SUPPLEMENTS"),
            ("rule", "rule", "TRAVEL", "TRAVEL_LODGING"),
            ("monarch:import", "provider", "TRAVEL", "TRAVEL_LODGING"),
        ):
            db.add(Transaction(profile_id=owner[2], account_id=account_id, item_id=item.id, provider_id=key,
                               date=now().date(), merchant="Example", description="Example", amount=-2400, pending=False,
                               currency="USD", plaid_primary=primary, plaid_detail=detail, category_source=source,
                               category_id=old.id if source != "unassigned" else None))

    migration = import_module("migrations.versions.e21c18dace90_health_travel_categories")
    with factory.kw["bind"].begin() as connection, Operations.context(MigrationContext.configure(connection)):
        schema = connection.get_execution_options().get("schema_translate_map", {}).get(None)
        if schema:
            connection.exec_driver_sql("SET LOCAL search_path TO " + connection.dialect.identifier_preparer.quote(schema))
        migration.upgrade()
        migration.upgrade()

    with factory() as db:
        active = list(db.scalars(select(Category).where(Category.profile_id == owner[2], Category.archived_at.is_(None))))
        by_name = {row.name: row for row in active}
        assert len(active) == len(by_name)
        assert "Pharmacy" not in by_name and by_name["Pharmacies"].id == pharmacy_id
        assert "Car Rentals" not in by_name
        assert by_name["Medical Visits"].parent_id == by_name["Health & Wellness"].id
        assert by_name["Hotels"].parent_id == by_name["Travel"].id
        ledger = {row.provider_id: row for row in db.scalars(select(Transaction).where(Transaction.profile_id == owner[2]))}
        assert ledger["auto-pharmacy"].category_id == pharmacy_id
        assert ledger["auto-visit"].category_id == by_name["Medical Visits"].id
        assert ledger["auto-hotels"].category_id == by_name["Hotels"].id
        assert all(ledger[key].category_id == miscellaneous for key in ("vet", "retired", "manual", "rule", "monarch:import"))
        new_flight = Transaction(category_source="unassigned", plaid_primary="TRAVEL", plaid_detail="TRAVEL_FLIGHTS")
        classify(new_flight, [], provider_categories(db, fresh[2]))
        assert new_flight.category_source == "provider" and db.get(Category, new_flight.category_id).name == "Flights"
        reward_categories = [pharmacy_id, by_name["Medical Visits"].id, by_name["Travel"].id, by_name["Hotels"].id]

    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        result = await client.put(f"/api/profiles/{owner[2]}/accounts/{account_id}/rewards", headers=owner[1],
                                  json={"unit": "cash", "baseRate": 100, "categoryRates": [
                                      {"categoryId": category, "rate": 300} for category in reward_categories]})
        assert result.status_code == 200
        assert len(result.json()["categoryRates"]) == 4


@pytest.mark.asyncio
async def test_category_icons_are_persistent_and_restricted_to_profile_owner(runtime):
    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    profile = f"/api/profiles/{owner[2]}"
    categories = profile + "/categories"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        current = (await client.get(profile + "/snapshot")).json()["categories"]
        groceries = next(category for category in current if category["name"] == "Groceries")
        assert groceries["icon"] is None
        endpoint = f"{categories}/{groceries['id']}"
        icon = {"name": "Groceries", "icon": "shopping-cart"}
        assert (await client.patch(endpoint, headers=owner[1], json=icon)).json()["icon"] == "shopping-cart"
        renamed = await client.patch(endpoint, headers=owner[1], json={"name": "Weekly groceries"})
        assert renamed.json()["icon"] == "shopping-cart"
        assert (await client.patch(endpoint, headers=owner[1], json={**icon, "icon": "<svg>"})).status_code == 422

        created = await client.post(categories, headers=owner[1], json={
            "name": "Office", "group": True, "icon": "briefcase-business",
        })
        assert created.status_code == 201
        group = created.json()
        assert group["icon"] == "briefcase-business"
        assert (await client.post(profile + "/viewers", headers=owner[1], json={"email": "viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        shared = (await client.get(profile + "/snapshot")).json()["categories"]
        assert {c["id"]: c["icon"] for c in shared if c["icon"]} == {
            groceries["id"]: "shopping-cart", group["id"]: "briefcase-business",
        }
        assert (await client.patch(endpoint, headers=viewer[1], json=icon)).status_code == 403
        use_identity(client, owner)
        cleared = await client.patch(endpoint, headers=owner[1], json={"name": "Weekly groceries", "icon": None})
        assert cleared.json()["icon"] is None


@pytest.mark.asyncio
async def test_account_snapshot_identifies_crypto_by_provider_subtype(runtime):
    settings, factory = runtime
    owner = login(runtime, "owner")
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="investments", token_ciphertext="demo",
                        institution="Sample provider")
        db.add(item)
        db.flush()
        save_accounts(db, item, [{"account_id": name, "type": "investment", "subtype": subtype, "name": name,
                                  "balances": {"current": 50, "iso_currency_code": "USD"}}
                                 for name, subtype in (("Exchange", "crypto exchange"), ("Wallet", "non-custodial wallet"),
                                                       ("Brokerage", "brokerage"), ("Unspecified", None))])
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        response = await client.get(f"/api/profiles/{owner[2]}/snapshot")
        assert response.status_code == 200
        accounts = response.json()["accounts"]
        assert {account["name"]: account["isCrypto"] for account in accounts} == {
            "Exchange": True, "Wallet": True, "Brokerage": False, "Unspecified": False,
        }
        assert all(account["kind"] == "investment" and account["balance"] == 5000 for account in accounts)


@pytest.mark.asyncio
async def test_manual_account_activity_updates_balance_history_and_reports(runtime):
    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    settings = settings.model_copy(update={"plaid_client_id": None, "plaid_secret": None})
    url = f"/api/profiles/{owner[2]}"
    today = now().date()
    opening = today - timedelta(days=3)
    purchase_day = today - timedelta(days=2)
    account_body = {
        "request_id": str(uuid4()), "name": "Cash wallet", "kind": "other", "currency": "USD",
        "opening_date": opening.isoformat(), "opening_balance": 10000,
    }
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)

        async def post(path, body):
            return await client.post(url + path, headers=owner[1], json=body)

        assert (await client.post(url + "/accounts/manual", json=account_body)).status_code == 403
        created, duplicate = await asyncio.gather(*[post("/accounts/manual", account_body) for _ in range(2)])
        assert created.status_code == duplicate.status_code == 201
        manual = created.json()
        assert manual == duplicate.json() and manual["isManual"] and manual["balance"] == 10000
        assert (await client.get(url + "/snapshot")).json()["transactions"] == []
        activity = f"/accounts/{manual['id']}/manual-entries"

        def new_entry(kind, description, amount, day=today):
            return {"request_id": str(uuid4()), "kind": kind, "description": description, "amount": amount,
                    "date": day.isoformat()}

        deposit = new_entry("deposit", "Cash from checking", 4000)
        withdrawal = new_entry("withdrawal", "Moved to savings", 1500)
        answers = await asyncio.gather(post(activity, deposit), post(activity, withdrawal), post(activity, deposit))
        assert all(answer.status_code == 201 for answer in answers)
        assert answers[0].json() == answers[2].json()
        assert answers[0].json()["transaction"]["transfer"]
        assert answers[1].json()["transaction"]["amount"] == -1500
        assert (await post(activity, new_entry("expense", "Too early", 1, opening - timedelta(days=1)))).status_code == 422
        expense = await post(activity, {**new_entry("expense", "Local coffee", 750, purchase_day), "note": "Receipt filed"})
        assert expense.status_code == 201
        purchase = expense.json()["transaction"]
        assert purchase["categorySource"] == "rule" and purchase["amount"] == -750 and not purchase["transfer"]
        assert (await post(activity, new_entry("income", "Sold a book", 1200, purchase_day))).status_code == 201

        snapshot = (await client.get(url + "/snapshot")).json()
        assert not snapshot["connections"] and len(snapshot["transactions"]) == 4
        assert snapshot["accounts"] == [{**manual, "balance": 12950}]
        history = (await client.get(f"{url}/accounts/{manual['id']}/balance-history")).json()["rows"]
        assert [(row["date"], row["balance"]) for row in history] == [
            (today.isoformat(), 12950), (purchase_day.isoformat(), 10450), (opening.isoformat(), 10000),
        ]
        report = await post("/reports/query", {"start": opening.isoformat(), "end": today.isoformat(),
                                               "currency": "USD", "account_id": manual["id"]})
        assert report.json()["current"] == {"income": 1200, "spending": 750, "net": 450}

        edit_url = f"{url}{activity}/{purchase['id']}"
        assert (await client.patch(edit_url, json={"amount": 975})).status_code == 403
        for _ in range(2):
            edit = await client.patch(edit_url, headers=owner[1], json={"amount": 975})
            assert edit.status_code == 200
            edited = edit.json()["transaction"]
            assert edited["canEditAmount"] and edited["amount"] == -975
            assert edited["date"] == purchase["date"] and edited["categoryId"] == purchase["categoryId"]
        assert (await client.patch(edit_url, headers=owner[1], json={"amount": 0})).status_code == 422
        with factory.begin() as db:
            stored = db.get(Transaction, purchase["id"])
            assert stored.note == "Receipt filed"
            imported_row = Transaction(profile_id=owner[2], account_id=stored.account_id, item_id=stored.item_id,
                                       provider_id="monarch:imported", merchant="Old import", description="Old import",
                                       date=opening - timedelta(days=1), amount=123, currency="USD", pending=False)
            db.add(imported_row)
            db.flush()
            imported_id = imported_row.id
        assert (await client.patch(f"{url}{activity}/{imported_id}", headers=owner[1], json={"amount": 200})).status_code == 404
        snapshot = (await client.get(url + "/snapshot")).json()
        assert snapshot["accounts"] == [{**manual, "balance": 12725}]
        records = {row["id"]: row for row in snapshot["transactions"]}
        assert records[purchase["id"]]["canEditAmount"] and records[imported_id]["amount"] == 123
        assert not records[imported_id].get("canEditAmount")
        history = (await client.get(f"{url}/accounts/{manual['id']}/balance-history")).json()["rows"]
        assert [(row["date"], row["balance"]) for row in history] == [
            (today.isoformat(), 12725), (purchase_day.isoformat(), 10225), (opening.isoformat(), 10000),
        ]
        report = await post("/reports/query", {"start": opening.isoformat(), "end": today.isoformat(),
                                               "currency": "USD", "account_id": manual["id"]})
        assert report.json()["current"] == {"income": 1200, "spending": 975, "net": 225}

        imported = await post("/imports/monarch/preview", {
            "kind": "balances", "accounts": {"": manual["id"]},
            "csv": f"Date,Balance\n{opening - timedelta(days=1)},90\n{opening},105\n",
        })
        assert [row["status"] for row in imported.json()["rows"]] == ["ready", "invalid"]

        key = (await post("/api-keys", {"label": "Ledger tester"})).json()["key"]
        headers = {"Authorization": "Bearer " + key}
        assert (await client.get("/api/v1/accounts", headers=headers)).json() == snapshot["accounts"]
        assert (await client.get("/api/v1/sync-status", headers=headers)).json() == []
        assert (await post("/viewers", {"email": "viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        assert (await client.get(url + "/snapshot")).json()["accounts"] == snapshot["accounts"]
        assert (await client.post(url + "/accounts/manual", headers=viewer[1], json=account_body)).status_code == 403
        assert (await client.post(url + activity, headers=viewer[1], json=deposit)).status_code == 403
        assert (await client.patch(edit_url, headers=viewer[1], json={"amount": 1125})).status_code == 403
        viewer_row = (await client.get(f"{url}/transactions/{purchase['id']}")).json()
        assert viewer_row["amount"] == -975 and not viewer_row.get("canEditAmount")


@pytest.mark.asyncio
async def test_manual_accounts_preserve_existing_net_worth_history(runtime):
    settings, factory = runtime
    owner = login(runtime, "owner")
    today = now().date()
    yesterday = today - timedelta(days=1)
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="linked", institution="Linked Bank",
                        token_ciphertext="fixture-data")
        db.add(item)
        db.flush()
        accounts = save_accounts(db, item, [{"account_id": "checking", "name": "Checking", "type": "depository",
                                            "subtype": "checking", "balances": {"current": 500, "iso_currency_code": "USD"}}])
        account_id = accounts["checking"].id
        synced = Transaction(profile_id=owner[2], account_id=account_id, item_id=item.id, provider_id="provider-record",
                             date=today, merchant="Synced record", description="Synced record", amount=-100,
                             currency="USD", pending=False)
        db.add(synced)
        db.add(BalanceSnapshot(profile_id=owner[2], account_id=account_id, date=yesterday,
                               balance=40000, currency="USD", source="plaid"))
        db.flush()
        synced_id = synced.id
    url = f"/api/profiles/{owner[2]}"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        for name, day in (("New wallet", today), ("Existing wallet", today - timedelta(days=740))):
            created = await client.post(url + "/accounts/manual", headers=owner[1], json={
                "request_id": str(uuid4()), "name": name, "kind": "other", "currency": "USD",
                "opening_date": day.isoformat(), "opening_balance": 1000,
            })
            assert created.status_code == 201
        insights = (await client.get(url + "/overview-insights")).json()
        assert insights["history"]["USD"] == [
            {"date": yesterday.isoformat(), "balance": 41000}, {"date": today.isoformat(), "balance": 52000},
        ]
        denied = await client.post(url + f"/accounts/{account_id}/manual-entries", headers=owner[1], json={
            "request_id": str(uuid4()), "date": today.isoformat(), "kind": "expense", "description": "Sample", "amount": 100,
        })
        assert denied.status_code == 404
        synced_url = url + f"/accounts/{account_id}/manual-entries/{synced_id}"
        assert (await client.patch(synced_url, headers=owner[1], json={"amount": 200})).status_code == 404
        row = (await client.get(url + f"/transactions/{synced_id}")).json()
        assert row["amount"] == -100 and not row.get("canEditAmount")


@pytest.mark.asyncio
async def test_manual_amount_edit_updates_liabilities_and_preserves_linked_refunds(runtime):
    settings, factory = runtime
    owner = login(runtime, "manual-amount-refund")
    base = f"/api/profiles/{owner[2]}"
    day = now().date().isoformat()
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)

        async def post(path, body):
            response = await client.post(base + path, headers=owner[1], json=body)
            assert response.status_code == 201
            return response.json()

        async def create(name, kind, balance):
            return await post("/accounts/manual", {"request_id": str(uuid4()), "name": name, "kind": kind,
                                                   "currency": "USD", "opening_balance": balance, "opening_date": day})

        async def entry(account, kind, amount, description):
            path = f"/accounts/{account['id']}/manual-entries"
            result = await post(path, {"request_id": str(uuid4()), "kind": kind, "date": day,
                                       "amount": amount, "description": description})
            transaction_id = result["transaction"]["id"]
            return transaction_id, base + path + "/" + transaction_id

        card = await create("Manual card", "credit", 10000)
        cash = await create("Manual wallet", "other", 0)
        purchase, purchase_edit = await entry(card, "expense", 5000, "Sample purchase")
        credit, credit_edit = await entry(cash, "income", 2000, "Sample refund")
        tracking = base + f"/transactions/{purchase}/refund"
        assert (await client.put(tracking, headers=owner[1], json={"expected": 2000})).status_code == 200
        assert (await client.put(tracking + f"/matches/{credit}", headers=owner[1], json={"action": "link"})).status_code == 200
        assert (await client.patch(purchase_edit, headers=owner[1], json={"amount": 1000})).status_code == 422
        assert (await client.patch(purchase_edit, headers=owner[1], json={"amount": 6000})).status_code == 200
        assert (await client.patch(credit_edit, headers=owner[1], json={"amount": 6100})).status_code == 422
        assert (await client.patch(credit_edit, headers=owner[1], json={"amount": 2200})).status_code == 200
        snapshot = (await client.get(base + "/snapshot")).json()
        assert {account["id"]: account["balance"] for account in snapshot["accounts"]} == {card["id"]: 16000, cash["id"]: 2200}
        assert (await client.get(tracking)).json()["tracking"]["returned"] == 2200


@pytest.mark.asyncio
async def test_card_rewards_use_account_subtypes_and_rank_recent_expenses(runtime):
    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="rewards", token_ciphertext="demo",
                        institution="Sample issuer")
        db.add(item)
        db.flush()
        source = [{"account_id": identifier, "type": kind, "subtype": subtype, "name": identifier,
                   "balances": {"current": 50, "iso_currency_code": "USD"}}
                  for identifier, kind, subtype in (("Card", "credit", "credit card"), ("PayPal", "credit", "paypal"),
                                                    ("Checking", "depository", "checking"))]
        accounts = save_accounts(db, item, source)
        card_id = accounts["Card"].id
        paypal_id = accounts["PayPal"].id
        checking_id = accounts["Checking"].id
        categories = {row.name: row.id for row in db.scalars(select(Category).where(Category.profile_id == owner[2]))}
        foreign_category = db.scalar(select(Category.id).where(Category.profile_id == viewer[2],
                                                             Category.name == "Groceries"))
        for index, (category, amount, currency, days, pending) in enumerate([
            ("Groceries", -15000, "USD", 3, False), ("Coffee Shops", -700, "USD", 8, False),
            ("Coffee Shops", -9000, "CAD", 6, False), ("Coffee Shops", -99000, "USD", 115, False),
            ("Coffee Shops", -91000, "USD", 1, True), ("Credit Card Payment", -99999, "USD", 1, False),
        ]):
            db.add(Transaction(profile_id=owner[2], account_id=checking_id, item_id=item.id, provider_id=str(index),
                               date=now().date() - timedelta(days=days), merchant="Example", description="Example",
                               amount=amount, currency=currency, pending=pending, category_id=categories[category]))
        item_id = item.id
    profile = "/api/profiles/" + owner[2]
    url = profile + "/accounts/" + card_id + "/rewards"
    rates = {"unit": "points", "baseRate": 100, "pointValue": 125, "balance": 2000500, "terms": "Check quarterly cap",
             "categoryRates": [{"categoryId": categories["Groceries"], "rate": 300}], "recommend": True}
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        accounts = {row["name"]: row["isCreditCard"] for row in (await client.get(profile + "/snapshot")).json()["accounts"]}
        assert accounts == {"Card": True, "PayPal": False, "Checking": False}
        assert (await client.get(url)).json() is None
        for account_id in (paypal_id, checking_id):
            assert (await client.put(f"{profile}/accounts/{account_id}/rewards", headers=owner[1], json=rates)).status_code == 422
        assert (await client.put(url, json=rates)).status_code == 403
        for rejected in ([{"categoryId": foreign_category, "rate": 300}], rates["categoryRates"] * 2):
            assert (await client.put(url, headers=owner[1], json={**rates, "categoryRates": rejected})).status_code == 422
        saved = await client.put(url, headers=owner[1], json=rates)
        assert saved.status_code == 200
        assert saved.json()["balanceUpdatedAt"]
        revised = (await client.put(url, headers=owner[1], json={**rates, "recommend": False})).json()
        assert revised["balanceUpdatedAt"] == saved.json()["balanceUpdatedAt"]
        assert revised["recommend"] is False
        with factory.begin() as db:
            save_accounts(db, db.get(BankItem, item_id), [{**source[0], "subtype": None}])
        overview = (await client.get(profile + "/card-rewards")).json()
        assert overview["cards"] == [revised]
        assert overview["topCategories"] == {"USD": [categories["Groceries"], categories["Coffee Shops"]],
                                              "CAD": [categories["Coffee Shops"]]}
        assert (await client.post(profile + "/viewers", headers=owner[1], json={"email": "viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        assert (await client.get(profile + "/card-rewards")).status_code == 403
        assert (await client.get(url)).status_code == 403
        assert (await client.put(url, headers=viewer[1], json=rates)).status_code == 403


@pytest.mark.asyncio
async def test_hosted_link_sync_cursor_pending_and_rule_correction(runtime, photo_storage):
    settings, factory = runtime
    owner, outsider = [login(runtime, name) for name in ("owner", "outsider")]
    counters = {"exchange": 0, "pages": 0}
    base = {"account_id": "remote-account", "date": "2026-11-30", "name": "Café Coffee",
            "amount": 6.5, "iso_currency_code": "USD"}

    def provider(request):
        data = json.loads(request.content)
        match request.url.path:
            case "/link/token/create":
                assert data["user"]["client_user_id"] == owner[2]
                reply = {"link_token": "sandbox-test-link", "hosted_link_url": "https://secure.plaid.com/hl/test",
                         "expiration": (now() + timedelta(minutes=30)).isoformat()}
            case "/link/token/get":
                reply = {"link_sessions": [{"results": {"item_add_results": [
                    {"public_token": "sandbox-public-test", "institution": {"name": "Sandbox Bank"}}]}}]}
            case "/item/public_token/exchange":
                counters["exchange"] += 1
                reply = {"item_id": "remote-item", "access_token": "sandbox-access-test"}
            case "/accounts/get":
                reply = {"accounts": [{"account_id": "remote-account", "name": "Checking", "mask": "1234",
                                       "type": "depository", "subtype": "checking",
                                       "balances": {"current": 100, "iso_currency_code": "USD"}}]}
            case "/transactions/sync":
                counters["pages"] += 1
                cursor = data.get("cursor")
                if counters["pages"] == 2:
                    assert cursor == "page"
                    return httpx.Response(400, json={"error_code": "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION"})
                if cursor is None:
                    reply = {"added": [{**base, "transaction_id": "pending", "pending": True}],
                             "modified": [], "removed": [], "has_more": True, "next_cursor": "page"}
                elif cursor == "page":
                    reply = {"added": [], "modified": [], "removed": [], "has_more": False, "next_cursor": "first"}
                else:
                    assert cursor == "first"
                    reply = {"added": [{**base, "transaction_id": "posted", "pending": False, "pending_transaction_id": "pending"}],
                             "modified": [], "removed": [{"transaction_id": "pending"}], "has_more": False, "next_cursor": "second"}
            case "/item/get":
                reply = {"status": {"transactions": {"last_successful_update": now().isoformat()}}}
            case _:
                raise AssertionError(request.url.path)
        return httpx.Response(200, json=reply)

    plaid = Plaid(settings, transport=httpx.MockTransport(provider))
    async with api_client(create_app(settings, factory=factory, plaid=plaid, receipt_storage=photo_storage), settings.origin) as client:
        use_identity(client, owner)
        url = "/api/profiles/" + owner[2]
        launch = (await client.post(url + "/links", headers=owner[1])).json()
        link = "/links/" + launch["id"] + "/complete"
        use_identity(client, outsider)
        assert (await client.post("/api/profiles/" + outsider[2] + link, headers=outsider[1])).status_code == 404
        use_identity(client, owner)
        assert (await client.post(url + link, headers=owner[1])).json() == {"state": "linked"}
        assert (await client.post(url + link, headers=owner[1])).json() == {"state": "linked"}
        assert counters == {"exchange": 1, "pages": 4}
        snapshot = (await client.get(url + "/snapshot")).json()
        assert snapshot["accounts"][0]["balance"] == 10000
        assert snapshot["connections"][0]["lastImportAt"]
        received = snapshot["transactions"][0]
        assert (received["amount"], received["pending"], received["categorySource"]) == (-650, True, "rule")
        preferred = next(category["id"] for category in snapshot["categories"] if category["name"] == "Groceries")
        assert (await client.patch(url + "/transactions/" + received["id"], headers=owner[1],
                                   json={"category_id": preferred, "remember": True})).json()["remembered"]
        account_url = url + "/accounts/" + snapshot["accounts"][0]["id"]
        assert (await client.patch(account_url, headers=owner[1], json={"nickname": "Everyday"})).json()["name"] == "Everyday"
        pending_url = url + "/transactions/" + received["id"]
        assert (await client.put(pending_url + "/note", headers=owner[1], json={"note": "Work receipt"})).status_code == 200
        attachment = await client.post(pending_url + "/photos", headers=owner[1], content=receipt_fixture())
        assert attachment.status_code == 201
        photo = attachment.json()["id"]
        with factory() as db:
            metadata = db.get(TransactionPhoto, photo)
            key = metadata.object_key
            assert key.startswith("receipts/")
            assert metadata.image is None
        assert photo_storage.read(key) == receipt_image(receipt_fixture())
        assert (await client.post(url + "/sync", headers=owner[1])).status_code == 202
        after = (await client.get(url + "/snapshot")).json()
        posted = after["transactions"]
        assert [(row["pending"], row["categoryId"], row["categorySource"]) for row in posted] == [(False, preferred, "manual")]
        assert after["accounts"][0]["name"] == "Everyday"
        assert (await client.get(url + "/transactions", params={"query": "Everyday"})).json()["rows"][0]["id"] == posted[0]["id"]
        posted_url = url + "/transactions/" + posted[0]["id"]
        assert (await client.get(posted_url + "/details")).json() == {"note": "Work receipt", "photos": [photo]}
        image = await client.get(posted_url + "/photos/" + photo)
        assert image.headers["cache-control"] == "no-store" and image.headers["content-type"] == "image/jpeg"
        assert (await client.delete(posted_url + "/photos/" + photo, headers=owner[1])).status_code == 204
        assert (await client.get(posted_url + "/photos/" + photo)).status_code == 404
        with pytest.raises(ReceiptStorageError):
            photo_storage.read(key)
        with factory() as db:
            assert db.get(ReceiptObject, key) is None
        assert (await client.patch(account_url, headers=owner[1], json={"nickname": None})).json()["name"] == "Checking"
        with factory() as db:
            item = db.scalar(select(BankItem))
            assert item.cursor == "second"
            assert item.token_ciphertext != "sandbox-access-test"
        token = (await client.post(url + "/mcp-tokens", headers=owner[1], json={"label": "Hermes"})).json()["token"]
        result = (await request_mcp(client, "tools/call", {"name": "list_transactions", "arguments": {}}, token)).json()
        assert result["result"]["structuredContent"]["result"][0]["amount"] == -650
        assert "note" not in result["result"]["structuredContent"]["result"][0]


@pytest.mark.asyncio
async def test_existing_plaid_history_is_enriched_without_replacing_edits(runtime):
    settings, factory = runtime
    owner = login(runtime, "owner")
    cursors = []
    groceries = {"primary": "FOOD_AND_DRINK", "detailed": "FOOD_AND_DRINK_GROCERIES"}
    historical = [{"transaction_id": key, "personal_finance_category": groceries} for key in ("old", "manual", "ghost")]

    def provider(request):
        data = json.loads(request.content)
        if request.url.path == "/transactions/sync":
            cursor = data.get("cursor")
            cursors.append(cursor)
            return httpx.Response(200, json={
                "added": historical if cursor is None else [], "has_more": False,
                "next_cursor": "replay" if cursor is None else "incremental-next",
                "removed": [{"transaction_id": "manual"}] if cursor is None else [],
            })
        if request.url.path == "/accounts/get":
            return httpx.Response(200, json={"accounts": [{"account_id": "account", "name": "Checking", "type": "depository",
                                                           "balances": {"iso_currency_code": "USD", "current": 100}}]})
        assert request.url.path == "/item/get"
        return httpx.Response(200, json={})

    plaid = Plaid(settings, transport=httpx.MockTransport(provider))
    with factory.begin() as db:
        items = BankItem(profile_id=owner[2], provider_id="legacy", environment="sandbox", institution="Sandbox",
                         token_ciphertext=plaid.seal("fixture"), cursor="incremental")
        db.add(items)
        db.flush()
        item_id = items.id
        account = Account(profile_id=owner[2], item_id=item_id, provider_id="account", name="Checking", kind="checking", currency="USD")
        db.add(account)
        db.flush()
        categories = {row.name: row for row in db.scalars(select(Category).where(Category.profile_id == owner[2]))}
        target = categories["Groceries"].id
        categories["Groceries"].name = "Food at home"
        manual = categories["Miscellaneous"].id
        for key in ("old", "manual"):
            db.add(Transaction(profile_id=owner[2], item_id=item_id, account_id=account.id, provider_id=key,
                               merchant="Sample Merchant", description="Original Purchase", currency="USD", amount=-2500,
                               date=date(2026, 11, 1), pending=False, note="Keep this",
                               category_source="manual" if key == "manual" else "unassigned",
                               category_id=manual if key == "manual" else None))
    assert sync_item(factory, plaid, item_id)
    with factory() as db:
        item = db.get(BankItem, item_id)
        assert item.categories_backfilled and item.cursor == "incremental-next"
        rows = {row.provider_id: row for row in db.scalars(select(Transaction))}
        assert set(rows) == {"old", "manual"}
        assert (rows["old"].category_id, rows["old"].category_source) == (target, "provider")
        assert (rows["manual"].category_id, rows["manual"].category_source) == (manual, "manual")
        assert all(row.note == "Keep this" for row in rows.values())
    assert cursors == [None, "incremental"]
    async with api_client(create_app(settings, factory=factory, plaid=plaid), settings.origin) as client:
        use_identity(client, owner)
        url = "/api/profiles/" + owner[2]
        assert (await client.post(url + "/rules/apply", headers=owner[1])).json() == {"changed": 0}
        assert (await client.post(url + "/sync", headers=owner[1])).status_code == 202
    assert cursors == [None, "incremental", "incremental-next"]


@pytest.mark.asyncio
async def test_planning_totals_and_owner_only_transaction_details(runtime, photo_storage):
    settings, factory = runtime
    owner, viewer, stranger = [login(runtime, name) for name in ("owner", "viewer", "stranger")]
    url = "/api/profiles/" + owner[2]
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], provider_id="sample", environment="sandbox", institution="Sandbox", token_ciphertext="fixture")
        db.add(item)
        db.flush()
        account = Account(profile_id=owner[2], item_id=item.id, provider_id="account", name="Checking", kind="checking", currency="USD")
        db.add(account)
        db.flush()
        categories = {row.name: row.id for row in db.scalars(select(Category).where(Category.profile_id == owner[2]))}
        ledger = [
            ("Paychecks", 100_000, "USD", False, False), ("Groceries", -18_000, "USD", False, False),
            ("Groceries", 3000, "USD", False, False), ("Groceries", -5000, "CAD", False, False),
            ("Groceries", -7000, "USD", True, False), ("Credit Card Payment", -24_000, "USD", False, True),
            (None, -2000, "USD", False, False), (None, 4000, "USD", False, True),
        ]
        sample = []
        for index, (name, amount, currency, pending, transfer) in enumerate(ledger):
            row = Transaction(profile_id=owner[2], account_id=account.id, item_id=item.id, provider_id=str(index),
                              date=date(2026, 11, 4), merchant="Example", description="Example",
                              currency=currency, amount=amount, pending=pending, transfer=transfer, category_id=categories.get(name))
            db.add(row)
            sample.append(row)
        db.flush()
        transaction = url + "/transactions/" + sample[1].id
        account_url = url + "/accounts/" + account.id
    report_url = url + "/monthly-report"
    report_filter = {"month": "2026-11", "currency": "USD"}
    budget_url = url + "/budgets/" + categories["Groceries"]
    budget = {**report_filter, "amount": 20_000}
    async with api_client(create_app(settings, factory=factory, receipt_storage=photo_storage), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.post(url + "/viewers", headers=owner[1], json={"email": "viewer@example.test"})).status_code == 201
        assert (await client.put(budget_url, json=budget)).status_code == 403
        assert (await client.put(budget_url, headers=owner[1], json=budget)).status_code == 204
        assert (await client.put(url + "/budgets/" + categories["Credit Card Payment"], headers=owner[1], json=budget)).status_code == 422
        assert (await client.post(transaction + "/photos", headers=owner[1], content=b"<svg/>")).status_code == 422
        assert (await client.post(transaction + "/photos", headers=owner[1], content=b" " * (1024 * 1024 + 1))).status_code == 413
        photo = (await client.post(transaction + "/photos", headers=owner[1], content=receipt_fixture())).json()["id"]
        report = (await client.get(report_url, params=report_filter)).json()
        assert report["trend"][-1] == {"month": "2026-11", "income": 100_000, "spending": 17_000, "net": 83_000}
        assert report["currencies"] == ["CAD", "USD"]
        assert report["budgets"][0]["amount"] == 20_000
        assert next(row for row in report["categories"] if row["categoryId"] == categories["Groceries"])["spending"] == 15_000
        browse = (await client.get(url + "/transactions", params={**report_filter, "posted_only": True})).json()
        assert len(browse["rows"]) == 4
        use_identity(client, viewer)
        assert (await client.get(report_url, params=report_filter)).status_code == 200
        assert (await client.put(budget_url, headers=viewer[1], json=budget)).status_code == 403
        assert (await client.patch(account_url, headers=viewer[1], json={"nickname": "Other"})).status_code == 403
        assert (await client.get(transaction + "/details")).status_code == 403
        assert (await client.get(transaction + "/photos/" + photo)).status_code == 403
        assert (await client.put(transaction + "/note", headers=viewer[1], json={"note": "Private"})).status_code == 403
        use_identity(client, stranger)
        assert (await client.get(report_url, params=report_filter)).status_code == 404
        use_identity(client, owner)
        assert (await client.put(budget_url, headers=owner[1], json={**budget, "amount": 0})).status_code == 204
        assert (await client.get(report_url, params=report_filter)).json()["budgets"] == []


@pytest.mark.asyncio
async def test_personal_debts_repayment_history_and_owner_access(runtime):
    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    profile = f"/api/profiles/{owner[2]}"
    path = profile + "/debts"
    loan = path + "/" + str(uuid4())
    repayment = loan + "/repayments/" + str(uuid4())
    today = now().date()
    details = {"counterparty": "Sample friend", "direction": "lent", "currency": "USD", "principal": 30_000,
               "opened_on": (today - timedelta(days=3)).isoformat(),
               "due_on": (today + timedelta(days=7)).isoformat(), "note": "Private example"}
    payment = {"paid_on": today.isoformat(), "amount": 10_000, "note": "First payment"}
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        headers = owner[1]
        assert (await client.put(loan, json=details)).status_code == 403
        assert (await client.put(loan, headers=headers, json=details)).status_code == 204
        assert (await client.put(loan, headers=headers, json=details)).status_code == 204
        borrowed = await client.put(path + "/" + str(uuid4()), headers=headers, json={
            **details, "counterparty": "Sample lender", "direction": "borrowed", "currency": "CAD",
        })
        assert borrowed.status_code == 204
        answers = await asyncio.gather(*[client.put(repayment, headers=headers, json=payment) for _ in range(2)])
        assert all(response.status_code == 204 for response in answers)
        rows = (await client.get(path)).json()
        assert len(rows) == 2
        debt = next(row for row in rows if row["direction"] == "lent")
        assert debt["outstanding"] == 20_000 and len(debt["repayments"]) == 1
        assert debt["note"] == "Private example" and debt["repayments"][0]["note"] == "First payment"
        assert (await client.put(loan, headers=headers, json={**details, "principal": 9000})).status_code == 409
        assert (await client.put(loan, headers=headers, json={**details, "currency": "CAD"})).status_code == 409
        assert (await client.put(repayment, headers=headers, json={
            **payment, "paid_on": (today - timedelta(days=4)).isoformat(),
        })).status_code == 422

        others = [loan + "/repayments/" + str(uuid4()) for _ in range(2)]
        answers = await asyncio.gather(*[
            client.put(endpoint, headers=headers, json={**payment, "amount": 20_000}) for endpoint in others
        ])
        assert sorted(response.status_code for response in answers) == [204, 409]
        settled = next(row for row in (await client.get(path)).json() if row["id"] == debt["id"])
        assert settled["outstanding"] == 0 and len(settled["repayments"]) == 2
        assert (await client.put(repayment, headers=headers, json={**payment, "amount": 8000})).status_code == 204
        changed = next(row for row in (await client.get(path)).json() if row["id"] == debt["id"])
        assert changed["outstanding"] == 2000
        assert (await client.delete(repayment, headers=headers)).status_code == 204
        remaining = next(row for row in (await client.get(path)).json() if row["id"] == debt["id"])
        assert remaining["outstanding"] == 10_000 and len(remaining["repayments"]) == 1

        assert (await client.post(profile + "/viewers", headers=headers, json={"email": "viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        assert (await client.get(path)).status_code == 403
        assert (await client.put(loan, headers=viewer[1], json=details)).status_code == 403
        viewer_repayment = repayment.replace(owner[2], viewer[2])
        assert (await client.put(viewer_repayment, headers=viewer[1], json=payment)).status_code == 404
        use_identity(client, owner)
        assert (await client.delete(loan, headers=headers)).status_code == 204
        assert [row["direction"] for row in (await client.get(path)).json()] == ["borrowed"]
        assert (await client.get(profile + "/snapshot")).json()["transactions"] == []


@pytest.mark.asyncio
async def test_debt_contacts_interest_documents_and_private_sharing(runtime, photo_storage):
    settings, factory = runtime
    owner, friend, stranger = [login(runtime, name) for name in ("owner", "friend", "stranger")]
    profile, recipient, other = [f"/api/profiles/{identity[2]}" for identity in (owner, friend, stranger)]
    loan_id = str(uuid4())
    contact_id = str(uuid4())
    contact_url = profile + "/people/" + contact_id
    debt_url = profile + "/debts/" + loan_id
    document_url = debt_url + "/documents/" + str(uuid4())
    repayment_url = debt_url + "/repayments/" + str(uuid4())
    seen_url = recipient + "/debts/shared/" + owner[2] + "/" + loan_id + "/seen"
    today = now().date()
    loan = {"counterparty": "Friend", "person_id": contact_id, "direction": "lent", "currency": "CAD",
            "principal": 100_000, "opened_on": (today - timedelta(days=20)).isoformat(),
            "interest_bps": 3650, "grace_through": (today - timedelta(days=10)).isoformat(),
            "note": "Owner only"}
    content = b"%PDF-1.4\n% Synthetic contract."
    async with api_client(create_app(settings, factory=factory, receipt_storage=photo_storage), settings.origin) as client:
        use_identity(client, owner)
        headers = owner[1]
        contact = {"name": "Friend", "email": "FRIEND@example.test"}
        assert (await client.put(contact_url, headers=headers, json=contact)).status_code == 204
        people = (await client.get(profile + "/people")).json()
        assert people == [{"id": contact_id, "name": "Friend", "email": "friend@example.test", "linked": True}]
        assert (await client.put(profile + "/people/" + str(uuid4()), headers=headers,
                                 json={**contact, "name": "Friend duplicate"})).status_code == 409
        assert (await client.put(debt_url, headers=headers, json=loan)).status_code == 204
        assert (await client.put(document_url, headers={**headers, "X-Daymark-Filename": "contract.html"},
                                 content=b"<html>")).status_code == 422
        upload_headers = {**headers, "X-Daymark-Filename": "Loan%20agreement.pdf"}
        assert (await client.put(document_url, headers=upload_headers, content=content)).status_code == 204
        assert (await client.put(document_url, headers=upload_headers, content=content)).status_code == 204
        assert (await client.put(repayment_url, headers=headers, json={
            "amount": 10_000, "paid_on": (today - timedelta(days=5)).isoformat(), "note": "Private note",
        })).status_code == 204
        assert (await client.put(debt_url, headers=headers, json={**loan, "share": True})).status_code == 204
        debt, = (await client.get(profile + "/debts")).json()
        assert debt["shared"] and debt["personId"] == contact_id
        assert debt["amountRepaid"] == 10_000 and debt["principalOutstanding"] == 90_500
        assert debt["interestPaid"] == 500 and debt["interestAccrued"] == 953 and debt["outstanding"] == 90_953
        assert debt["repayments"][0]["balanceAfter"] == 90_500
        assert len(debt["documents"]) == 1 and debt["documents"][0]["name"] == "Loan agreement.pdf"
        download = await client.get(document_url)
        assert download.content == content and download.headers["content-disposition"].startswith("attachment")
        with factory() as db:
            object_key = db.scalar(select(ReceiptObject.key))
        assert object_key.startswith("receipts/") and object_key.endswith(".pdf")
        assert clean_receipt_objects(factory, photo_storage, key=object_key) == 0

        use_identity(client, friend)
        row, = (await client.get(recipient + "/debts/shared")).json()
        assert row["counterparty"] == "Owner" and row["direction"] == "borrowed" and row["unread"]
        assert row["outstanding"] == debt["outstanding"] and "note" not in row and "documents" not in row
        assert "note" not in row["repayments"][0]
        assert (await client.get(document_url)).status_code == 404
        assert (await client.put(seen_url, headers=friend[1])).status_code == 204
        assert not (await client.get(recipient + "/debts/shared")).json()[0]["unread"]
        use_identity(client, stranger)
        assert (await client.get(other + "/debts/shared")).json() == []
        assert (await client.put(seen_url.replace(recipient, other), headers=stranger[1])).status_code == 404

        use_identity(client, owner)
        assert (await client.put(contact_url, headers=headers, json={"name": "Renamed friend", "email": None})).status_code == 204
        debt, = (await client.get(profile + "/debts")).json()
        assert not debt["shared"] and debt["counterparty"] == "Renamed friend"
        assert (await client.delete(document_url, headers=headers)).status_code == 204
        assert (await client.get(document_url)).status_code == 404
        with factory() as db:
            assert db.get(ReceiptObject, object_key) is None
        use_identity(client, friend)
        assert (await client.get(recipient + "/debts/shared")).json() == []


@pytest.mark.asyncio
async def test_payoff_uses_liabilities_and_borrowed_debt_without_recording_payments(runtime):
    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    profile = f"/api/profiles/{owner[2]}"
    payoff = profile + "/debt-payoff"
    today = now().date().isoformat()
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="payoff-fixture",
                        token_ciphertext="fixture", institution="Example Bank", status="ready")
        db.add(item)
        db.flush()
        card = Account(profile_id=owner[2], item_id=item.id, provider_id="card", kind="credit", name="Example Card",
                       provider_subtype="credit card", balance=100_000, currency="USD")
        db.add_all([card, Account(profile_id=owner[2], item_id=item.id, provider_id="credit", kind="credit",
                                 name="Overpaid Card", balance=-100, currency="USD")])
        db.flush()
        card_id = card.id
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        headers = owner[1]
        manual = await client.post(profile + "/accounts/manual", headers=headers, json={
            "request_id": str(uuid4()), "name": "Family auto loan", "kind": "loan", "currency": "CAD",
            "opening_date": today, "opening_balance": 300_000,
        })
        assert manual.status_code == 201
        manual_id = manual.json()["id"]
        response = await client.post(profile + "/accounts/" + manual_id + "/manual-entries", headers=headers, json={
            "request_id": str(uuid4()), "kind": "deposit", "date": today, "description": "Actual payment", "amount": 10_000,
        })
        assert response.status_code == 201 and response.json()["transaction"]["transfer"]
        for direction in ("lent", "borrowed"):
            response = await client.put(profile + "/debts/" + str(uuid4()), headers=headers, json={
                "counterparty": direction.title(), "direction": direction, "currency": "USD",
                "principal": 20_000, "opened_on": today,
            })
            assert response.status_code == 204
        rows = {row["name"]: row for row in (await client.get(payoff)).json()}
        assert set(rows) == {"Example Card", "Overpaid Card", "Family auto loan", "Borrowed"}
        assert rows["Family auto loan"]["balance"] == 290_000
        card_path = payoff + "/account/" + card_id
        config = {"apr_bps": 2400, "minimum": 10_000, "planned": 15_000}
        assert (await client.put(card_path, headers=headers, json={**config, "planned": 5_000})).status_code == 422
        assert (await client.put(card_path, headers=headers, json=config)).status_code == 204
        result = await client.post(payoff + "/simulation", headers=headers, json={"currency": "USD", "monthly_extra": 5000})
        assert result.status_code == 200
        comparison = result.json()
        assert comparison["startingBalance"] == 100_000 and comparison["scheduledMonthly"] == 15_000
        assert comparison["excluded"] == [rows["Borrowed"]["key"]]
        assert comparison["scenarios"][0]["months"] > comparison["scenarios"][1]["months"]
        assert (await client.get(profile + "/snapshot")).json()["transactions"][0]["description"] == "Actual payment"
        assert (await client.put(card_path, headers=headers, json={**config, "excluded": True})).status_code == 204
        assert (await client.post(payoff + "/simulation", headers=headers, json={"currency": "USD"})).status_code == 422
        assert (await client.post(profile + "/viewers", headers=headers, json={"email": "viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        assert (await client.get(payoff)).status_code == 403
        assert (await client.post(payoff + "/simulation", headers=viewer[1], json={"currency": "USD"})).status_code == 403
        assert (await client.put(card_path, headers=viewer[1], json=config)).status_code == 403


@pytest.mark.asyncio
async def test_goal_follows_multiple_balances_and_projects_from_completed_months(runtime):
    from daymark.planning import month_offset

    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    profile = f"/api/profiles/{owner[2]}"
    path = profile + "/goals"
    today = now().date()
    start = month_offset(today, -2)
    last = month_offset(today, -1)
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="goal-fixture",
                        token_ciphertext="fixture", institution="Example Bank", status="ready")
        db.add(item)
        db.flush()
        accounts = [Account(profile_id=owner[2], item_id=item.id, provider_id=name, kind=kind,
                            name=name, balance=balance, currency=currency)
                    for name, kind, balance, currency in (("Savings", "savings", 200_000, "USD"),
                        ("Emergency cash", "savings", 50_000, "USD"), ("Reserve", "checking", 100_000, "USD"),
                        ("Different currency", "savings", 50_000, "CAD"), ("Credit", "credit", 50_000, "USD"))]
        db.add_all(accounts)
        db.flush()
        savings, cash, reserve, cad, card = [row.id for row in accounts]
        deposit_events = [(savings, start, 30_000), (cash, start, 10_000), (savings, last, 30_000), (cash, last, 10_000),
                          (cash, last, -7_000), (savings, last, 7_000), (cash, today, 100_000)]
        for i, (account, day, amount) in enumerate(deposit_events):
            db.add(Transaction(profile_id=owner[2], item_id=item.id, account_id=account, provider_id=f"goal-txn-{i}",
                               date=day, merchant="Fixture", description="Fixture", amount=amount, currency="USD", pending=False))
        db.add(Transaction(profile_id=owner[2], item_id=item.id, account_id=savings, provider_id="goal-pending",
                           date=last, merchant="Pending", description="Pending", amount=80_000, currency="USD", pending=True))
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        headers = owner[1]
        body = {"name": "Emergency fund", "currency": "USD", "target": 500_000, "allocations": {reserve: 10_000},
                "linked_accounts": [savings, cash]}
        answer = await client.post(path, json=body, headers=headers)
        assert answer.status_code == 201
        goal = answer.json()
        assert goal["saved"] == 260_000 and goal["linkedAccounts"] == [savings, cash]
        detail_path = path + "/" + goal["id"]
        detail = (await client.get(detail_path)).json()
        assert detail["source"] == "accounts"
        assert [row["amount"] for row in detail["history"][-3:]] == [40_000, 40_000, 100_000]
        assert detail["forecast"] == {"status": "estimated", "monthlyRate": 40_000, "monthsObserved": 2,
                                      "monthsRemaining": 6, "expectedOn": month_offset(today, 6).isoformat()}
        assert (await client.post(path, json={**body, "allocations": {}}, headers=headers)).status_code == 409
        assert (await client.post(path, json={**body, "allocations": {savings: 50}, "linked_accounts": []},
                                  headers=headers)).status_code == 409
        assert (await client.post(path, json={**body, "allocations": {}, "linked_accounts": [reserve]},
                                  headers=headers)).status_code == 409
        for key in (cad, card):
            assert (await client.put(detail_path, json={**body, "linked_accounts": [key]}, headers=headers)).status_code == 422

        with factory.begin() as db:
            db.get(Account, savings).balance += 20_000
        rerendered = (await client.get(path)).json()[0]
        assert rerendered["saved"] == 280_000
        old_payload = {key: value for key, value in body.items() if key != "linked_accounts"}
        assert (await client.put(detail_path, json=old_payload, headers=headers)).json()["linkedAccounts"] == [savings, cash]

        budget = profile + "/budget-contributions/" + goal["id"]
        for day, amount in [(start, 12_000), (last, 18_000)]:
            assert (await client.put(budget, json={"month": day.isoformat()[:7], "currency": "USD",
                                                  "contributed": amount, "planned": 999_999}, headers=headers)).status_code == 204
        detail = (await client.get(detail_path)).json()
        assert detail["source"] == "recorded" and detail["forecast"]["monthlyRate"] == 15_000
        assert detail["forecast"]["monthsRemaining"] == 15 and detail["saved"] == 280_000

        use_identity(client, viewer)
        assert (await client.get(detail_path)).status_code == 404
        use_identity(client, owner)
        assert (await client.post(profile + "/viewers", headers=headers, json={"email": "viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        assert (await client.get(detail_path)).status_code == 200
        assert (await client.put(detail_path, json={**body, "linked_accounts": []}, headers=viewer[1])).status_code == 403


@pytest.mark.asyncio
async def test_monthly_income_flex_adjustments_and_repeating_savings(runtime):
    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    url = f"/api/profiles/{owner[2]}"
    period = {"month": "2026-12", "currency": "USD"}
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        headers = owner[1]
        categories = {row["name"]: row["id"] for row in (await client.get(url + "/snapshot")).json()["categories"]}
        category = await client.post(url + "/categories", headers=headers, json={"name": "Gifts"})
        categories["Gifts"] = category.json()["id"]

        async def report(month="2026-12", currency="USD"):
            response = await client.get(url + "/monthly-report", params={"month": month, "currency": currency})
            assert response.status_code == 200
            return response.json()

        async def target(name, amount):
            return await client.put(url + "/budgets/" + categories[name], headers=headers,
                                    json={**period, "amount": amount})

        for name, amount in (("Paychecks", 512_000), ("Rent", 155_000), ("Groceries", 45_000),
                             ("Gas", 12_000), ("Gifts", -8_000)):
            assert (await target(name, amount)).status_code == 204
        assert (await target("Paychecks", -10_000)).status_code == 422
        pool = await client.put(url + "/budget-settings/flex", headers=headers, json={
            "month": "2026-12-01", "currency": "USD", "amount": 125_000,
            "categories": [categories["Groceries"], categories["Gas"]],
        })
        assert pool.status_code == 204
        goal = await client.post(url + "/goals", headers=headers, json={
            "name": "Emergency fund", "currency": "USD", "target": 800_000,
        })
        goal_id = goal.json()["id"]
        path = url + f"/budget-contributions/{goal_id}"

        async def contribute(month, planned=None, contributed=0, repeats=False):
            return await client.put(path, headers=headers, json={
                "month": month, "currency": "USD", "planned": planned, "contributed": contributed, "repeats": repeats,
            })

        assert (await contribute("2026-12", repeats=True)).status_code == 422
        assert (await contribute("2026-12", 42_000, 9_000, True)).status_code == 204
        december = await report()
        targets = {row["name"]: (row["kind"], row["amount"]) for row in december["budgets"]}
        assert targets["Gifts"] == ("expense", -8_000) and targets["Paychecks"] == ("income", 512_000)
        assert december["flex"]["allocated"] == 57_000 and december["flex"]["unallocated"] == 68_000
        assert december["flex"]["spent"] == 0 and december["trend"][-1]["net"] == 0
        assert december["contributions"] == [{
            "goalId": goal_id, "name": "Emergency fund", "planned": 42_000, "contributed": 9_000,
            "override": 42_000, "scheduled": 42_000, "repeats": True,
        }]

        assert (await report("2026-11"))["contributions"][0]["planned"] == 0
        january = (await report("2027-01"))["contributions"][0]
        assert january["planned"] == 42_000 and january["contributed"] == 0
        assert (await contribute("2027-01", contributed=7_500)).status_code == 204
        assert (await report("2027-01"))["contributions"][0]["planned"] == 42_000
        assert (await contribute("2027-02", planned=0)).status_code == 204
        assert (await report("2027-02"))["contributions"][0]["planned"] == 0
        assert (await report("2027-03"))["contributions"][0]["planned"] == 42_000
        assert (await contribute("2027-03", planned=0, repeats=True)).status_code == 204
        assert (await report("2027-04"))["contributions"][0]["planned"] == 0
        assert (await report("2026-12", "CAD"))["contributions"] == []
        assert (await client.get(url + "/goals")).json()[0]["saved"] == 0
        assert (await client.post(url + "/viewers", headers=headers, json={"email": "viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        assert (await report())["contributions"][0]["planned"] == 42_000
        assert (await client.put(path, headers=viewer[1], json={
            **period, "planned": 1, "contributed": 0, "repeats": False,
        })).status_code == 403
        assert (await client.put(f"/api/profiles/{viewer[2]}/budget-contributions/{goal_id}", headers=viewer[1],
                                 json={**period, "planned": 1, "contributed": 0})).status_code == 404


@pytest.mark.asyncio
async def test_receipt_backfill_and_interrupted_upload_cleanup(runtime, photo_storage):
    settings, factory = runtime
    owner = login(runtime, "owner")
    image = receipt_image(receipt_fixture())
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="item", token_ciphertext="demo",
                        institution="Test Bank")
        db.add(item)
        db.flush()
        account = Account(profile_id=owner[2], item_id=item.id, provider_id="account", name="Checking",
                          kind="checking", currency="USD")
        db.add(account)
        db.flush()
        row = Transaction(profile_id=owner[2], item_id=item.id, account_id=account.id, provider_id="transaction",
                          date=date(2026, 11, 4), merchant="Example", description="Example", currency="USD",
                          amount=-1200, pending=False)
        db.add(row)
        db.flush()
        legacy = TransactionPhoto(profile_id=owner[2], transaction_id=row.id, image=image)
        db.add(legacy)
        db.flush()
        transaction_id, photo_id = row.id, legacy.id

    photos = f"/api/profiles/{owner[2]}/transactions/{transaction_id}/photos"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.get(f"{photos}/{photo_id}")).content == image
        assert (await client.post(photos, headers=owner[1], content=receipt_fixture())).status_code == 503

    assert backfill(factory, photo_storage, limit=20) == 1
    assert backfill(factory, photo_storage, limit=20) == 0
    with factory() as db:
        photo = db.get(TransactionPhoto, photo_id)
        key = photo.object_key
        assert photo.image is None
    assert photo_storage.read(key) == image
    assert clean_receipt_objects(factory, photo_storage, key=key) == 0

    failing_storage = MemoryReceiptStorage()
    failing_storage.fail_writes = True
    async with api_client(create_app(settings, factory=factory, receipt_storage=failing_storage), settings.origin) as client:
        use_identity(client, owner)
        response = await client.post(photos, headers=owner[1], content=receipt_fixture())
        assert response.status_code == 503
        assert response.json()["detail"] == "Receipt storage is temporarily unavailable"
    orphan_key, = failing_storage.objects
    assert clean_receipt_objects(factory, failing_storage) == 0
    with factory.begin() as db:
        assert list(db.scalars(select(TransactionPhoto.id))) == [photo_id]
        db.get(ReceiptObject, orphan_key).created_at = now() - timedelta(hours=2)
    failing_storage.fail_deletes = True
    assert clean_receipt_objects(factory, failing_storage) == 0
    failing_storage.fail_deletes = False
    assert clean_receipt_objects(factory, failing_storage) == 1
    assert not failing_storage.objects

    async with api_client(create_app(settings, factory=factory, receipt_storage=photo_storage), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.get(f"{photos}/{photo_id}")).content == image
    with factory.begin() as db:
        db.get(ReceiptObject, key).created_at = now() - timedelta(hours=2)
        db.delete(db.get(Transaction, transaction_id))
    assert clean_receipt_objects(factory, photo_storage) == 1
    with pytest.raises(ReceiptStorageError):
        photo_storage.read(key)


@pytest.mark.asyncio
@pytest.mark.parametrize("public", [False, True])
async def test_signed_oidc_callback_with_pkce_and_state(runtime, public):
    import base64
    import hashlib
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from daymark.db import AccountEmail

    settings, factory = runtime
    internal_origin = "https://daymark.internal.test"
    public_origin = "https://daymark.example.test"
    settings = settings.model_copy(update={
        "origin": internal_origin, "public_origin": public_origin,
        "oidc_recovery_path": "/if/flow/daymark-recovery/",
        "broker_url": SecretStr("redis://127.0.0.1:6379/0"),
    })
    browser_origin = public_origin if public else internal_origin
    issuer = settings.oidc_issuer.rstrip("/")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    auth_params = {}
    oauth = create_oauth(settings)

    def authentik_fixture(request):
        if request.url.path.endswith("/openid-configuration"):
            return httpx.Response(200, json={"issuer": settings.oidc_issuer,
                "authorization_endpoint": issuer + "/authorize", "token_endpoint": issuer + "/token",
                "jwks_uri": issuer + "/jwks", "id_token_signing_alg_values_supported": ["RS256"]})
        if request.url.path.endswith("/jwks"):
            jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
            return httpx.Response(200, json={"keys": [{**jwk, "kid": "test", "alg": "RS256"}]})
        assert request.url.path.endswith("/token")
        parameters = parse_qs(request.content.decode())
        assert parameters["code"] == ["test-auth-code"]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(parameters["code_verifier"][0].encode()).digest())
        assert challenge.decode().rstrip("=") == auth_params["code_challenge"][0]
        token = jwt.encode({"iss": settings.oidc_issuer, "aud": settings.oidc_client_id, "sub": "signed-user",
            "nonce": auth_params["nonce"][0], "email": "signed@example.test", "email_verified": True, "daymark_admin": True,
            "iat": now(), "exp": now() + timedelta(minutes=3)}, key, algorithm="RS256", headers={"kid": "test"})
        return httpx.Response(200, json={"access_token": "synthetic-test-value", "token_type": "Bearer", "id_token": token})

    oauth.client_kwargs["transport"] = httpx.MockTransport(authentik_fixture)
    async with api_client(create_app(settings, factory=factory, oauth=oauth), browser_origin) as client:
        options = await client.get("/api/auth/options")
        assert options.json() == {"local": False, "sso": True, "passwordRecoveryUrl": "https://auth.example.test/if/flow/daymark-recovery/"}
        redirect = await client.get("/api/auth/login", headers={"X-Forwarded-Host": "unexpected.test"})
        assert redirect.status_code == 302
        auth_params.update(parse_qs(urlsplit(redirect.headers["location"]).query))
        assert auth_params["code_challenge_method"] == ["S256"]
        assert auth_params["redirect_uri"] == [browser_origin + "/api/auth/callback"]
        invalid = await client.get("/api/auth/callback", params={"code": "test-auth-code", "state": "wrong"})
        assert invalid.status_code == 401
        response = await client.get("/api/auth/callback", params={"code": "test-auth-code", "state": auth_params["state"][0]})
        assert response.status_code == 303
        assert "httponly" in response.headers["set-cookie"].lower()
        session = (await client.get("/api/session")).json()
        assert len(session["profiles"]) == 1 and session["profiles"][0]["owner"] is True
        assert session["admin"] is True
        replay = await client.get("/api/auth/callback", params={"code": "test-auth-code", "state": auth_params["state"][0]})
        assert replay.status_code == 401
        with factory() as db:
            assert [(email.recipient, email.welcome) for email in db.scalars(select(AccountEmail))] == [
                ("signed@example.test", True),
            ]
        headers = {"X-Daymark-CSRF": session["csrfToken"]}
        other_origin = internal_origin if public else public_origin
        denied = await client.post("/api/logout", headers={**headers, "Origin": other_origin})
        assert denied.status_code == 403
        assert (await client.post("/api/logout", headers={**headers, "Origin": browser_origin})).status_code == 204


@pytest.mark.asyncio
async def test_reconnect_keeps_existing_item_accounts_and_cursor(runtime):
    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    finished = False
    restored = False
    syncs = 0

    def provider(request):
        nonlocal syncs
        data = json.loads(request.content)
        match request.url.path:
            case "/link/token/create":
                assert data["access_token"] == "sandbox-fixture-access"
                assert "products" not in data and "transactions" not in data
                result = {"link_token": "fixture-update-link", "hosted_link_url": "https://secure.plaid.com/hl/test",
                          "expiration": (now() + timedelta(minutes=30)).isoformat()}
            case "/link/token/get":
                result = {"link_sessions": [{"finished_at": now().isoformat(), "results": {}}] if finished else []}
            case "/item/get":
                result = {"item": {"item_id": "reconnect-test", "error": None if restored else {"error_code": "ITEM_LOGIN_REQUIRED"}}}
            case "/accounts/get":
                result = {"accounts": [{"account_id": "existing", "type": "depository", "name": "Checking",
                                        "balances": {"current": 40, "iso_currency_code": "USD"}}]}
            case "/transactions/sync":
                syncs += 1
                assert data["cursor"] == "existing-cursor"
                result = {"added": [], "modified": [], "removed": [], "has_more": False, "next_cursor": "next-cursor"}
            case _:
                raise AssertionError(f"Unexpected Plaid request {request.url.path}")
        return httpx.Response(200, json=result)

    plaid = Plaid(settings, transport=httpx.MockTransport(provider))
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="reconnect-test",
                        token_ciphertext=plaid.seal("sandbox-fixture-access"), institution="Sandbox Bank",
                        status="reconnect", cursor="existing-cursor", categories_backfilled=True, error_code="ITEM_LOGIN_REQUIRED")
        db.add(item)
        db.flush()
        account = Account(profile_id=owner[2], item_id=item.id, provider_id="existing", name="Checking",
                          kind="checking", currency="USD", balance=4000)
        db.add(account)
        db.flush()
        item_id, account_id, ciphertext = item.id, account.id, item.token_ciphertext
    url = "/api/profiles/" + owner[2]
    async with api_client(create_app(settings, factory=factory, plaid=plaid), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.post(url + "/viewers", headers=owner[1], json={"email": "viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        body = {"reconnect_item_id": item_id}
        assert (await client.post(url + "/links", headers=viewer[1], json=body)).status_code == 403
        assert (await client.post("/api/profiles/" + viewer[2] + "/links", headers=viewer[1], json=body)).status_code == 404
        use_identity(client, owner)
        launch = await client.post(url + "/links", headers=owner[1], json=body)
        assert launch.status_code == 201
        finish = url + "/links/" + launch.json()["id"] + "/complete"
        assert (await client.post(finish, headers=owner[1])).json() == {"state": "pending"}
        finished = True
        assert (await client.post(finish, headers=owner[1])).json() == {"state": "closed"}
        assert syncs == 0
        restored = True
        assert (await client.post(finish, headers=owner[1])).json() == {"state": "reconnected"}
        assert (await client.post(finish, headers=owner[1])).json() == {"state": "reconnected"}
        assert syncs == 1
        with factory() as db:
            item = db.scalars(select(BankItem)).one()
            assert (item.id, item.cursor, item.token_ciphertext, item.status) == (item_id, "next-cursor", ciphertext, "ready")
            assert db.scalars(select(Account)).one().id == account_id


@pytest.mark.asyncio
async def test_monarch_preview_commit_replay_and_history(runtime):
    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="csv-item",
                        token_ciphertext="fixture-placeholder", institution="Sandbox Bank", status="ready")
        db.add(item)
        db.flush()
        account = Account(profile_id=owner[2], item_id=item.id, provider_id="bank-checking", name="Checking",
                          kind="checking", currency="USD", balance=4000)
        db.add(account)
        db.flush()
        db.add(Transaction(profile_id=owner[2], account_id=account.id, item_id=item.id, provider_id="bank-charge",
                           date=date(2025, 5, 1), amount=-500, currency="USD", merchant="Cafe",
                           description="Bank statement", pending=False))
        account_id = account.id
    url = "/api/profiles/" + owner[2]
    route = url + "/imports/monarch/"
    transactions = {
        "kind": "transactions",
        "csv": '\ufeffDate,Account,Merchant,Original Statement,Category,Amount,Notes,Tags,Id\r\n'
               '2025-05-01,Checking,Cafe,CAFE 1,Coffee Shops,-5.00,existing,food,coffee-1\r\n'
               '2025-05-01,Checking,Cafe,CAFE 2,Coffee Shops,-5.00,separate,food,coffee-2\r\n'
               '2024-01-01,Checking,Market,Store #20,Groceries,-12.50,"line one\nline two",food,grocery-1\r\n'
               '2024-01-01,Checking,Market,Store #20,Groceries,-12.50,"line one\nline two",food,grocery-1\r\n'
               '2024-01-02,Checking,Transit,CITY,Transport,-2.25,,,\r\n'
               '2024-01-02,Checking,Transit,CITY,Transport,-2.25,,,\r\n'
               '2024-02-30,Checking,Invalid,,Other,-0.25,,,bad-date\r\n',
        "accounts": {"Checking": account_id},
    }
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.post(url + "/viewers", headers=owner[1], json={"email": "viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        assert (await client.post(route + "preview", headers=viewer[1], json=transactions)).status_code == 403
        use_identity(client, owner)
        assert (await client.post(route + "preview", json=transactions)).status_code == 403
        unmapped = (await client.post(route + "preview", headers=owner[1], json={**transactions, "accounts": {}})).json()
        assert unmapped["accounts"] == ["Checking"] and unmapped["counts"]["unmapped"] == 6
        preview = (await client.post(route + "preview", headers=owner[1], json=transactions)).json()
        assert preview["counts"] == {"ready": 3, "possible": 2, "duplicate": 1, "conflict": 0, "invalid": 1, "unmapped": 0}
        assert len((await client.get(url + "/snapshot")).json()["transactions"]) == 1
        selected = {**transactions, "preview_token": preview["previewToken"], "include_possible": [3]}
        changed = {**selected, "csv": selected["csv"].replace("grocery-1", "grocery-2")}
        assert (await client.post(route + "commit", headers=owner[1], json=changed)).status_code == 409
        assert (await client.post(route + "commit", headers=owner[1], json=selected)).json() == {"imported": 4, "skipped": 3}
        assert (await client.post(route + "commit", headers=owner[1], json=selected)).status_code == 409
        replay = (await client.post(route + "preview", headers=owner[1], json=transactions)).json()
        assert replay["counts"]["ready"] == 0 and replay["counts"]["duplicate"] == 5
        split_file = {**transactions, "csv": "Date,Account,Merchant,Amount\n2024-01-02,Checking,Transit,-2.25\n"}
        overlap = (await client.post(route + "preview", headers=owner[1], json=split_file)).json()["rows"][0]
        assert overlap["status"] == "possible" and [match["source"] for match in overlap["matches"]] == ["monarch", "monarch"]
        results = (await client.get(url + "/transactions", params={"month": "2024-01", "limit": 2})).json()
        assert [row["merchant"] for row in results["rows"]] == ["Transit", "Transit"]
        older = (await client.get(url + "/transactions", params={"month": "2024-01", "after": results["nextAfter"]})).json()
        assert older["rows"][0]["monarchDetails"]["notes"] == "line one\nline two"
        assert older["rows"][0]["tags"] == ["food"]
        assert older["rows"][0]["categorySource"] == "manual"
        assert (await client.get(url + "/transactions", params={"query": "Store #20"})).json()["rows"][0]["merchant"] == "Market"

        ofx = {"kind": "transactions", "format": "ofx", "accounts": {"": account_id}, "csv": """
OFXHEADER:100
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS>
<CURDEF>USD
<BANKTRANLIST><STMTTRN>
<DTPOSTED>20240103150000.000[-5:EST]
<TRNAMT>-9.99
<FITID>fixture-reference
<NAME>Book &amp; Supply
</STMTTRN></BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""}
        parsed = (await client.post(route + "preview", headers=owner[1], json=ofx)).json()
        assert parsed["counts"]["ready"] == 1 and parsed["rows"][0]["merchant"] == "Book & Supply"
        assert (await client.post(route + "commit", headers=owner[1],
                                  json={**ofx, "preview_token": parsed["previewToken"]})).json()["imported"] == 1
        assert (await client.post(route + "preview", headers=owner[1], json=ofx)).json()["counts"]["duplicate"] == 1

        balances = {"kind": "balances", "accounts": {"": account_id}, "csv":
                    'Date,Balance\n2024-01-01,"1,020.45"\n2024-01-01,"1,020.45"\n2024-01-02,20\n2024-01-02,30\n'}
        preview = (await client.post(route + "preview", headers=owner[1], json=balances)).json()
        assert [row["status"] for row in preview["rows"]] == ["ready", "duplicate", "conflict", "conflict"]
        assert (await client.post(route + "commit", headers=owner[1], json={
            **balances, "preview_token": preview["previewToken"]})).json() == {"imported": 1, "skipped": 3}
        revision = {**balances, "csv": "Date,Balance\n2024-01-01,999\n"}
        preview = (await client.post(route + "preview", headers=owner[1], json=revision)).json()
        assert (preview["rows"][0]["status"], preview["rows"][0]["existingBalance"]) == ("conflict", 102045)
        use_identity(client, viewer)
        history = url + f"/accounts/{account_id}/balance-history"
        assert (await client.get(history)).json()["rows"] == [
            {"date": "2024-01-01", "balance": 102045, "currency": "USD", "source": "monarch"}]
        assert (await client.get("/api/profiles/" + viewer[2] + f"/accounts/{account_id}/balance-history")).status_code == 404
        assert "monarchDetails" not in (await client.get(url + "/transactions", params={"query": "Store #20"})).json()["rows"][0]


@pytest.mark.asyncio
async def test_recurring_review_splits_planning_goals_and_reports(runtime):
    from daymark.db import BalanceSnapshot
    from daymark.recurring import occurrences

    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    url = "/api/profiles/" + owner[2]
    today = now().date()
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], provider_id="workflows-fixture", environment="sandbox",
                        institution="Example", token_ciphertext="fixture", categories_backfilled=True)
        db.add(item)
        db.flush()
        account = Account(profile_id=owner[2], item_id=item.id, provider_id="checking",
                          name="Checking", kind="checking", currency="USD", balance=25_000)
        db.add(account)
        db.flush()
        account_id = account.id
        categories = {row.name: row.id for row in db.scalars(select(Category).where(Category.profile_id == owner[2]))}

        def add(key, merchant, day, amount, category_id=None):
            row = Transaction(profile_id=owner[2], account_id=account_id, item_id=item.id, provider_id=key,
                              merchant=merchant, description=merchant, date=day, amount=amount, currency="USD",
                              category_id=category_id, pending=False)
            db.add(row)
            db.flush()
            return row.id

        purchase = add("purchase", "Market", date(2025, 10, 5), -6000)
        add("prior", "Food Store", date(2025, 9, 15), -3000, categories["Groceries"])
        other = add("other", "Station", date(2025, 10, 10), -5500)
        for index, days in enumerate((23, 16, 9)):
            add(f"subscription-{index}", "Example Subscription", today - timedelta(days=days), -1600, categories["Miscellaneous"])
        # A qualifying last charge is two days old, putting the next event in the future.
        add("subscription-3", "Example Subscription", today - timedelta(days=2), -1600, categories["Miscellaneous"])
        for days, value in ((2, 24000), (1, 25000)):
            db.add(BalanceSnapshot(profile_id=owner[2], account_id=account_id, date=today - timedelta(days=days),
                                   balance=value, currency="USD", source="plaid"))
    assert occurrences(date(2025, 1, 31), "monthly", date(2025, 2, 1), date(2025, 4, 1)) == [
        date(2025, 2, 28), date(2025, 3, 31)]
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        headers = owner[1]
        assert (await client.post(url + "/viewers", headers=headers, json={"email": "viewer@example.test"})).status_code == 201
        recurring_url = url + "/recurring"
        detected = (await client.get(recurring_url)).json()["suggestions"]
        assert len(detected) == 1 and detected[0]["cadence"] == "weekly"
        assert (await client.post(recurring_url + "/detect", headers=headers,
                                  json={"detection_key": detected[0]["detection_key"], "accept": True})).status_code == 204
        recurring = (await client.get(recurring_url)).json()
        assert recurring["events"][0]["amount"] == -1600 and recurring["suggestions"] == []
        assert recurring["series"][0]["annual_amount"] == -83_200
        assert recurring["forecast"][0]["starting"] == 25_000
        assert recurring["forecast"][0]["ending"] == 18_600
        prior = today - timedelta(days=1)
        with factory.begin() as db:
            transaction = db.get(Transaction, purchase)
            transaction.date = prior
            transaction.amount = -6500
        event_body = {"name": "Market", "amount": -6000, "currency": "USD", "cadence": "monthly",
                      "anchor": prior.isoformat()}
        result = await client.post(recurring_url, headers=headers, json=event_body)
        assert result.status_code == 201
        event_id = result.json()["id"]
        events = (await client.get(recurring_url, params={"start": prior.isoformat()})).json()["events"]
        match = next(row for row in events if row["id"] == event_id and row["date"] == prior.isoformat())
        assert match["payment_status"] == "paid"
        assert match["payment"] == {"id": purchase, "date": prior.isoformat(), "amount": -6500, "price_changed": True}
        notices = (await client.get(url + "/notifications")).json()
        assert any(row["type"] == "price" and row["title"] == "Market" for row in notices["items"])
        assert not notices["alerts"] and not notices["emailAvailable"]
        assert (await client.put(url + "/notifications", headers=headers,
                                 json={"digest": True, "alerts": False})).status_code == 409
        assert (await client.delete(recurring_url + "/" + event_id, headers=headers)).status_code == 204
        with factory.begin() as db:
            transaction = db.get(Transaction, purchase)
            transaction.date = date(2025, 10, 5)
            transaction.amount = -6000
        overview = (await client.get(url + "/overview-insights")).json()
        assert len(overview["history"]["USD"]) == 2 and overview["review"]["count"] == 2
        review_url = url + "/review"
        reviewed = (await client.patch(review_url, headers=headers, json={"ids": [purchase], "merchant": "Neighborhood Market",
                                           "tags": ["Errands", "errands"], "review_status": "reviewed"})).json()["rows"][0]
        assert reviewed["merchant"] == "Neighborhood Market" and reviewed["tags"] == ["Errands"]
        assert (await client.get(review_url)).json()["count"] == 1
        divide_url = url + "/transactions/" + purchase + "/splits"
        parts = [{"category_id": categories["Groceries"], "amount": -4000},
                 {"category_id": categories["Miscellaneous"], "amount": -2000}]
        assert (await client.put(divide_url, headers=headers, json={"parts": parts[:1]})).status_code == 422
        assert (await client.put(divide_url, headers=headers, json={"parts": parts})).status_code == 200
        assert (await client.put(divide_url, headers=headers, json={"parts": parts[::-1]})).status_code == 200
        period = {"start": "2025-10-01", "end": "2025-10-31", "currency": "USD",
                  "category_id": categories["Groceries"], "group": "category"}
        report = (await client.post(url + "/reports/query", headers=headers, json=period)).json()
        assert report["current"]["spending"] == 4000 and report["previous"]["spending"] == 3000
        assert (await client.get(url + "/transactions", params={"posted_only": True,
                "start": period["start"], "end": period["end"], "category": categories["Groceries"]})).json()["rows"][0]["id"] == purchase
        assert (await client.post(url + "/saved-reports", headers=headers,
                                  json={"name": "Groceries", "filters": period})).status_code == 201
        assert (await client.get(url + "/saved-reports")).json()[0]["filters"] == {
            **period, "account_id": None, "merchant": "", "tag": ""}
        chart_period = {**period, "category_id": None, "group": "category_group"}
        result = (await client.post(url + "/reports/query", headers=headers, json=chart_period)).json()
        assert result["current"] == {"income": 0, "spending": 11500, "net": -11500}
        assert {group["key"]: group["spending"] for group in result["trend"][0]["groups"]} == {
            categories["Food & Dining"]: 4000, categories["Other"]: 2000, None: 5500,
        }
        tags = {**chart_period, "group": "tag", "tag": "ERRANDS"}
        result = (await client.post(url + "/reports/query", headers=headers, json=tags)).json()
        assert result["rows"] == [{"key": "errands", "income": 0, "spending": 6000, "net": -6000}]
        response = await client.get(url + "/transactions", params={"primary_tag": "errands", "tag": "ERRANDS"})
        assert [row["id"] for row in response.json()["rows"]] == [purchase]
        params = {key: period[key] for key in ("start", "end", "currency")}
        for category, ids in ((categories["Food & Dining"], [purchase]), ("uncategorized", [other])):
            response = await client.get(url + "/transactions", params={**params, "flow": "spending", "category": category})
            assert [row["id"] for row in response.json()["rows"]] == ids
        assert (await client.get(url + "/transactions", params={**params, "flow": "income"})).json()["rows"] == []
        presentation = {"mode": "spending", "chart": "treemap", "bars": "stacked"}
        saved_chart = await client.post(url + "/saved-reports", headers=headers, json={
            "name": "October chart", "filters": chart_period, "presentation": presentation,
        })
        assert saved_chart.status_code == 201
        saved_views = (await client.get(url + "/saved-reports")).json()
        assert next(view for view in saved_views if view["id"] == saved_chart.json()["id"])["presentation"] == presentation
        rule = (await client.post(url + "/rules", headers=headers, json={"match": "any", "account_id": account_id,
                            "minimum": 5000, "maximum": 5500, "category_id": categories["Gas"], "flag_review": True})).json()
        preview = (await client.get(url + "/rules/" + rule["id"] + "/preview")).json()
        assert preview["count"] == 1 and preview["rows"][0]["id"] == other
        apply_url = url + "/rules/" + rule["id"] + "/apply"
        assert (await client.post(apply_url, headers=headers, json={"preview": preview["preview"]})).json() == {"changed": 1}
        assert (await client.post(apply_url, headers=headers, json={"preview": preview["preview"]})).status_code == 409
        rollover = url + "/budget-settings/" + categories["Groceries"] + "/rollover"
        assert (await client.put(rollover, headers=headers,
                                 json={"currency": "USD", "start": "2025-09-01", "target": 120000, "interval": 12})).status_code == 204
        assert (await client.put(url + "/budget-settings/flex", headers=headers, json={
            "currency": "USD", "month": "2025-10-01", "amount": 8000, "categories": [categories["Gas"]]})).status_code == 204
        month = (await client.get(url + "/monthly-report", params={"month": "2025-10", "currency": "USD"})).json()
        assert month["rollovers"][categories["Groceries"]]["carried"] == 7000
        assert month["rollovers"][categories["Groceries"]]["reserve"] == 10000
        assert month["flex"]["spent"] == 5500
        goal = {"name": "Emergency reserve", "currency": "USD", "target": 100_000, "allocations": {account_id: 10_000}}
        assert (await client.post(url + "/goals", headers=headers, json=goal)).json()["saved"] == 10000
        assert (await client.post(url + "/goals", headers=headers,
                                  json={**goal, "allocations": {account_id: 16000}})).status_code == 409
        use_identity(client, viewer)
        assert (await client.get(review_url)).status_code == 403
        assert (await client.get(url + "/overview-insights")).json()["review"] is None
        assert (await client.post(url + "/goals", headers=viewer[1], json=goal)).status_code == 403


@pytest.mark.asyncio
async def test_ibkr_sync_imports_two_accounts_without_exposing_token(runtime, monkeypatch):
    from xml.etree import ElementTree

    from daymark import ibkr, portfolio

    settings, factory = runtime
    owner, viewer = [login(runtime, name) for name in ("owner", "viewer")]
    profile = f"/api/profiles/{owner[2]}"
    day = date(2026, 11, 5)
    monkeypatch.setattr(portfolio, "now", lambda: datetime.combine(day, time.min, tzinfo=timezone.utc))
    token = "676767676767676767676767"
    query = "123456"
    account_report = ElementTree.fromstring("""
        <FlexQueryResponse><FlexStatements>
          <FlexStatement accountId="U100001"><EquitySummaryInBase>
            <EquitySummaryByReportDateInBase acctAlias="Individual" currency="USD" reportDate="20261105" total="4500.17"/>
            <EquitySummaryByReportDateInBase acctAlias="Individual" currency="USD" reportDate="20261104" total="4430"/>
          </EquitySummaryInBase>
            <OpenPositions>
              <OpenPosition symbol="EXAMPLE" conid="10" currency="USD" levelOfDetail="SUMMARY"
                position="1.250001" markPrice="12.00" positionValue="15.00" costBasisMoney="10.00" fifoPnlUnrealized="5.00"/>
              <OpenPosition symbol="EXAMPLE" conid="10" currency="USD" levelOfDetail="LOT" position="1.250001"/>
            </OpenPositions>
            <Trades>
              <Trade symbol="EXAMPLE" currency="USD" tradeID="15" buySell="SELL" levelOfDetail="EXECUTION"
                tradeDate="20261105" quantity="-2" tradePrice="10.00" netCash="19.00" fifoPnlRealized="4.00"/>
              <Lot symbol="EXAMPLE" currency="USD" levelOfDetail="CLOSED_LOT" tradeDate="20261105" quantity="-1"
                openDateTime="2026-03-02, 10:15:00" holdingPeriodDateTime="20260115;101500" fifoPnlRealized="1.00"/>
              <Lot symbol="EXAMPLE" currency="USD" levelOfDetail="CLOSED_LOT" tradeDate="20261105" quantity="1"
                openDateTime="20250110;093000" holdingPeriodDateTime="" fifoPnlRealized="3.00"/>
              <Order symbol="EXAMPLE" currency="USD" buySell="SELL" quantity="-2"/>
              <Trade symbol="EXAMPLE" currency="USD" levelOfDetail="SYMBOL_SUMMARY"/>
            </Trades>
          </FlexStatement>
          <FlexStatement accountId="U100002"><EquitySummaryInBase>
            <EquitySummaryByReportDateInBase acctAlias="Research" currency="EUR" reportDate="2026-11-05" total="103.78"/>
          </EquitySummaryInBase>
            <OpenPositions/>
            <Trades>
              <Trade symbol="SAMPLE" currency="EUR" tradeID="15" buySell="BUY" levelOfDetail="EXECUTION"
                tradeDate="2026-11-05" quantity="2" tradePrice="10.00" netCash="-21.00"/>
            </Trades>
          </FlexStatement>
        </FlexStatements></FlexQueryResponse>
    """)
    requests = []

    def upstream(path, credential, source):
        requests.append((path, credential, source))
        if path == "SendRequest":
            if credential != token:
                return ElementTree.fromstring("<FlexStatementResponse><ErrorCode>1015</ErrorCode></FlexStatementResponse>")
            return ElementTree.fromstring("""<FlexStatementResponse><Status>Success</Status><ReferenceCode>15</ReferenceCode>
                <url>https://example.invalid/untrusted</url></FlexStatementResponse>""")
        if len(requests) == 2:
            return ElementTree.fromstring("<FlexStatementResponse><ErrorCode>1019</ErrorCode></FlexStatementResponse>")
        return account_report

    monkeypatch.setattr(ibkr, "read_xml", upstream)
    monkeypatch.setattr(ibkr, "sleep", lambda _: None)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.post(profile + "/viewers", headers=owner[1], json={"email": "viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        endpoint = profile + "/connections/ibkr"
        body = {"query": query, "token": token}
        assert (await client.put(endpoint, headers=viewer[1], json=body)).status_code == 403
        use_identity(client, owner)
        response = await client.put(endpoint, headers=owner[1], json=body)
        assert response.status_code == 202
        assert token not in response.text and query not in response.text
        assert requests == [("SendRequest", token, query), ("GetStatement", token, "15"), ("GetStatement", token, "15")]
        snapshot = (await client.get(profile + "/snapshot")).json()
        assert {row["name"]: (row["balance"], row["currency"], row["kind"]) for row in snapshot["accounts"]} == {
            "Individual": (450017, "USD", "investment"), "Research": (10378, "EUR", "investment")}
        connection = snapshot["connections"][0]
        assert connection["status"] == "ready" and connection["sourceUpdatedAt"].startswith(day.isoformat())
        endpoints = {row["name"]: profile + f"/accounts/{row['id']}/investments" for row in snapshot["accounts"]
                     if row["hasInvestmentFeed"]}
        detail = (await client.get(endpoints["Individual"])).json()
        assert detail["holdingsDate"] == detail["tradesThrough"] == day.isoformat()
        assert detail["holdings"] == [{
            "id": "10:USD:", "symbol": "EXAMPLE", "description": "", "currency": "USD", "quantity": "1.250001",
            "quote": "12.00", "marketValue": "15.00", "costBasis": "10.00", "unrealizedPnl": "5.00",
        }]
        assert [(trade["symbol"], trade["realizedPnl"]) for trade in detail["trades"]] == [("EXAMPLE", "4.00")]
        # Closed lots say when the shares were bought. A wash sale's holding period date wins over the open date.
        lots = [{"opened": "2025-01-10", "quantity": "1", "realizedPnl": "3.00"},
                {"opened": "2026-01-15", "quantity": "1", "realizedPnl": "1.00"}]
        assert detail["trades"][0]["lots"] == lots
        research = (await client.get(endpoints["Research"])).json()
        assert research["holdings"] == [] and "lots" not in research["trades"][0]
        assert [(trade["symbol"], trade["currency"]) for trade in research["trades"]] == [("SAMPLE", "EUR")]
        assert (await client.get(endpoints["Research"], params={"offset": 1})).json()["trades"] == []
        portfolio_url = profile + "/investments"
        combined = (await client.get(portfolio_url)).json()
        assert {row["name"] for row in combined["accounts"]} == {"Individual", "Research"}
        assert combined["tradeCount"] == 2
        assert combined["realized"] == {"USD": "4.00"}
        assert combined["unrealized"] == {"USD": "5.00"}
        assert {entry["currency"]: entry["balance"] for entry in combined["balances"]} == {"USD": 450017, "EUR": 10378}
        assert combined["holdings"][0]["accountName"] == "Individual"
        research_id = next(row["id"] for row in combined["accounts"] if row["name"] == "Research")
        single = (await client.get(portfolio_url, params={"account": research_id})).json()
        assert single["holdings"] == [] and single["tradeCount"] == 1 and set(single["history"]) == {"EUR"}
        assert (await client.get(portfolio_url, params={"account": "missing"})).status_code == 404
        company_params = {"symbol": "EXAMPLE", "currency": "USD"}
        assert (await client.get(portfolio_url + "/company", params=company_params)).json() == {
            "status": "unconfigured", "profile": None,
        }
        use_identity(client, viewer)
        assert (await client.get(endpoints["Individual"])).status_code == 403
        assert (await client.get(portfolio_url)).status_code == 403
        assert (await client.get(portfolio_url + "/company", params=company_params)).status_code == 403
        use_identity(client, owner)
        assert (await client.post(profile + "/sync", headers=owner[1])).json() == {"queued": 1}
        assert (await client.get(endpoints["Individual"])).json() == detail
        statement = account_report.find("./FlexStatements/FlexStatement")
        statement.remove(statement.find("OpenPositions"))
        statement.find("./Trades/Trade").set("tradePrice", "unknown")
        assert (await client.post(profile + "/sync", headers=owner[1])).json() == {"queued": 1}
        assert (await client.get(endpoints["Individual"])).json() == {**detail, "reportIssue": "trades"}
        statement.find("./Trades/Trade").set("tradePrice", "11.00")
        # A later report without Closed Lots keeps the purchase dates already read.
        for row in statement.findall("./Trades/Lot"):
            statement.find("Trades").remove(row)
        ElementTree.SubElement(statement, "OpenPositions")
        assert (await client.post(profile + "/sync", headers=owner[1])).json() == {"queued": 1}
        updated = (await client.get(endpoints["Individual"])).json()
        assert updated["holdings"] == [] and updated["reportIssue"] is None
        assert [(trade["id"], trade["price"], trade["lots"]) for trade in updated["trades"]] == [("15", "11.00", lots)]
        with factory() as db:
            item = db.get(BankItem, connection["id"])
            assert token not in item.token_ciphertext
            expected = {("Individual", date(2026, 11, 4)), ("Individual", day), ("Research", day)}
            assert set(db.execute(select(Account.name, BalanceSnapshot.date)
                                  .join(BalanceSnapshot, BalanceSnapshot.account_id == Account.id))) == expected
        invalid = await client.put(endpoint, headers=owner[1], json={"query": query, "token": "invalid-credential"})
        assert invalid.status_code == 422 and "invalid-credential" not in invalid.text
        assert (await client.put(endpoint, headers=owner[1], json={"query": query, "token": "77"})).status_code == 202
        snapshot = (await client.get(profile + "/snapshot")).json()
        assert len(snapshot["accounts"]) == 2
        assert snapshot["connections"][0]["status"] == "reconnect"


@pytest.mark.asyncio
async def test_overview_combines_native_currencies_at_dated_reference_rates(runtime, monkeypatch):
    from decimal import Decimal

    from daymark import overview
    from daymark.fx import ReferenceRates

    settings, factory = runtime
    owner = login(runtime, "owner")
    today = now().date()
    first, second, third, latest = [today - timedelta(days=offset) for offset in (4, 3, 2, 1)]
    table = ReferenceRates({
        first: {"EUR": Decimal(1), "USD": Decimal("1.10")},
        second: {"EUR": Decimal(1), "USD": Decimal("1.25")},
        latest: {"EUR": Decimal(1), "USD": Decimal("1.40")},
    })
    monkeypatch.setattr(overview, "reference_rates", lambda _: table)
    account_ids = {}
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="ibkr", provider_id="multi-currency", institution="Sample",
                        token_ciphertext="fixture-data")
        db.add(item)
        db.flush()
        for key, kind, currency, snapshots in (
            ("checking", "checking", "USD", [(first, 30000), (third, 40000)]),
            ("card", "credit", "USD", [(first, 6000), (latest, -7000)]),
            ("personal", "investment", "EUR", [(second, 12000), (latest, 12100)]),
            ("research", "investment", "EUR", [(second, 8000)]),
        ):
            account = Account(profile_id=owner[2], item_id=item.id, provider_id=key, name=key,
                              kind=kind, currency=currency, balance=snapshots[-1][1])
            db.add(account)
            db.flush()
            account_ids[key] = account.id
            for day, balance in snapshots:
                db.add(BalanceSnapshot(profile_id=owner[2], account_id=account.id, date=day, balance=balance,
                                       currency=currency, source="ibkr"))

    url = f"/api/profiles/{owner[2]}/overview-insights"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        preferences = await client.put("/api/preferences/currency", headers=owner[1],
                                       json={"currency": "EUR", "enabled": False})
        assert preferences.status_code == 200
        unconverted = (await client.get(url)).json()
        assert unconverted["combined"]["currency"] == "EUR"
        assert unconverted["combined"]["netWorth"] == 53671
        assert unconverted["combined"]["history"][-1]["balance"] == 53671
        preferences = await client.put("/api/preferences/currency", headers=owner[1],
                                       json={"currency": "USD", "enabled": False})
        assert preferences.status_code == 200
        response = await client.get(url)
        assert response.status_code == 200
        data = response.json()
        assert data["combined"] == {
            "currency": "USD", "cash": 68140, "cards": -7000, "netWorth": 75140, "rateDate": latest.isoformat(),
            "accountBalances": {account_ids["checking"]: 40000, account_ids["card"]: -7000,
                                account_ids["personal"]: 16940, account_ids["research"]: 11200},
            "assetSplits": {},
            "history": [
                {"date": second.isoformat(), "balance": 49000},
                {"date": third.isoformat(), "balance": 59000},
                {"date": latest.isoformat(), "balance": 75140},
            ],
        }
        assert data["history"]["EUR"][-1]["balance"] == 20100
        assert data["history"]["USD"][-1]["balance"] == 47000

        monkeypatch.setattr(overview, "reference_rates", lambda _: ReferenceRates({
            today - timedelta(days=8): {"EUR": Decimal(1), "USD": Decimal("1.25")},
        }))
        fallback = (await client.get(url)).json()
        assert fallback["combined"] is None
        assert fallback["history"] == data["history"]


@pytest.mark.asyncio
async def test_overview_splits_physical_holdings_and_vehicles_from_investments(runtime, monkeypatch):
    from decimal import Decimal
    from daymark import fx, overview
    from daymark.db import InvestmentSnapshot

    settings, factory = runtime
    owner = login(runtime, "asset-owner")
    today = now().date()
    rates = fx.ReferenceRates({today: {"EUR": Decimal(1), "USD": Decimal("1.25")}})
    monkeypatch.setattr(overview, "reference_rates", lambda _: rates)
    profile = f"/api/profiles/{owner[2]}"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        account = await client.post(profile + "/accounts/manual", headers=owner[1], json={
            "request_id": str(uuid4()), "name": "Mixed holdings", "kind": "investment", "currency": "USD",
            "opening_date": today.isoformat(), "opening_balance": 40000,
        })
        assert account.status_code == 201, account.text
        account_id = account.json()["id"]
        with factory.begin() as db:
            holdings = [
                {"assetType": "coin", "currency": "EUR", "marketValue": "100.00", "accountValue": {"amount": 12500}},
                {"assetType": "watch", "marketValue": "20"},
                {"assetType": "trading_card", "marketValue": "10"},
                {"assetType": "real_estate", "marketValue": "50"},
                {"assetType": "motorcycle", "marketValue": "30"},
                {"assetType": "rv", "marketValue": "20"},
                {"assetType": "equity", "marketValue": "125"},
            ]
            db.add(InvestmentSnapshot(profile_id=owner[2], account_id=account_id, holdings=[
                {**row, "id": str(uuid4()), "symbol": row["assetType"]} for row in holdings
            ]))
        holding = await client.put(profile + f"/accounts/{account_id}/manual-holdings/{uuid4()}", headers=owner[1],
                                   json={"name": "Artwork", "asset_type": "physical", "quantity": "1", "unit_price": "25"})
        assert holding.status_code == 200, holding.text
        assert holding.json()["assetType"] == "physical"
        data = (await client.get(profile + "/overview-insights")).json()
        assert data["assetSplits"] == {account_id: {"physical": 23000, "vehicles": 5000}}
        assert data["combined"]["assetSplits"] == {account_id: {"physical": 18400, "vehicles": 4000}}
        assert data["combined"]["accountBalances"] == {account_id: 34000}
        assert data["combined"]["netWorth"] == 34000
        assert (await client.put("/api/preferences/currency", headers=owner[1], json={
            "currency": "USD", "enabled": True,
        })).status_code == 200
        same_currency = (await client.get(profile + "/overview-insights")).json()
        assert same_currency["combined"] is None
        assert same_currency["assetSplits"] == data["assetSplits"]


@pytest.mark.asyncio
async def test_mcp_account_search_pagination_and_budget_write_permissions(runtime, photo_storage, caplog):
    settings, factory = runtime
    owner, other = [login(runtime, name) for name in ("mcp-owner", "mcp-other")]
    with factory.begin() as db:
        ids = []
        for identity, name, kind in ((owner, "Everyday Card", "credit"), (owner, "Checking", "checking"),
                                     (other, "Other Card", "credit")):
            item = BankItem(profile_id=identity[2], environment="sandbox", provider_id=name,
                            token_ciphertext="demo", institution="Example Bank")
            db.add(item)
            db.flush()
            account = Account(profile_id=identity[2], item_id=item.id, provider_id=name, name=name,
                              kind=kind, currency="USD", balance=1100, mask="0199")
            db.add(account)
            db.flush()
            ids.append(account.id)
            db.add(Transaction(profile_id=identity[2], item_id=item.id, account_id=account.id, provider_id=name,
                               date=date(2026, 12, 4), merchant="Grocer", description="Groceries",
                               currency="USD", amount=-1000, pending=False, note="Private note",
                               monarch_details={"notes": "Private Monarch note"}))
        card, checking, other_card = ids
        category = db.scalar(select(Category).where(Category.profile_id == owner[2], Category.kind == "expense",
                                                    Category.group.is_(False))).id
        transaction_id = db.scalar(select(Transaction.id).where(Transaction.account_id == card))

    profile = "/api/profiles/" + owner[2]
    budget = {"category_id": category, "body": {"month": "2026-12", "currency": "USD", "amount": 45000}}
    async with api_client(create_app(settings, factory=factory, receipt_storage=photo_storage), settings.origin) as client:
        use_identity(client, owner)
        read = (await client.post(profile + "/mcp-tokens", headers=owner[1], json={"label": "Read"})).json()
        write = (await client.post(profile + "/mcp-tokens", headers=owner[1],
                                   json={"label": "Manage", "access": "read_write"})).json()
        assert read["access"] == "read" and write["access"] == "read_write"
        listed = (await client.get(profile + "/mcp-tokens")).json()
        assert {row["access"] for row in listed} == {"read", "read_write"}
        assert all("token" not in row for row in listed)
        client.cookies.clear()

        async def call(credential, name, arguments):
            response = await request_mcp(client, "tools/call", {"name": name, "arguments": arguments}, credential["token"])
            assert response.status_code == 200
            return response.json()["result"]

        tools = (await request_mcp(client, "tools/list", {}, write["token"])).json()["result"]["tools"]
        tools = {tool["name"]: tool for tool in tools}
        assert tools["set_budget"]["annotations"]["readOnlyHint"] is False
        assert {"category_id", "body"} == set(tools["set_budget"]["inputSchema"]["required"])
        for permission_tool in ("grant_profile_access", "create_api_key", "create_mcp_token", "link_bank"):
            assert permission_tool not in tools
        found = (await call(read, "search_accounts", {"query": "0199", "credit_cards_only": True}))["structuredContent"]["result"]
        assert [row["id"] for row in found] == [card]
        account = await call(read, "get_account", {"account_id": card})
        assert not account["isError"], account
        assert account["structuredContent"]["id"] == card
        assert (await call(read, "get_account", {"account_id": other_card}))["isError"] is True
        legacy = (await call(read, "list_transactions", {"account_id": checking}))["structuredContent"]["result"]
        assert [row["accountId"] for row in legacy] == [checking]
        with caplog.at_level("INFO", logger="httpx"):
            one = (await call(read, "search_transactions", {"account": card, "query": "grocer"}))["structuredContent"]
        assert "grocer" not in caplog.text
        assert [row["accountId"] for row in one["rows"]] == [card]
        assert "monarchDetails" not in one["rows"][0]
        all_first = (await call(read, "search_transactions", {"limit": 1}))["structuredContent"]
        all_next = (await call(read, "search_transactions", {"limit": 1, "after": all_first["nextAfter"]}))["structuredContent"]
        assert {all_first["rows"][0]["accountId"], all_next["rows"][0]["accountId"]} == {card, checking}
        assert not all_next["nextAfter"]
        assert (await call(read, "get_transaction_details", {"transaction_id": transaction_id}))["isError"] is True
        assert (await call(write, "get_transaction_details", {"transaction_id": transaction_id}))["structuredContent"]["note"] == "Private note"
        receipt = await call(write, "attach_receipt_photo", {
            "transaction_id": transaction_id, "file_base64": base64.b64encode(receipt_fixture()).decode(),
        })
        image = await call(write, "get_receipt_photo", {
            "transaction_id": transaction_id, "photo_id": receipt["structuredContent"]["id"],
        })
        assert image["content"][0]["mimeType"] == "image/jpeg"
        assert base64.b64decode(image["content"][0]["data"]).startswith(b"\xff\xd8")

        assert (await call(read, "set_budget", budget))["isError"] is True
        assert (await call(write, "set_budget", {**budget, "profile_id": other[2]}))["isError"] is True
        assert (await call(write, "set_budget", {**budget, "category_id": "../../snapshot"}))["isError"] is True
        assert (await call(write, "set_budget", {**budget, "body": {**budget["body"], "month": "invalid"}}))["isError"] is True
        period = {"month": "2026-12", "currency": "USD"}
        assert (await call(read, "get_budget", period))["structuredContent"]["budgets"] == []
        assert (await call(write, "set_budget", budget))["structuredContent"] == {"ok": True}
        assert (await call(write, "set_budget", budget))["structuredContent"] == {"ok": True}
        assert (await call(read, "get_budget", period))["structuredContent"]["budgets"][0]["amount"] == 45000
        goal = (await call(write, "create_goal", {
            "body": {"name": "Emergency savings", "currency": "USD", "target": 100000, "linked_accounts": [checking]},
        }))["structuredContent"]
        assert (await call(read, "get_goal", {"goal_id": goal["id"]}))["structuredContent"]["linkedAccounts"] == [checking]
        assert (await call(write, "delete_goal", {"goal_id": goal["id"]}))["structuredContent"] == {"ok": True}
        direct = await client.put(profile + "/budgets/" + category, json=budget["body"],
                                  headers={"Authorization": "Bearer " + write["token"], "Daymark-Mcp-Action": "set_budget"})
        assert direct.status_code == 401
        use_identity(client, owner)
        assert (await client.get(profile + "/monthly-report", params=period)).json()["budgets"][0]["amount"] == 45000
        assert (await client.delete(profile + "/mcp-tokens/" + write["id"], headers=owner[1])).status_code == 204
        assert (await request_mcp(client, "tools/list", {}, write["token"])).status_code == 401


@pytest.mark.asyncio
async def test_manual_investment_positions_track_cash_net_worth_and_quote_history(runtime, monkeypatch):
    from decimal import Decimal
    from daymark import manual_accounts, manual_holdings, portfolio

    settings, factory = runtime
    settings = settings.model_copy(update={"finnhub_api_key": settings.plaid_client_id})
    day = now().date() - timedelta(days=3)
    def clock():
        return datetime.combine(day, time(12), tzinfo=timezone.utc)
    for module in (manual_accounts, manual_holdings, portfolio):
        monkeypatch.setattr(module, "now", clock)

    price = Decimal("40")
    def quote():
        return price, int(clock().timestamp()), day
    def lookup(key, query, kind, currency):
        assert currency == "USD"
        return [{"symbol": "XYZ", "name": "Example listing", "kind": kind,
                 "unit": currency, "currency": currency, "exchange": "Test"}]
    monkeypatch.setattr(manual_holdings, "search_symbols", lookup)
    monkeypatch.setattr(manual_holdings, "market_quote", lambda key, symbol: quote())
    monkeypatch.setattr(manual_holdings, "current_quotes", lambda key, symbols: {symbol: quote() for symbol in symbols})
    owner, other = [login(runtime, value) for value in ("manual-stock-owner", "manual-stock-other")]
    base = "/api/profiles/" + owner[2]
    create = {"request_id": str(uuid4()), "name": "Manual brokerage", "kind": "investment",
              "currency": "USD", "opening_date": day.isoformat(), "opening_balance": 50000}

    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        response = await client.post(base + "/accounts/manual", json=create, headers=owner[1])
        assert response.status_code == 201
        account = response.json()
        assert account["isManual"] and account["hasInvestmentFeed"]
        url = base + f"/accounts/{account['id']}/manual-holdings"
        assert (await client.get(url + "/search", params={"query": "XYZ"})).json()[0]["symbol"] == "XYZ"
        assert (await client.get(url)).json()["cashBalance"] == 50000
        day += timedelta(days=1)
        coin_id, share_id = str(uuid4()), str(uuid4())
        coin = {"name": "Gold coins", "quantity": "2", "cost_basis": "220", "unit_price": "130"}
        assert (await client.put(url + "/" + coin_id, json=coin, headers=owner[1])).json()["marketValue"] == "260.00"
        assert (await client.put(url + "/" + coin_id, json=coin, headers=owner[1])).status_code == 200
        listed = {"market_symbol": "XYZ", "asset_type": "equity", "quantity": "1.5", "cost_basis": "50"}
        assert (await client.put(url + "/" + share_id, json=listed, headers=owner[1])).json()["unrealizedPnl"] == "10.00"
        unsupported = await client.put(url + "/" + str(uuid4()), json={
            **listed, "market_symbol": "GCUSD", "asset_type": "commodity",
        }, headers=owner[1])
        assert unsupported.status_code == 422
        duplicate = await client.put(url + "/" + str(uuid4()), json=listed, headers=owner[1])
        assert duplicate.status_code == 409
        assert (await client.get(url)).json()["holdingsValue"] == 32000
        snapshot = (await client.get(base + "/snapshot")).json()
        assert snapshot["accounts"][0]["balance"] == 82000
        assert snapshot["transactions"] == []
        detail = (await client.get(base + "/investments", params={"account": account["id"]})).json()
        assert detail["history"]["USD"][-1] == {"date": day.isoformat(), "balance": 82000}
        assert detail["unrealized"] == {"USD": "50.00"}
        assert detail["realized"] == {}

        day += timedelta(days=1)
        price = Decimal("60")
        manual_holdings.refresh_scheduled_quotes(factory, "fixture")
        details = (await client.get(url)).json()
        assert details["cashBalance"] == 50000 and details["holdingsValue"] == 35000
        assert (await client.post(url + "/refresh", headers=owner[1])).json()["unavailable"] == []
        coin["unit_price"] = "140"
        assert (await client.put(url + "/" + coin_id, json=coin, headers=owner[1])).json()["marketValue"] == "280.00"
        assert (await client.get(url)).json()["holdingsValue"] == 37000
        use_identity(client, other)
        assert (await client.delete(url + "/" + coin_id, headers=other[1])).status_code == 404
        use_identity(client, owner)
        day += timedelta(days=1)
        assert (await client.delete(url + "/" + coin_id, headers=owner[1])).status_code == 204
        combined = (await client.get(base + "/investments")).json()
        assert [point["balance"] for point in combined["history"]["USD"]] == [50000, 82000, 87000, 59000]
        assert [row["symbol"] for row in combined["holdings"]] == ["XYZ"]
        assert (await client.get(base + f"/accounts/{account['id']}/investments")).json()["holdings"][0]["id"] == share_id
        monkeypatch.setattr(manual_holdings, "current_quotes", lambda key, symbols: {})
        assert (await client.post(url + "/refresh", headers=owner[1])).status_code == 502
        assert (await client.get(url)).json()["holdings"][0]["quote"] == "60"


@pytest.mark.asyncio
async def test_manual_investment_retains_usd_positions_with_eur_cash(runtime, monkeypatch):
    from decimal import Decimal
    from daymark import fx, manual_holdings

    settings, factory = runtime
    settings = settings.model_copy(update={"finnhub_api_key": settings.plaid_client_id})
    day = now().date()
    rates = fx.ReferenceRates({day: {"EUR": Decimal("1"), "USD": Decimal("1.25")}})
    monkeypatch.setattr(fx, "reference_rates", lambda today: rates)
    price = Decimal("60")

    def quote():
        return price, 2, day

    monkeypatch.setattr(manual_holdings, "current_quotes", lambda key, symbols: {symbol: quote() for symbol in symbols})
    monkeypatch.setattr(manual_holdings, "market_quote", lambda key, symbol: quote())
    monkeypatch.setattr(manual_holdings, "search_symbols", lambda key, query, kind, currency: [
        {"symbol": "XYZ", "name": "Example listing", "unit": "USD"},
    ])
    owner = login(runtime, "manual-mixed-currency-owner")
    base = "/api/profiles/" + owner[2]
    holding_id = str(uuid4())
    original = {
        "id": holding_id, "symbol": "XYZ", "description": "Example listing", "currency": "USD",
        "assetType": "equity", "pricing": "market", "marketUnit": "USD", "marketTimestamp": 1,
        "quantity": "1", "quote": "50", "marketValue": "50.00", "costBasis": "40.00",
        "unrealizedPnl": "10.00", "valuationDate": day.isoformat(),
    }

    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        account = await client.post(base + "/accounts/manual", headers=owner[1], json={
            "request_id": str(uuid4()), "name": "EUR brokerage", "kind": "investment",
            "currency": "EUR", "opening_date": day.isoformat(), "opening_balance": 10000,
        })
        assert account.status_code == 201
        account_id = account.json()["id"]
        url = base + f"/accounts/{account_id}/manual-holdings"
        with factory.begin() as db:
            row = db.get(Account, account_id)
            booked = manual_holdings.with_account_value(original, fx.CurrencyConversion("EUR", day))
            manual_holdings.save_positions(db, row, None, [booked])

        initial = (await client.get(url)).json()
        assert initial["cashBalance"] == 10000 and initial["holdingsValue"] == 4000
        assert initial["holdings"] == [{
            **original, "accountValue": {"amount": 4000, "currency": "EUR", "rateDate": day.isoformat()},
        }]
        refreshed = await client.post(url + "/refresh", headers=owner[1])
        assert refreshed.status_code == 200
        updated = refreshed.json()
        position = updated["holdings"][0]
        assert updated["cashBalance"] == 10000 and updated["holdingsValue"] == 4800
        assert (position["currency"], position["quote"], position["costBasis"]) == ("USD", "60", "40.00")
        assert position["marketValue"] == "60.00" and position["unrealizedPnl"] == "20.00"

        saved = await client.put(url + "/" + holding_id, json={
            "market_symbol": "XYZ", "asset_type": "equity", "quantity": "2", "cost_basis": "40",
        }, headers=owner[1])
        assert saved.status_code == 200
        assert saved.json()["marketValue"] == "120.00" and saved.json()["currency"] == "USD"
        edited = (await client.get(url)).json()
        assert edited["cashBalance"] == 10000 and edited["holdingsValue"] == 9600
        assert (await client.delete(url + "/" + holding_id, headers=owner[1])).status_code == 204
        assert (await client.get(url)).json()["cashBalance"] == 10000


def test_finnhub_market_lookup_quotes_and_company_profile(monkeypatch):
    from daymark import market_prices

    records = {
        "search": {"result": [
            {"symbol": "EF", "description": "Example fund", "type": "ETP"},
            {"symbol": "XYZ", "description": "Example listing", "type": "Common Stock"},
            {"symbol": "US500", "description": "Index", "type": "Index"},
        ]},
        "quote": {"c": 2100.10, "t": 1785430211},
        "stock/profile2": {"ticker": "XYZ", "currency": "USD", "name": "Example Co",
                           "finnhubIndustry": "Technology", "exchange": "NASDAQ", "country": "US",
                           "ipo": "2010-04-01", "weburl": "https://example.com"},
    }
    calls = []

    def fetch(endpoint, key, **query):
        calls.append((endpoint, query))
        return records[endpoint]

    monkeypatch.setattr(market_prices, "finnhub", fetch)
    assert market_prices.search_symbols("test", "XYZ", "equity", "GBP") == []
    assert market_prices.search_symbols("test", "gold", "commodity", "USD") == []
    assert calls == []
    results = market_prices.search_symbols("test", "XYZ", "equity", "USD")
    assert [row["symbol"] for row in results] == ["XYZ", "EF"]
    assert all(row["currency"] == "USD" for row in results)
    assert calls == [("search", {"q": "XYZ", "exchange": "US"})]
    assert str(market_prices.market_quote("test", "XYZ")[0]) == "2100.1"
    records["quote"] = {"c": 0, "t": 0}
    assert market_prices.market_quote("test", "XYZ") is None
    assert market_prices.company_profile("XYZ", "USD", "test") == {
        "companyName": "Example Co", "industry": "Technology", "exchangeFullName": "NASDAQ",
        "country": "US", "ipoDate": "2010-04-01", "website": "https://example.com",
    }
    records["stock/profile2"]["weburl"] = "https://user@example.com"
    assert "website" not in market_prices.company_profile("XYZ", "USD", "test")
    assert market_prices.company_profile("WRONG", "USD", "test") is None


def test_finnhub_rate_limit_keeps_completed_quotes_and_uses_token_header(monkeypatch):
    from daymark import market_prices

    calls = []

    class Response:
        def __init__(self, status):
            self.status = status

        def read(self, size):
            return b'{"c": 2100.10, "t": 1785430211}'

    class Connection:
        def __init__(self, host, timeout):
            assert host == "finnhub.io"

        def request(self, method, path, headers):
            assert method == "GET" and headers["X-Finnhub-Token"] == "fixture-token"
            calls.append(path)

        def getresponse(self):
            return Response(200 if len(calls) == 1 else 429)

        def close(self):
            pass

    monkeypatch.setattr(market_prices, "HTTPSConnection", Connection)
    assert list(market_prices.current_quotes("fixture-token", {"AAA", "BBB", "CCC"})) == ["AAA"]
    assert calls == ["/api/v1/quote?symbol=AAA", "/api/v1/quote?symbol=BBB"]


def refund_fixture(factory, owner):
    with factory.begin() as db:
        bank = BankItem(profile_id=owner[2], environment="sandbox", provider_id=owner[2], token_ciphertext="fixture",
                        institution="Test card")
        db.add(bank)
        db.flush()
        account = Account(profile_id=owner[2], item_id=bank.id, provider_id="card", name="Test card",
                          kind="credit", currency="USD", balance=0)
        db.add(account)
        db.flush()
        return bank.id, account.id


def refund_row(db, identity, bank_id, account_id, name, amount, day, **flags):
    row = Transaction(profile_id=identity[2], item_id=bank_id, account_id=account_id, provider_id=str(uuid4()),
                      merchant=name, description=flags.pop("description", name), amount=amount, currency="USD",
                      date=day, pending=flags.pop("pending", False), **flags)
    db.add(row)
    db.flush()
    return row.id


@pytest.mark.asyncio
@pytest.mark.parametrize(("expected", "posted", "final"), [(8000, 9500, 9500), (8000, 6500, 6500),
                                                         (3000, 8500, 3000), (5000, 4500, 4500)])
async def test_pending_refund_waits_for_posting_and_keeps_local_id(runtime, expected, posted, final):
    from daymark.ledger import persist_transactions

    settings, factory = runtime
    owner = login(runtime, "pending-purchase")
    bank, card = refund_fixture(factory, owner)
    day = date(2026, 11, 2)
    with factory.begin() as db:
        purchase = refund_row(db, owner, bank, card, "Bookshop", -8000, day, pending=True)
        provider = db.get(Transaction, purchase).provider_id
        credit = refund_row(db, owner, bank, card, "Bookshop refund", final, day + timedelta(days=2))
        transfer = refund_row(db, owner, bank, card, "Transfer", -8000, day, transfer=True, pending=True)
    base = f"/api/profiles/{owner[2]}"
    url = base + "/transactions/" + purchase + "/refund"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        headers = owner[1]
        for key in (transfer, credit):
            invalid = await client.put(base + f"/transactions/{key}/refund", headers=headers, json={"expected": 100})
            assert invalid.status_code == 422
        assert (await client.put(url, headers=headers, json={"expected": 8001})).status_code == 422
        tracking = (await client.put(url, headers=headers, json={"expected": expected})).json()["tracking"]
        assert tracking["remaining"] == expected and not tracking["credits"] and not tracking["candidates"]
        assert (await client.put(url + "/matches/" + credit, headers=headers, json={"action": "link"})).status_code == 404
        group = await client.put(base + "/reimbursements/" + str(uuid4()), headers=headers,
                                 json={"purchases": [purchase], "person_name": "Robin"})
        assert group.status_code == 409
        rows = (await client.get(base + "/transactions")).json()["rows"]
        assert next(row for row in rows if row["id"] == purchase)["refund"]["status"] == "due"
        entry = {"account_id": "card", "transaction_id": "book-posted", "pending_transaction_id": provider,
                 "date": "2026-11-03", "name": "Bookshop", "amount": posted / 100, "pending": False}
        for _ in range(2):
            with factory.begin() as db:
                persist_transactions(db, db.get(BankItem, bank), {"card": db.get(Account, card)},
                                     [{"removed": [{"transaction_id": provider}]}, {"added": [entry]}])
            after = (await client.get(url)).json()["tracking"]
            assert after["expected"] == after["returned"] == final
            assert [row["id"] for row in after["credits"]] == [credit]
        assert (await client.put(url, headers=headers, json={"expected": posted})).json()["tracking"]["expected"] == posted


@pytest.mark.asyncio
@pytest.mark.parametrize(("expected", "final"), [(12500, 13500), (4500, 4500)])
async def test_pending_reimbursement_group_follows_posted_total_and_can_be_edited(runtime, expected, final):
    from daymark.ledger import persist_transactions

    settings, factory = runtime
    owner = login(runtime, "pending-group")
    bank, card = refund_fixture(factory, owner)
    day = date(2026, 11, 2)
    with factory.begin() as db:
        first = refund_row(db, owner, bank, card, "Lunch", -8000, day, pending=True)
        second = refund_row(db, owner, bank, card, "Tickets", -4000, day, pending=True)
        extra = refund_row(db, owner, bank, card, "Snack", -500, day)
        credit = refund_row(db, owner, bank, card, "Payment", 2000, day, transfer=True)
        a, b = [db.get(Transaction, key).provider_id for key in (first, second)]
    base = f"/api/profiles/{owner[2]}"
    url = base + "/reimbursements/" + str(uuid4())
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        headers = owner[1]
        data = {"purchases": [first, second, extra], "person_name": "Robin", "expected": expected}
        group = (await client.put(url, headers=headers, json=data)).json()
        assert {row["id"] for row in group["purchases"] if row["pending"]} == {first, second}
        assert (await client.put(base + f"/transactions/{first}/refund", headers=headers, json={"expected": 1})).status_code == 409
        assert (await client.put(url + "/payments/" + credit, headers=headers)).status_code == 204
        with factory.begin() as db:
            entry = {"account_id": "card", "date": "2026-11-03", "pending": False}
            persist_transactions(db, db.get(BankItem, bank), {"card": db.get(Account, card)}, [{
                "added": [{**entry, "name": "Lunch", "transaction_id": "posted", "pending_transaction_id": a, "amount": 110}],
                "modified": [{**entry, "name": "Tickets", "transaction_id": b, "amount": 20}],
                "removed": [{"transaction_id": a}],
            }])
        after = (await client.get(url)).json()
        assert after["person"] == "Robin" and after["expected"] == final and after["received"] == 2000
        assert {row["id"] for row in after["purchases"] if not row["pending"]} == {first, second, extra}
        assert (await client.patch(url, headers=headers, json={"expected": 13501})).status_code == 422
        assert (await client.patch(url, headers=headers, json={"expected": 6000})).json()["remaining"] == 4000


@pytest.mark.asyncio
async def test_late_pending_reference_and_cancelled_authorization(runtime):
    from daymark.ledger import persist_transactions

    settings, factory = runtime
    owner = login(runtime, "pending-references")
    bank, card = refund_fixture(factory, owner)
    day = date(2026, 11, 2)
    with factory.begin() as db:
        hold = refund_row(db, owner, bank, card, "Shop", -3000, day, pending=True)
        posted = refund_row(db, owner, bank, card, "Shop", -3500, day)
        expired = refund_row(db, owner, bank, card, "Shop", -3000, day, pending=True)
        a, b, c = [db.get(Transaction, key).provider_id for key in (hold, posted, expired)]
    base = f"/api/profiles/{owner[2]}"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        groups = base + "/reimbursements"
        data = {"purchases": [expired], "person_name": "Robin"}
        assert (await client.put(groups + "/" + str(uuid4()), headers=owner[1], json=data)).status_code == 201
        tracked = await client.put(base + f"/transactions/{hold}/refund", headers=owner[1], json={"expected": 3000})
        assert tracked.status_code == 200
        with factory.begin() as db:
            persist_transactions(db, db.get(BankItem, bank), {"card": db.get(Account, card)}, [{
                "modified": [{"account_id": "card", "name": "Shop", "transaction_id": b, "pending_transaction_id": a,
                              "date": day.isoformat(), "amount": 35, "pending": False}],
                "removed": [{"transaction_id": a}, {"transaction_id": c}],
            }])
        assert (await client.get(groups)).json() == []
        after = (await client.get(base + f"/transactions/{posted}/refund")).json()
        assert after["tracking"]["expected"] == 3500


@pytest.mark.asyncio
async def test_expected_partial_refund_auto_links_when_plaid_credit_posts(runtime):
    from daymark.ledger import persist_transactions

    settings, factory = runtime
    owner = login(runtime, "refund-owner")
    bank_id, account_id = refund_fixture(factory, owner)
    purchase_date = date(2026, 11, 2)
    with factory.begin() as db:
        expense = refund_row(db, owner, bank_id, account_id, "Newegg", -12999, purchase_date)

    profile = "/api/profiles/" + owner[2]
    url = profile + "/transactions/" + expense + "/refund"
    credit = {"account_id": "card", "transaction_id": "credit-pending", "date": "2026-11-10",
              "name": "RETURN FROM NEWEGG.COM", "amount": -50, "iso_currency_code": "USD", "pending": True}
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        tracked = await client.put(url, headers=owner[1], json={"expected": 5000})
        assert tracked.json()["tracking"]["remaining"] == 5000

        with factory.begin() as db:
            persist_transactions(db, db.get(BankItem, bank_id), {"card": db.get(Account, account_id)},
                                 [{"added": [credit]}])
        pending = (await client.get(url)).json()["tracking"]
        assert pending["credits"] == [] and pending["candidates"] == []

        posted = {**credit, "transaction_id": "credit-posted", "pending_transaction_id": "credit-pending", "pending": False}
        with factory.begin() as db:
            persist_transactions(db, db.get(BankItem, bank_id), {"card": db.get(Account, account_id)},
                                 [{"added": [posted], "removed": [{"transaction_id": "credit-pending"}]}])
            credit_id = db.scalar(select(Transaction.id).where(Transaction.provider_id == "credit-posted"))

        linked = (await client.get(url)).json()["tracking"]
        assert linked["expected"] == linked["returned"] == 5000 and linked["remaining"] == 0
        assert linked["credits"] == [{"id": credit_id, "merchant": "RETURN FROM NEWEGG.COM",
                                      "date": "2026-11-10", "amount": 5000, "currency": "USD", "linkedBy": "automatic"}]
        purchase = (await client.get(profile + "/transactions/" + credit_id + "/refund")).json()
        assert purchase["original"]["id"] == expense
        credit_detail = (await client.get(profile + "/transactions/" + credit_id)).json()
        assert credit_detail["amount"] == 5000 and credit_detail["categoryId"] is None
        assert credit_detail["categorySource"] == "refund"
        assert (await client.get(profile + "/transactions/" + expense)).json()["amount"] == -12999
        period = {"start": "2026-11-01", "end": "2026-11-30", "currency": "USD"}
        report = await client.post(profile + "/reports/query", headers=owner[1], json=period)
        assert report.json()["current"] == {"income": 0, "spending": 7999, "net": -7999}
        with factory.begin() as db:
            persist_transactions(db, db.get(BankItem, bank_id), {"card": db.get(Account, account_id)},
                                 [{"modified": [posted]}])
        assert (await client.get(url)).json()["tracking"]["credits"] == linked["credits"]


@pytest.mark.asyncio
async def test_refund_exchange_differences_in_reports(runtime, monkeypatch):
    from decimal import Decimal
    from daymark import fx
    from daymark.db import RefundExpectation, RefundMatch, TransactionSplit

    settings, factory = runtime
    owner = login(runtime, "refund-fx")
    bank, account = refund_fixture(factory, owner)
    bought, first, last = date(2025, 1, 10), date(2025, 2, 12), date(2025, 3, 15)
    rates = {day: {"EUR": Decimal(1), "USD": Decimal(price)}
             for day, price in [(bought, "1.25"), (first, "1"), (last, "2")]}
    monkeypatch.setattr(fx, "reference_rates", lambda _: fx.ReferenceRates(rates))
    with factory.begin() as db:
        cats = dict(db.execute(select(Category.name, Category.id).where(Category.profile_id == owner[2])).all())
        purchase = refund_row(db, owner, bank, account, "Shop", -10001, bought, category_id=cats["Clothing"])
        one = refund_row(db, owner, bank, account, "Shop credit", 3333, first, tags=["return"])
        two = refund_row(db, owner, bank, account, "Returns desk", 6668, last)
        db.add(RefundExpectation(profile_id=owner[2], expense_id=purchase, expected=10001))
        db.flush()
        for credit, state in [(one, "automatic"), (two, "confirmed")]:
            db.add(RefundMatch(profile_id=owner[2], expense_id=purchase, credit_id=credit, state=state))

    base = "/api/profiles/" + owner[2]
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)

        async def report(**options):
            body = {"start": "2025-01-01", "end": "2025-03-31", "currency": "EUR", "convert_currency": True}
            response = await client.post(base + "/reports/query", headers=owner[1], json={**body, **options})
            assert response.status_code == 200, response.text
            return response.json()

        # 100.01 USD cost 80.01 EUR. The two credits were worth 33.33 and 33.34 EUR.
        full = await report(category_id=cats["Clothing"])
        assert full["current"] == {"income": 0, "spending": 0, "fx": -1334, "net": -1334}
        assert full["rows"] == [{"key": cats["Clothing"], "hasRefund": True, **full["current"], "refunds": [
            {"id": one, "date": first.isoformat(), "purchaseDate": bought.isoformat(), "basis": 2666, "fx": 667},
            {"id": two, "date": last.isoformat(), "purchaseDate": bought.isoformat(), "basis": 5335, "fx": -2001},
        ]}]
        assert [(row["spending"], row.get("fx", 0), row["net"]) for row in full["trend"]] == [
            (8001, 0, -8001), (-2666, 667, 3333), (-5335, -2001, 3334)]
        assert [(r["id"], r["basis"], r["credit"], r["fx"]) for r in full["refundFx"]] == [
            (two, 5335, 3334, -2001), (one, 2666, 3333, 667)]
        assert (await report(end="2025-02-28"))["current"]["spending"] == 5335
        assert (await report(tag="return"))["current"]["fx"] == 667
        assert (await report(merchant="desk"))["current"]["spending"] == -5335
        march = await report(start="2025-03-01")
        assert march["current"]["net"] == 3334 and march["previous"]["fx"] == 667
        assert [row["id"] for row in march["refundFx"]] == [two]
        assert march["rows"][0]["refunds"] == full["rows"][0]["refunds"][1:]
        native = await report(currency="USD", convert_currency=False, start="2025-03-01")
        assert native["rows"][0]["refunds"] == [
            {"id": two, "date": last.isoformat(), "purchaseDate": bought.isoformat(), "basis": 6668, "fx": 0}]
        assert (await report(currency="USD"))["refundFx"] == []
        assert (await report(currency="USD", convert_currency=False))["current"] == dict(income=0, spending=0, net=0)
        assert (await report(group="merchant"))["current"] == full["current"]
        with factory.begin() as db:
            db.add_all([TransactionSplit(profile_id=owner[2], transaction_id=purchase, position=i,
                                         category_id=cats[category], amount=amount)
                        for i, (category, amount) in enumerate([("Clothing", -5002), ("Groceries", -4999)])])
        split = await report()
        assert split["current"] == full["current"] and split["refundFx"] == full["refundFx"]
        assert {row["key"]: row["spending"] for row in split["rows"]} == {
            cats["Clothing"]: 0, cats["Groceries"]: 0}
        assert sum(r["basis"] for row in split["rows"] for r in row["refunds"]) == 8001
        assert sum(r["fx"] for row in split["rows"] for r in row["refunds"]) == -1334
        groceries = await report(category_id=cats["Groceries"])
        assert groceries["current"]["spending"] == 0 and len(groceries["refundFx"]) == 1
        assert groceries["refundFx"][0]["id"] == two
        del rates[last]
        incomplete = await report()
        assert incomplete["missingRefundRates"] == 1
        assert incomplete["current"]["spending"] == 0 and incomplete["current"]["fx"] == 667
        rates[last] = rates[first] = rates[bought]
        unchanged = await report()
        assert unchanged["refundFx"] == [] and unchanged["current"]["net"] == 0
        del rates[bought]
        missing = await report()
        assert missing["missingRateDays"] == 1 and missing["refundFx"] == []
        assert missing["current"] == dict(income=0, spending=0, net=0)


@pytest.mark.asyncio
async def test_linked_refunds_follow_purchase_category_in_transactions_and_reports(runtime):
    from daymark.db import RefundExpectation, RefundMatch
    from daymark.integration_reads import spending

    settings, factory = runtime
    owner = login(runtime, "refund-category-owner")
    bank, account = refund_fixture(factory, owner)
    purchase_date, credit_date = date(2026, 11, 2), date(2026, 11, 6)
    with factory.begin() as db:
        categories = dict(db.execute(select(Category.name, Category.id).where(Category.profile_id == owner[2])).all())
        expense = refund_row(db, owner, bank, account, "Sample Apparel", -3725, purchase_date, category_id=categories["Clothing"])
        partial = refund_row(db, owner, bank, account, "Sample Apparel credit", 1200, credit_date,
                             category_id=categories["Other Income"], category_source="provider")
        remaining = refund_row(db, owner, bank, account, "Returns processor", 2525, credit_date,
                               category_id=categories["Other Income"], category_source="manual")
        db.add(RefundExpectation(profile_id=owner[2], expense_id=expense, expected=3725))
        db.flush()
        db.add(RefundMatch(profile_id=owner[2], expense_id=expense, credit_id=partial, state="confirmed"))

    base = "/api/profiles/" + owner[2]
    ledger = base + "/transactions"
    period = {"start": "2026-11-01", "end": "2026-11-30", "currency": "USD"}
    decision = ledger + "/" + expense + "/refund/matches/" + remaining
    headers = owner[1]
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)

        async def category_report(name, convert=False):
            response = await client.post(base + "/reports/query", headers=headers, json={
                **period, "category_id": categories[name], "convert_currency": convert,
            })
            assert response.status_code == 200
            return response.json()["current"]

        before = await category_report("Clothing")
        assert before == {"income": 0, "spending": 2525, "net": -2525}
        assert (await category_report("Other Income"))["income"] == 2525
        assert (await client.put(decision, headers=headers, json={"action": "link"})).status_code == 200
        assert await category_report("Clothing", convert=True) == {"income": 0, "spending": 0, "net": 0}
        assert (await category_report("Other Income"))["income"] == 0

        for filters in ({}, {"posted_only": True, "flow": "spending"}):
            rows = (await client.get(ledger, params={"category": categories["Clothing"], **filters})).json()["rows"]
            assert {row["id"] for row in rows} == {expense, partial, remaining}
            assert next(row for row in rows if row["id"] == remaining)["categorySource"] == "refund"
        snapshot = (await client.get(base + "/snapshot")).json()["transactions"]
        assert next(row for row in snapshot if row["id"] == remaining)["categoryId"] == categories["Clothing"]
        with factory() as db:
            assert spending(db, owner[2], purchase_date, credit_date) == [
                {"currency": "USD", "category": "Clothing", "spending": 0},
            ]

        recategorized = await client.patch(ledger + "/" + expense, headers=headers, json={
            "category_id": categories["Electronics"],
        })
        assert recategorized.status_code == 200
        detail = (await client.get(ledger + "/" + remaining)).json()
        assert detail["categoryId"] == categories["Electronics"]
        assert (await client.put(decision, headers=headers, json={"action": "dismiss"})).status_code == 200
        assert (await category_report("Electronics"))["spending"] == 2525
        restored = (await client.get(ledger + "/" + remaining)).json()
        assert restored["categoryId"] == categories["Other Income"] and restored["categorySource"] == "manual"


@pytest.mark.asyncio
async def test_refund_suggestions_require_confirmation_and_cannot_be_reused_across_purchases(runtime):
    from daymark.refunds import reconcile_refunds

    settings, factory = runtime
    owner, other = [login(runtime, user) for user in ("refund-account", "refund-other")]
    bank_id, account_id = refund_fixture(factory, owner)
    foreign_bank, foreign_account = refund_fixture(factory, other)
    first, later = date(2026, 11, 2), date(2026, 11, 6)
    with factory.begin() as db:
        expense = refund_row(db, owner, bank_id, account_id, "Newegg", -10000, first)
        second = refund_row(db, owner, bank_id, account_id, "New Egg", -10000, first)
        foreign = refund_row(db, other, foreign_bank, foreign_account, "NEWEGG", 4000, later)

    base = "/api/profiles/" + owner[2] + "/transactions/"
    url = base + expense + "/refund"
    second_url = base + second + "/refund"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        for path in (url, second_url):
            assert (await client.put(path, headers=owner[1], json={"expected": 6000})).status_code == 200

        with factory.begin() as db:
            partial = refund_row(db, owner, bank_id, account_id, "Newegg", 4000, later)
            ambiguous = refund_row(db, owner, bank_id, account_id, "Card processor", 6000, later,
                                   description="Refund from NEWEGG.COM")
            unknown = refund_row(db, owner, bank_id, account_id, "Unidentified credit", 6000, later)
            payment = refund_row(db, owner, bank_id, account_id, "Payment thank you", 6000, later)
            reconcile_refunds(db, owner[2], {account_id})
        pending = (await client.get(url)).json()["tracking"]
        assert pending["credits"] == []
        assert {candidate["id"]: candidate["reason"] for candidate in pending["candidates"]} == {
            partial: "merchant", ambiguous: "exact", unknown: "amount",
        }
        assert (await client.get(second_url)).json()["tracking"]["credits"] == []
        assert (await client.put(url + "/matches/" + payment, headers=owner[1], json={"action": "link"})).status_code == 422
        assert (await client.put(url + "/matches/" + foreign, headers=owner[1], json={"action": "link"})).status_code == 422

        decision = await client.put(url + "/matches/" + partial, headers=owner[1], json={"action": "link"})
        tracked = decision.json()["tracking"]
        assert tracked["returned"] == 4000 and tracked["remaining"] == 2000
        assert tracked["credits"][0]["linkedBy"] == "confirmed"
        assert (await client.put(second_url + "/matches/" + partial, headers=owner[1], json={"action": "link"})).status_code == 409

        dismissed = await client.put(url + "/matches/" + partial, headers=owner[1], json={"action": "dismiss"})
        assert dismissed.json()["tracking"]["returned"] == 0
        assert partial not in [candidate["id"] for candidate in dismissed.json()["tracking"]["candidates"]]
        assert (await client.delete(url, headers=owner[1])).status_code == 204
        assert (await client.get(url)).json()["tracking"]["active"] is False
        use_identity(client, other)
        assert (await client.get(url)).status_code == 404


@pytest.mark.asyncio
async def test_pick_existing_refund_by_amount_across_accounts(runtime):
    from daymark.refunds import reconcile_refunds

    settings, factory = runtime
    owner, other = [login(runtime, subject) for subject in ("picker-owner", "picker-other")]
    bank, account = refund_fixture(factory, owner)
    external_bank, external_account = refund_fixture(factory, other)
    charge_date, credit_date = date(2026, 11, 16), date(2026, 11, 12)
    with factory.begin() as db:
        checking = Account(profile_id=owner[2], item_id=bank, provider_id="refund-checking", name="Checking",
                           nickname="Refund account", kind="checking", currency="USD", balance=0)
        db.add(checking)
        db.flush()
        purchase = refund_row(db, owner, bank, account, "Original vendor", -108324, charge_date)
        credit = refund_row(db, owner, bank, checking.id, "Returns service", 54162, credit_date,
                            description="Processor credit")
        small_credit = refund_row(db, owner, bank, checking.id, "Other service", 1200, charge_date)
        pending = refund_row(db, owner, bank, checking.id, "Pending credit", 54162,
                             charge_date - timedelta(days=1), pending=True)
        refund_row(db, owner, bank, checking.id, "Card payment", 54162, charge_date)
        refund_row(db, other, external_bank, external_account, "Foreign profile credit", 54162, credit_date)

    base = "/api/profiles/" + owner[2] + "/transactions/"
    tracking = base + purchase + "/refund"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        tracked = await client.put(tracking, headers=owner[1], json={"expected": 54162})
        assert tracked.status_code == 200
        assert tracked.json()["tracking"]["candidates"] == []
        assert "merchantHint" not in tracked.json()["tracking"]
        first = (await client.get(tracking + "/credits", params={"limit": 1})).json()
        assert first["rows"][0]["id"] == small_credit and first["nextOffset"] == 1
        second = (await client.get(tracking + "/credits", params={"limit": 1, "offset": 1})).json()
        assert second["rows"][0]["id"] == pending and second["rows"][0]["pending"] and second["nextOffset"] == 2
        for query in ("Returns service", "Processor credit"):
            found = (await client.get(tracking + "/credits", params={"query": query})).json()
            assert [(item["id"], item["accountName"]) for item in found["rows"]] == [(credit, "Refund account")]
        linked = await client.put(tracking + "/matches/" + credit, headers=owner[1], json={"action": "link"})
        assert linked.json()["tracking"]["returned"] == 54162
        assert linked.json()["tracking"]["remaining"] == 0
        with factory.begin() as db:
            reconcile_refunds(db, owner[2], {account})
        state = (await client.get(base + credit + "/refund")).json()
        assert state["original"]["id"] == purchase
        remaining = (await client.get(tracking + "/credits", params={"query": "541.62"})).json()
        assert [row["id"] for row in remaining["rows"]] == [pending]
        use_identity(client, other)
        assert (await client.get(tracking + "/credits")).status_code == 404


@pytest.mark.asyncio
async def test_refund_picker_finds_similar_merchant_and_shows_pending_credit(runtime):
    settings, factory = runtime
    owner = login(runtime, "pending-refund-picker")
    bank, account = refund_fixture(factory, owner)
    bought, refunded = date(2026, 11, 16), date(2026, 11, 20)
    with factory.begin() as db:
        checking = Account(profile_id=owner[2], item_id=bank, provider_id="checking", name="Checking",
                           kind="depository", currency="USD", balance=0)
        db.add(checking)
        db.flush()
        account_id = checking.id
        purchase = refund_row(db, owner, bank, account, "Original purchase", -108324, bought)
        pending = refund_row(db, owner, bank, account_id, "Newegg", 54162, refunded, pending=True)
        older = refund_row(db, owner, bank, account_id, "Other credit", 54162, bought)

    url = f"/api/profiles/{owner[2]}/transactions/{purchase}/refund"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.put(url, headers=owner[1], json={"expected": 54162})).status_code == 200

        async def search(term):
            response = await client.get(url + "/credits", params={"query": term})
            assert response.status_code == 200
            return response.json()

        for term, similar in (("Newegg", False), ("New Egg", False), ("neway", True), ("New Wave", True)):
            result = await search(term)
            assert result["similar"] is similar
            assert [(row["id"], row["pending"]) for row in result["rows"]] == [(pending, True)]
        assert [row["id"] for row in (await search("+$541.62"))["rows"]] == [pending, older]
        assert (await client.put(url + f"/matches/{pending}", headers=owner[1],
                                 json={"action": "link"})).status_code == 422

        with factory.begin() as db:
            db.delete(db.get(Transaction, pending))
            posted = refund_row(db, owner, bank, account_id, "Newegg", 54162, refunded)
        result = await search("Neway")
        assert [(row["id"], row["pending"]) for row in result["rows"]] == [(posted, False)]
        linked = await client.put(url + f"/matches/{posted}", headers=owner[1], json={"action": "link"})
        assert linked.json()["tracking"]["returned"] == 54162


@pytest.mark.asyncio
async def test_reimbursement_groups_purchases_and_suggests_incoming_credits(runtime):
    settings, factory = runtime
    owner, viewer = [login(runtime, subject) for subject in ("reimbursement-owner", "reimbursement-viewer")]
    bank, card = refund_fixture(factory, owner)
    foreign_bank, foreign_account = refund_fixture(factory, viewer)
    today = now().date()
    previous = today - timedelta(days=2)
    with factory.begin() as db:
        checking = Account(profile_id=owner[2], item_id=bank, provider_id="checking-for-reimbursements", name="Checking",
                           kind="checking", currency="USD", balance=0)
        db.add(checking)
        db.flush()
        lunch = refund_row(db, owner, bank, card, "Lunch", -6000, previous)
        tickets = refund_row(db, owner, bank, card, "Tickets", -4000, previous)
        unrelated = refund_row(db, owner, bank, card, "Unrelated purchase", -12000, previous)
        exact = refund_row(db, owner, bank, checking.id, "Payment from Alex", 10000, today, transfer=True)
        near = refund_row(db, owner, bank, checking.id, "Another deposit", 9800, today)
        pending = refund_row(db, owner, bank, checking.id, "Pending transfer", 10000, today, pending=True)
        refund_row(db, viewer, foreign_bank, foreign_account, "Foreign credit", 10000, today)

    base = f"/api/profiles/{owner[2]}"
    groups = base + "/reimbursements"
    group = groups + "/" + str(uuid4())
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        headers = owner[1]
        assert (await client.post(base + "/viewers", headers=headers, json={"email": "reimbursement-viewer@example.test"})).status_code == 201
        body = {"purchases": [lunch, tickets], "person_name": "Alex"}
        for _ in range(2):
            response = await client.put(group, headers=headers, json=body)
            assert response.status_code == 201
            assert response.json()["expected"] == 10000 and response.json()["person"] == "Alex"
        assert len((await client.get(groups)).json()) == 1
        assert (await client.put(groups + "/" + str(uuid4()), headers=headers, json=body)).status_code == 409
        data = (await client.get(group)).json()
        assert data["received"] == 0 and {row["id"] for row in data["purchases"]} == {lunch, tickets}
        assert (await client.put(group + "/share", headers=headers, json={"enabled": True})).status_code == 422
        person_path = base + "/people/" + data["personId"]
        assert (await client.put(person_path, headers=headers, json={
            "name": "Alex", "email": "reimbursement-viewer@example.test",
        })).status_code == 204
        assert (await client.put(group + "/share", headers=headers, json={"enabled": True})).status_code == 204
        use_identity(client, viewer)
        shared_path = f"/api/profiles/{viewer[2]}/reimbursements/shared"
        shared, = (await client.get(shared_path)).json()
        assert shared["remaining"] == 10_000 and "purchases" not in shared and "payments" not in shared
        assert (await client.get(group)).status_code == 403
        use_identity(client, owner)
        assert (await client.put(person_path, headers=headers, json={"name": "Alex", "email": None})).status_code == 204
        use_identity(client, viewer)
        assert (await client.get(shared_path)).json() == []
        use_identity(client, owner)
        assert [(candidate["id"], candidate["pending"]) for candidate in data["candidates"]] == [
            (exact, False), (near, False), (pending, True),
        ]
        assert (await client.put(base + f"/transactions/{lunch}/refund", headers=headers, json={"expected": 1000})).status_code == 409
        group_id = group.rsplit("/", 1)[1]
        ledger = {row["id"]: row for row in (await client.get(base + "/transactions")).json()["rows"]}
        assert ledger[lunch]["reimbursement"] == {"id": group_id, "role": "purchase", "status": "due", "remaining": 10000}
        assert ledger[exact]["reimbursement"] == ledger[near]["reimbursement"] == {"id": group_id, "role": "possible", "status": "possible"}
        assert "reimbursement" not in ledger[pending] and "reimbursement" not in ledger[unrelated]

        for _ in range(2):
            assert (await client.put(group + f"/dismissals/{near}", headers=headers)).status_code == 204
        assert (await client.put(group + f"/dismissals/{lunch}", headers=headers)).status_code == 404
        assert (await client.put(group + f"/dismissals/{uuid4()}", headers=headers)).status_code == 404
        assert [row["id"] for row in (await client.get(group)).json()["candidates"]] == [exact, pending]
        assert [row["id"] for row in (await client.get(group, params={"query": "Another"})).json()["candidates"]] == [near]
        ledger = {row["id"]: row for row in (await client.get(base + "/transactions")).json()["rows"]}
        assert "reimbursement" not in ledger[near] and ledger[exact]["reimbursement"]["role"] == "possible"
        assert (await client.put(group + f"/payments/{near}", headers=headers)).status_code == 204
        assert (await client.get(group)).json()["remaining"] == 200
        assert (await client.delete(group + f"/payments/{near}", headers=headers)).status_code == 204
        assert [row["id"] for row in (await client.get(group)).json()["candidates"]] == [exact, near, pending]

        assert (await client.patch(group, json={"expected": 9000})).status_code == 403
        assert (await client.patch(group, headers=headers, json={"expected": 12000})).status_code == 422
        assert (await client.patch(group, headers=headers, json={"person_id": str(uuid4())})).status_code == 404
        changed = (await client.patch(group, headers=headers, json={"expected": 9000, "person_name": "Sam"})).json()
        assert changed["expected"] == 9000 and changed["person"] == "Sam" and changed["remaining"] == 9000
        restored = (await client.patch(group, headers=headers, json={"expected": 10000, "person_id": data["personId"]})).json()
        assert restored["expected"] == 10000 and restored["person"] == "Alex"

        for _ in range(2):
            assert (await client.put(group + f"/payments/{exact}", headers=headers)).status_code == 204
        data = (await client.get(group)).json()
        assert data["remaining"] == 0 and data["received"] == 10000
        assert [row["id"] for row in data["payments"]] == [exact]
        refund = base + f"/transactions/{unrelated}/refund"
        assert (await client.put(refund, headers=headers, json={"expected": 10000})).status_code == 200
        assert (await client.put(refund + f"/matches/{exact}", headers=headers, json={"action": "link"})).status_code == 409
        ledger = {row["id"]: row for row in (await client.get(base + "/transactions")).json()["rows"]}
        assert ledger[lunch]["reimbursement"]["role"] == "purchase" and ledger[lunch]["amount"] == -6000
        assert ledger[lunch]["reimbursement"]["status"] == "reimbursed" and ledger[lunch]["reimbursement"]["remaining"] == 0
        assert ledger[exact]["reimbursement"] == {"id": group_id, "role": "payment", "status": "linked"}
        assert "reimbursement" not in ledger[near]

        use_identity(client, viewer)
        assert (await client.get(group)).status_code == 403
        assert "reimbursement" not in (await client.get(base + f"/transactions/{lunch}")).json()
        use_identity(client, owner)
        assert (await client.delete(group + f"/payments/{exact}", headers=headers)).status_code == 204
        assert (await client.get(group)).json()["remaining"] == 10000
        assert (await client.delete(group, headers=headers)).status_code == 204
        assert "reimbursement" not in (await client.get(base + f"/transactions/{lunch}")).json()


@pytest.mark.asyncio
async def test_reimbursement_finds_an_early_peer_payment_when_it_posts(runtime):
    from daymark.ledger import persist_transactions

    settings, factory = runtime
    owner = login(runtime, "early-reimbursement-owner")
    bank_id, card_id = refund_fixture(factory, owner)
    purchase_day = now().date() - timedelta(days=2)
    early_day = purchase_day - timedelta(days=1)
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment="sandbox", provider_id="sample-payments",
                        token_ciphertext="fixture", institution="Example Pay")
        db.add(item)
        db.flush()
        wallet = Account(profile_id=owner[2], item_id=item.id, provider_id="wallet", name="Personal wallet",
                         kind="depository", currency="USD", balance=0)
        db.add(wallet)
        db.flush()
        wallet_id, wallet_item = wallet.id, item.id
        expense = refund_row(db, owner, bank_id, card_id, "Sample bookseller", -4700, purchase_day)
        old = refund_row(db, owner, item.id, wallet.id, "Earlier credit", 2345, purchase_day - timedelta(days=45))
        refund_row(db, owner, item.id, wallet.id, "Reference 23.45", 100, purchase_day)
        other = refund_row(db, owner, item.id, wallet.id, "Other currency", 2345, purchase_day)
        db.get(Transaction, other).currency = "CAD"

    group = f"/api/profiles/{owner[2]}/reimbursements/{uuid4()}"
    headers = owner[1]
    pending = {"account_id": "wallet", "transaction_id": "wallet-pending", "date": early_day.isoformat(),
               "name": "Payment from Casey Lane", "amount": -23.45, "iso_currency_code": "USD", "pending": True,
               "personal_finance_category": {"primary": "TRANSFER_IN", "detailed": "TRANSFER_IN_ACCOUNT_TRANSFER"}}
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        created = await client.put(group, headers=headers, json={
            "purchases": [expense], "person_name": "Casey Lane", "expected": 2345,
        })
        assert created.status_code == 201
        assert (await client.get(group)).json()["candidates"] == []

        with factory.begin() as db:
            persist_transactions(db, db.get(BankItem, wallet_item), {"wallet": db.get(Account, wallet_id)},
                                 [{"added": [pending]}])
            pending_id = db.scalar(select(Transaction.id).where(Transaction.provider_id == "wallet-pending"))

        async def candidates(term=""):
            response = await client.get(group, params={"query": term})
            assert response.status_code == 200
            assert response.json()["received"] == 0
            return response.json()["candidates"]

        matching = await candidates()
        assert [(row["id"], row["pending"], row["institution"]) for row in matching] == [(pending_id, True, "Example Pay")]
        assert [row["id"] for row in await candidates("Casey Lane")] == [pending_id]
        assert {row["id"] for row in await candidates("23.45")} == {pending_id, old}
        assert (await client.put(group + f"/payments/{pending_id}", headers=headers)).status_code == 422

        posted = {**pending, "transaction_id": "wallet-posted", "pending_transaction_id": "wallet-pending", "pending": False}
        with factory.begin() as db:
            persist_transactions(db, db.get(BankItem, wallet_item), {"wallet": db.get(Account, wallet_id)},
                                 [{"added": [posted], "removed": [{"transaction_id": "wallet-pending"}]}])
            posted_id = db.scalar(select(Transaction.id).where(Transaction.provider_id == "wallet-posted"))
        assert [(row["id"], row["pending"]) for row in await candidates()] == [(posted_id, False)]
        assert {row["id"] for row in await candidates("Example Pay")} >= {posted_id, old}
        assert [row["id"] for row in await candidates("Casey")] == [posted_id]
        assert (await client.put(group + f"/payments/{posted_id}", headers=headers)).status_code == 204
        settled = (await client.get(group)).json()
        assert settled["received"] == 2345 and settled["remaining"] == 0
        assert [row["id"] for row in settled["payments"]] == [posted_id]


@pytest.mark.asyncio
async def test_ledger_rows_summarize_refund_tracking_for_the_owner(runtime):
    from daymark.refunds import reconcile_refunds

    settings, factory = runtime
    owner = login(runtime, "refund-ledger")
    bank_id, account_id = refund_fixture(factory, owner)
    bought, later = date(2026, 11, 2), date(2026, 11, 6)
    with factory.begin() as db:
        expense = refund_row(db, owner, bank_id, account_id, "Newegg", -10000, bought)
        untracked = refund_row(db, owner, bank_id, account_id, "Grocer", -2500, bought)

    profile = "/api/profiles/" + owner[2]
    url = profile + "/transactions/" + expense + "/refund"

    async def badges(client, **params):
        rows = (await client.get(profile + "/transactions", params=params)).json()["rows"]
        return {row["id"]: row.get("refund") for row in rows}

    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert await badges(client) == {expense: None, untracked: None}
        assert (await client.put(url, headers=owner[1], json={"expected": 6000})).status_code == 200
        with factory.begin() as db:
            partial = refund_row(db, owner, bank_id, account_id, "Newegg", 4000, later)
            payment = refund_row(db, owner, bank_id, account_id, "Payment thank you", 6000, later)
            waiting = refund_row(db, owner, bank_id, account_id, "Newegg", 6000, later, pending=True)
            reconcile_refunds(db, owner[2], {account_id})
        assert await badges(client) == {
            expense: {"status": "due", "remaining": 6000, "matches": 1}, partial: {"status": "possible"},
            untracked: None, payment: None, waiting: None,
        }
        # The purchase is off this page, but its possible refund is still marked.
        assert await badges(client, limit=3) == {partial: {"status": "possible"}, payment: None, waiting: None}

        assert (await client.put(url + "/matches/" + partial, headers=owner[1], json={"action": "link"})).status_code == 200
        linked = await badges(client)
        assert linked[partial] == {"status": "linked"}
        assert linked[expense] == {"status": "due", "remaining": 2000, "matches": 0}
        assert (await client.delete(url, headers=owner[1])).status_code == 204
        assert (await badges(client))[expense] == {"status": "paused", "remaining": 2000, "matches": 0}
        assert (await client.put(url, headers=owner[1], json={"expected": 4000})).status_code == 200
        assert (await badges(client))[expense] == {"status": "refunded", "remaining": 0, "matches": 0}


@pytest.mark.asyncio
async def test_admin_finnhub_key_is_protected_and_used_by_portfolio(runtime, monkeypatch):
    from daymark import market_prices
    from daymark.db import InstanceSecret

    settings, factory = runtime
    owner = login(runtime, "regular-owner")
    impostor = login(runtime, "string-claim", daymark_admin="true")
    admin = login(runtime, "administrator", daymark_admin=True)
    key = "synthetic-finnhub-test-value"

    def finnhub(endpoint, api_key, **query):
        assert api_key == key
        assert query == {"symbol": "AAPL"}
        if endpoint == "quote":
            return {"c": 185.25, "t": 1785430211}
        assert endpoint == "stock/profile2"
        return {"ticker": "AAPL", "currency": "USD", "name": "Example Company"}

    monkeypatch.setattr(market_prices, "finnhub", finnhub)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        endpoint = "/api/admin/finnhub"
        assert (await client.get("/api/admin/settings")).status_code == 401
        for identity in (owner, impostor):
            use_identity(client, identity)
            assert (await client.get("/api/session")).json()["admin"] is False
            assert (await client.get("/api/admin/settings")).status_code == 403
            assert (await client.put(endpoint, json={"apiKey": key}, headers=identity[1])).status_code == 403
        use_identity(client, admin)
        assert (await client.get("/api/session")).json()["admin"] is True
        assert (await client.get("/api/admin/settings")).json()["finnhubSource"] is None
        assert (await client.put(endpoint, json={"apiKey": key})).status_code == 403
        invalid = await client.put(endpoint, json={"apiKey": "must not echo this"}, headers=admin[1])
        assert invalid.status_code == 422 and "must not echo this" not in invalid.text
        assert (await client.put(endpoint, json={"apiKey": key}, headers=admin[1])).status_code == 204
        with factory() as db:
            encrypted = db.get(InstanceSecret, "finnhub_api_key").ciphertext
            assert key not in encrypted
            assert Fernet(settings.encryption_key.get_secret_value()).decrypt(encrypted.encode()).decode() == key
        status = await client.get("/api/admin/settings")
        assert status.json()["finnhubSource"] == "daymark"
        assert status.json()["authentikAdminUrl"] == "https://auth.example.test/if/admin/"
        assert status.json()["email"] == {
            "source": None, "host": None, "port": None, "username": None, "sender": None,
            "security": None, "hasPassword": False, "workerAvailable": False,
        }
        report = await client.post(endpoint + "/test", headers=admin[1])
        assert report.json()["quote"]["price"] == "185.25"
        assert report.json()["companyName"] == "Example Company"
        profile = await client.get(f"/api/profiles/{admin[2]}/investments/company", params={"symbol": "AAPL", "currency": "USD"})
        assert profile.json()["profile"]["companyName"] == "Example Company"
        login(runtime, "administrator", daymark_admin=False)
        assert (await client.get("/api/admin/settings")).status_code == 403


@pytest.mark.asyncio
async def test_runtime_provider_credentials_and_sso_verification(runtime, monkeypatch):
    from fastapi import HTTPException
    from fastapi.responses import RedirectResponse
    from daymark.runtime_integrations import brevo_settings

    settings, factory = runtime
    admin = login(runtime, "runtime-admin", daymark_admin=True)

    class FakeOauth:
        def __init__(self, secret):
            self.secret = secret

        async def authorize_redirect(self, _request, _callback, **parameters):
            return RedirectResponse(f"https://auth.example.test/authorize?state={parameters.get('state', 'ordinary')}")

        async def authorize_access_token(self, _request):
            if self.secret == "invalid-sso-secret":
                raise HTTPException(401)
            return {"id_token": "verified", "userinfo": {"iss": settings.oidc_issuer, "sub": "runtime-admin", "daymark_admin": True}}

    monkeypatch.setattr(import_module("daymark.app"), "create_oauth", lambda _settings, secret=None: FakeOauth(secret))

    def plaid_response(request):
        body = json.loads(request.content)
        assert body["client_id"] == "example-admin-plaid-client"
        assert body["secret"] == "example-admin-plaid-secret"
        return httpx.Response(200, json={"ok": True})

    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, admin)
        headers = admin[1]
        response = await client.put("/api/admin/integrations/plaid", headers=headers, json={
            "clientId": "example-admin-plaid-client", "secret": "example-admin-plaid-secret",
        })
        assert response.json()["plaid"]["secretSource"] == "daymark"
        assert "example-admin-plaid" not in response.text
        assert Plaid(settings, factory=factory, transport=httpx.MockTransport(plaid_response)).call("/example")["ok"]
        response = await client.put("/api/admin/integrations/email", headers=headers, json={
            "apiKey": "example-brevo-api-key", "senderEmail": "alerts@example.test",
        })
        assert response.json()["email"]["keySource"] == "daymark"
        assert "example-brevo-api-key" not in response.text
        with factory() as db:
            assert brevo_settings(db, settings) == ("example-brevo-api-key", "alerts@example.test")
        email_status = (await client.get("/api/admin/settings")).json()["email"]
        assert email_status["source"] == "brevo" and email_status["sender"] == "alerts@example.test"
        assert (await client.put("/api/admin/integrations/email", headers=headers, json={"useServerSettings": True})).json()["email"]["keySource"] is None

        for secret, outcome, source in (("invalid-sso-secret", "failed", "server"),
                                        ("verified-sso-secret", "verified", "daymark")):
            staged = await client.post("/api/admin/sso/verify", headers=headers, json={"clientSecret": secret})
            assert staged.status_code == 200 and secret not in staged.text
            before = (await client.get("/api/admin/settings")).json()["integrations"]["sso"]
            assert before["secretSource"] == "server"
            state = parse_qs(urlsplit(staged.json()["url"]).query)["state"][0]
            callback = await client.get("/api/auth/callback", params={"state": state}, follow_redirects=False)
            assert callback.headers["location"] == f"/admin/users?sso={outcome}"
            after = (await client.get("/api/admin/settings")).json()["integrations"]["sso"]
            assert after["secretSource"] == source


@pytest.mark.asyncio
async def test_vehicle_settings_override_environment_and_estimates_stay_ephemeral(runtime, monkeypatch):
    from daymark import vehicle_provider
    from daymark.db import InstanceSecret

    settings, factory = runtime
    settings = settings.model_copy(update={"carapi_api_key": SecretStr("example-server-key"), "vehicle_estimates": False})
    admin = login(runtime, "vehicle-admin", daymark_admin=True)
    owner = login(runtime, "vehicle-owner")
    origin = "/api/profiles/" + owner[2] + "/vehicles"
    flags = {"vinLookup": True, "plateLookup": True, "estimates": True}

    def provider(url, params):
        hostname = urlsplit(url).hostname
        if hostname == "vpic.nhtsa.dot.gov":
            assert url.endswith("1FTFW3LDXRFB40317")
            return {"Results": [{"Make": "Ford", "Model": "F-150", "ModelYear": "2024", "Trim": "XLT"}]}
        assert hostname == "api.carapi.dev"
        assert params["token"] == "example-admin-key"
        assert params["mileage"] == 160934
        assert "vin" not in params and "plate" not in params
        return {"currency": "USD", "valuationPrice": 24100}

    monkeypatch.setattr(vehicle_provider, "provider_json", provider)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.put("/api/admin/vehicles", headers=owner[1], json={"flags": flags})).status_code == 403
        assert (await client.get(origin + "/availability")).json()["estimates"] is False
        use_identity(client, admin)
        settings_url = "/api/admin/vehicles"
        saved = await client.put(settings_url, headers=admin[1], json={"flags": flags, "apiKey": "example-admin-key"})
        assert saved.json()["keySource"] == "daymark"
        assert "example-admin-key" not in saved.text
        with factory() as db:
            assert "example-admin-key" not in db.get(InstanceSecret, "carapi_api_key").ciphertext
        use_identity(client, owner)
        assert (await client.get(origin + "/availability")).json() == flags
        lookup = await client.post(origin + "/decode", headers=owner[1], json={"vin": "1FTFW3LDXRFB40317"})
        assert lookup.json() == {"make": "Ford", "model": "F-150", "year": 2024, "trim": "XLT"}
        estimate = await client.post(origin + "/estimate", headers=owner[1], json={
            "country": "US", "make": "Ford", "model": "F-150", "year": 2024, "odometer": 100000, "odometer_unit": "mi",
        })
        assert estimate.json()["amount"] == 2_410_000
        assert (await client.get(origin)).json() == []
        use_identity(client, admin)
        state = (await client.get("/api/admin/settings")).json()["vehicles"]
        assert state["calls30d"] == 1 and state["lastUsedAt"]
        reset = await client.put(settings_url, headers=admin[1], json={"useServerSettings": True, "useServerKey": True})
        assert reset.json()["keySource"] == "server" and reset.json()["settingsSource"] == "server"
        assert reset.json()["estimates"] is False


@pytest.mark.asyncio
async def test_vehicle_values_history_sale_and_credential_usage(runtime):
    from daymark.db import IntegrationUsage

    settings, factory = runtime
    owner, stranger = [login(runtime, name) for name in ("car-owner", "another-car-owner")]
    profile = "/api/profiles/" + owner[2]
    initial = now().date() - timedelta(days=10)
    second = initial + timedelta(days=3)
    sale = second + timedelta(days=3)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        loan = (await client.post(profile + "/accounts/manual", headers=owner[1], json={
            "request_id": str(uuid4()), "name": "Car loan", "kind": "loan", "currency": "USD",
            "opening_balance": 500_000, "opening_date": initial.isoformat(),
        })).json()
        data = {"request_id": str(uuid4()), "name": "Family car", "country": "US", "currency": "USD",
                "year": 2020, "make": "Ford", "model": "Escape", "loan_id": loan["id"],
                "amount": 1_300_000, "date": initial.isoformat()}
        response = await client.post(profile + "/vehicles", headers=owner[1], json=data)
        assert response.status_code == 201, response.text
        car = response.json()
        assert car["equity"] == 800_000
        replay = await client.post(profile + "/vehicles", headers=owner[1], json=data)
        assert replay.json()["id"] == car["id"]
        path = profile + "/vehicles/" + car["id"]
        use_identity(client, stranger)
        assert (await client.get(path)).status_code == 404
        use_identity(client, owner)
        result = await client.put(path + "/value", headers=owner[1], json={"amount": 1_250_000, "date": second.isoformat()})
        assert result.json()["equity"] == 750_000
        assert (await client.put(path + "/value", headers=owner[1], json={"amount": 1_310_000, "date": initial.isoformat()})).json()["amount"] == 1_250_000
        assert (await client.put(path + "/sale", headers=owner[1], json={"date": sale.isoformat()})).json()["amount"] == 0
        assert (await client.put(path + "/value", headers=owner[1], json={"date": sale.isoformat(), "amount": 100})).status_code == 409
        with factory() as db:
            history = db.scalars(select(BalanceSnapshot).where(BalanceSnapshot.account_id == car["id"]).order_by(BalanceSnapshot.date)).all()
            assert [row.balance for row in history] == [1_310_000, 1_250_000, 0]
            assert db.scalar(select(Transaction).where(Transaction.account_id == car["id"])) is None

        key = (await client.post(profile + "/api-keys", headers=owner[1], json={"label": "Reporting"})).json()
        token = (await client.post(profile + "/mcp-tokens", headers=owner[1], json={"label": "Hermes"})).json()
        old = now() - timedelta(days=30)
        with factory.begin() as db:
            db.add(IntegrationUsage(source="api", credential_id=key["id"], day=old.date(), calls=25, last_at=old))
        assert (await client.get("/api/v1/vehicles", headers={"Authorization": "Bearer " + key["key"]})).json()[0]["id"] == car["id"]
        assert (await request_mcp(client, "tools/list", {}, token["token"])).status_code == 200
        result = await request_mcp(client, "tools/call", {"name": "get_vehicle", "arguments": {"account_id": car["id"]}}, token["token"])
        assert not result.json()["result"].get("isError"), result.text
        api_activity = (await client.get(profile + "/api-keys")).json()[0]
        mcp_activity = (await client.get(profile + "/mcp-tokens")).json()[0]
        assert api_activity["calls30d"] == mcp_activity["calls30d"] == 1
        assert api_activity["lastUsedAt"] and mcp_activity["lastUsedAt"]


@pytest.mark.asyncio
async def test_tracked_assets_keep_estimates_separate_and_refresh_crypto(runtime, monkeypatch):
    from daymark import asset_prices, manual_holdings

    settings, factory = runtime
    owner = login(runtime, "asset-owner")
    admin = login(runtime, "asset-admin", daymark_admin=True)
    base = "/api/profiles/" + owner[2]
    checked = now() - timedelta(minutes=1)
    watch_id = str(uuid4())
    coin_price = 2000
    requests = []
    samples = {
        "trading_card": {"reference": "1234", "grade": "psa10", "notes": "Set and card number"},
        "watch": {"brand": "Rolex", "reference": "116500"},
        "crypto": {"reference": "ethereum"},
        "motorcycle": {"country": "US", "brand": "Honda", "model": "Rebel", "year": 2024, "mileage": 1500},
        "rv": {"country": "US", "brand": "Winnebago", "model": "Solis", "year": 2024},
        "real_estate": {"country": "US", "address": "10 Example Lane, Example, NY, 10001"},
    }

    def fetch(url, params, headers=None):
        requests.append((url, params))
        if url == "https://api.coingecko.com/api/v3/simple/price":
            assert params["ids"] == "ethereum" and params["vs_currencies"] == "eur"
            return {"ethereum": {"eur": coin_price, "last_updated_at": int(checked.timestamp())}}
        if url == "https://www.pricecharting.com/api/product":
            assert params["id"] == "1234"
            return {"status": "success", "genre": "Pokémon Card", "manual-only-price": 12345}
        if url == "https://api.watchcharts.com/v3/search/watch":
            assert params["brand_name"] == "Rolex" and params["exact_match"] == "true"
            return [{"uuid": watch_id}]
        if url == "https://api.watchcharts.com/v3/watch/info":
            assert params["uuid"] == watch_id and params["currency"] == "EUR"
            return {"name": "Example watch", "market_price": 9000, "updated": checked.date().isoformat()}
        if url == "https://api.rentcast.io/v1/avm/value":
            assert params["address"] == samples["real_estate"]["address"]
            return {"price": 275000, "priceRangeLow": 250000, "priceRangeHigh": 300000, "comparables": [{}, {}]}
        assert url in {"https://api.marketcheck.com/v2/search/rv/active", "https://api.marketcheck.com/v2/search/motorcycle/active"}
        assert params["year"] == 2024
        return {"stats": {"price": {"median": 8500, "min": 8000, "max": 9000, "count": 3}}}

    monkeypatch.setattr(asset_prices, "fetch_prices", fetch)
    monkeypatch.setattr(asset_prices, "sleep", lambda _: None)
    monkeypatch.setattr(asset_prices, "watch_next_request", 0.0)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)

        async def create_account(kind):
            created = await client.post(base + "/accounts/manual", headers=owner[1], json={
                "request_id": str(uuid4()), "name": "Asset inventory", "kind": kind, "currency": "EUR",
                "opening_date": now().date().isoformat(), "opening_balance": 0,
            })
            assert created.status_code == 201, created.text
            return base + f"/accounts/{created.json()['id']}/manual-holdings"

        path = await create_account("investment")
        for kind, detail in samples.items():
            saved = await client.put(path + "/" + str(uuid4()), headers=owner[1], json={
                "name": f"Example {kind}", "asset_type": kind, "quantity": "1", "unit_price": "100",
                "asset": {"kind": kind, **detail},
            })
            assert saved.status_code == 200, saved.text
            assert saved.json()["asset"]["kind"] == kind and saved.json()["marketValue"] == "100.00"
        preview = path + "/asset-price"
        assert (await client.post(preview, headers=owner[1], json={"kind": "crypto", **samples["crypto"]})).status_code == 503
        assert not requests
        assert (await client.put("/api/admin/integrations/coingecko", headers=owner[1],
                                 json={"apiKey": "example-market-api-key"})).status_code == 403
        use_identity(client, admin)
        for provider in sorted(asset_prices.ASSET_KEY_FIELDS):
            status = await client.put("/api/admin/integrations/" + provider, headers=admin[1],
                                      json={"apiKey": "example-market-api-key"})
            assert status.status_code == 200, status.text
            assert status.json()["assetPrices"][provider] == "daymark"
            assert "example-market-api-key" not in status.text
        assert (await client.post(preview, headers=admin[1], json={"kind": "crypto", **samples["crypto"]})).status_code == 404

        use_identity(client, owner)
        expected = {"trading_card": "123.45", "watch": "9000", "crypto": "2000",
                    "motorcycle": "8500", "rv": "8500", "real_estate": "275000"}
        for kind, detail in samples.items():
            estimate = await client.post(preview, headers=owner[1], json={"kind": kind, **detail})
            assert estimate.status_code == 200, estimate.text
            assert estimate.json()["amount"] == expected[kind]
        assert (await client.post(preview, headers=owner[1],
            json={"kind": "real_estate", "country": "PT", "address": "Example in Portugal"})).status_code == 422
        assert (await client.get(path)).json()["holdingsValue"] == 60000
        wallet = await create_account("crypto")
        holding = await client.put(wallet + "/" + str(uuid4()), headers=owner[1], json={
            "name": "Ether", "asset_type": "crypto", "quantity": "0.25",
            "asset": {"kind": "crypto", "auto_price": True, "reference": "ethereum"},
        })
        assert holding.status_code == 200, holding.text
        assert holding.json()["marketValue"] == "500.00"
        coin_price = 2400
        manual_holdings.refresh_scheduled_quotes(factory, None, "example-market-api-key")
        assert (await client.get(wallet)).json()["holdingsValue"] == 60000
        checked -= timedelta(days=2)
        assert (await client.post(wallet + "/refresh", headers=owner[1])).status_code == 502
        assert (await client.get(wallet)).json()["holdingsValue"] == 60000


def test_george_v_presets_are_searchable_and_valuable_without_the_dealer_catalog(monkeypatch):
    from decimal import Decimal
    from daymark import coin_prices, manual_holdings

    def offline():
        raise coin_prices.CoinPricesUnavailable

    monkeypatch.setattr(coin_prices, "coin_catalog", offline)
    matches = coin_prices.find_coins("George five gold coins")
    assert [coin["name"] for coin in matches] == ["George V Full Sovereign", "George V Half-Sovereign"]
    assert coin_prices.find_coins("George V United Kingdom one pound coins") == matches[:1]
    assert coin_prices.find_coins("George V UK £1") == matches[:1]
    assert coin_prices.find_coins("George V half") == matches[1:]
    assert Decimal(matches[0]["fineOunces"]).quantize(Decimal("0.00001")) == Decimal("0.23542")
    assert Decimal(matches[1]["fineOunces"]).quantize(Decimal("0.00001")) == Decimal("0.11771")
    selection = manual_holdings.CoinInput(catalog_slug=matches[0]["slug"])
    saved = manual_holdings.coin_details(selection, {})
    assert saved["source"] == "royal-mint"
    assert manual_holdings.coin_details(selection, saved) == saved
    valued = manual_holdings.value_coin({"coin": saved, "quantity": "2", "costBasis": None}, (Decimal(2000), now()))
    assert valued["marketValue"] == "941.68"


@pytest.mark.asyncio
async def test_coin_holdings_track_eur_metal_value_and_separate_dealer_offers(runtime, monkeypatch):
    from decimal import Decimal
    from daymark import coin_prices, fx, manual_holdings

    settings, factory = runtime
    owner = login(runtime, "coin-owner")
    stranger = login(runtime, "coin-viewer")
    base = "/api/profiles/" + owner[2]
    observed = now() - timedelta(minutes=5)
    fixture_rates = fx.ReferenceRates({observed.date(): {"EUR": Decimal(1), "USD": Decimal("1.25")}})
    monkeypatch.setattr(fx, "reference_rates", lambda today: fixture_rates)
    prices = {"gold": Decimal("2000"), "silver": Decimal("25")}

    def quotes(metals):
        return {metal: (prices[metal], observed) for metal in metals if metal in prices}

    def bullion(url, **params):
        if url == coin_prices.BULLION_URL + "/api/v1/catalog":
            assert params == {"type": "products"}
            return {"products": [
                {"slug": "maple", "name": "Canadian Silver Maple Leaf", "metal": "silver", "troy_oz": 1},
                {"slug": "silver-bar", "name": "1 oz Silver Bar", "metal": "silver", "troy_oz": 1},
            ]}
        assert url == coin_prices.BULLION_URL + "/api/v1/prices/maple"
        return {"product": {"slug": "maple"}, "freshness": {"prices_stale": False},
                "dealers": [{"dealer": "Example dealer", "price_usd": 90, "checked": observed.isoformat()}]}

    coin_prices.cached_catalog.cache_clear()
    coin_prices.cached_dealer_offers.cache_clear()
    monkeypatch.setattr(coin_prices, "provider_json", bullion)
    monkeypatch.setattr(manual_holdings, "metal_quotes", quotes)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        account = await client.post(base + "/accounts/manual", headers=owner[1], json={
            "request_id": str(uuid4()), "name": "Coin collection", "kind": "investment", "currency": "USD",
            "opening_date": observed.date().isoformat(), "opening_balance": 10000,
        })
        assert account.status_code == 201, account.text
        account_id = account.json()["id"]
        path = base + f"/accounts/{account_id}/manual-holdings"
        query = path + "/coins?query=silver"
        assert [coin["slug"] for coin in (await client.get(query)).json()] == ["maple"]
        holding_url = path + "/" + str(uuid4())
        holding = await client.put(holding_url, headers=owner[1], json={
            "asset_type": "coin", "quantity": "2", "cost_basis": "40", "coin": {"catalog_slug": "maple"},
        })
        assert holding.status_code == 200, holding.text
        position = holding.json()
        assert (position["currency"], position["marketValue"], position["unrealizedPnl"]) == ("EUR", "50.00", "10.00")
        assert position["accountValue"]["amount"] == 6250
        offers = (await client.get(holding_url + "/dealer-offers")).json()
        assert offers["currency"] == "USD" and offers["offers"][0]["price"] == "90.00"
        use_identity(client, stranger)
        assert (await client.get(query)).status_code == 404
        assert (await client.get(holding_url + "/dealer-offers")).status_code == 404
        use_identity(client, owner)
        custom = await client.put(path + "/" + str(uuid4()), headers=owner[1], json={
            "asset_type": "coin", "name": "Custom gold coin", "quantity": "1",
            "coin": {"metal": "gold", "weight": "31.1034768", "unit": "g", "purity": "50"},
        })
        assert custom.status_code == 200, custom.text
        assert custom.json()["marketValue"] == "1000.00"
        assert (await client.get(custom.request.url.path + "/dealer-offers")).status_code == 404
        totals = (await client.get(path)).json()
        assert totals["cashBalance"] == 10000 and totals["holdingsValue"] == 131250
        inventory_url = base + f"/physical-assets/{account_id}/" + position["id"]
        appraisal = {"date": observed.date().isoformat(), "unit_value": "40", "active": True}
        assert (await client.put(inventory_url + "/appraisal", headers=owner[1], json=appraisal)).status_code == 204
        prices["silver"] = Decimal("30")
        manual_holdings.refresh_scheduled_quotes(factory, None)
        priced = (await client.get(inventory_url)).json()["holding"]
        assert (priced["marketValue"], priced["referenceValuation"]["marketValue"]) == ("80.00", "60.00")
        assert (await client.put(inventory_url + "/appraisal", headers=owner[1], json={**appraisal, "active": False})).status_code == 204
        totals = (await client.get(path)).json()
        assert totals["holdingsValue"] == 132500
        prices.clear()
        assert (await client.post(path + "/refresh", headers=owner[1])).status_code == 502
        assert (await client.get(path)).json()["holdingsValue"] == 132500
        with factory() as db:
            assert db.get(Account, account_id).balance == 142500
        prices["gold"] = Decimal("2000")
        presets = (await client.get(path + "/coins", params={"query": "George V"})).json()
        sovereign = await client.put(path + "/" + str(uuid4()), headers=owner[1], json={
            "asset_type": "coin", "quantity": "2", "coin": {"catalog_slug": presets[0]["slug"]},
        })
        assert sovereign.status_code == 200, sovereign.text
        assert sovereign.json()["coin"]["source"] == "royal-mint"
        assert (await client.get(sovereign.request.url.path + "/dealer-offers")).status_code == 404
    coin_prices.cached_catalog.cache_clear()
    coin_prices.cached_dealer_offers.cache_clear()


@pytest.mark.asyncio
async def test_physical_inventory_tracks_lots_values_and_private_evidence(runtime, photo_storage, monkeypatch):
    from daymark import physical_asset_records

    settings, factory = runtime
    owner = login(runtime, "asset-owner")
    outsider = login(runtime, "asset-outsider")
    base = "/api/profiles/" + owner[2]
    inventory = base + "/physical-assets"
    today = now().date()
    earlier = today - timedelta(days=7)
    headers = owner[1]
    async with api_client(create_app(settings, factory=factory, receipt_storage=photo_storage), settings.origin) as client:
        use_identity(client, owner)
        account = await client.post(base + "/accounts/manual", headers=headers, json={
            "request_id": str(uuid4()), "name": "Stash", "kind": "investment", "currency": "EUR",
            "opening_date": earlier.isoformat(), "opening_balance": 0,
        })
        assert account.status_code == 201, account.text
        account_url = base + "/accounts/" + account.json()["id"]
        holding_id = str(uuid4())
        position = {"asset_type": "watch", "name": "Mechanical watch", "quantity": "10", "unit_price": "100",
                    "cost_basis": "400", "asset": {"kind": "watch"}}
        holding_url = account_url + "/manual-holdings/" + holding_id
        holding = await client.put(holding_url, headers=headers, json=position)
        assert holding.status_code == 200, holding.text
        assert holding.json()["marketValue"] == "1000.00"
        asset, = (await client.get(inventory)).json()
        asset_url = inventory + "/" + asset["accountId"] + "/" + holding_id

        async def move(kind, quantity, amount, *, date=today, identity=None):
            response = await client.put(asset_url + "/movements/" + str(identity or uuid4()), headers=headers,
                                        json={"kind": kind, "date": date.isoformat(), "quantity": quantity, "amount": amount})
            assert response.status_code == 204, response.text

        await move("existing_purchase", "4", "120", date=earlier)
        detail = (await client.get(asset_url)).json()
        assert (detail["holding"]["quantity"], detail["holding"]["costBasis"]) == ("10", "360.00")
        request_id = uuid4()
        await move("purchase", "2", "160", identity=request_id)
        await move("purchase", "2", "160", identity=request_id)
        await move("sale", "2", "250")
        detail = (await client.get(asset_url)).json()
        assert (detail["holding"]["quantity"], detail["holding"]["costBasis"]) == ("10", "440.00")
        assert [(sale["basis"], sale["gain"]) for sale in detail["sales"]] == [("80.00", "170.00")]
        assert (await client.put(holding_url, headers=headers, json={**position, "quantity": "9"})).status_code == 409

        observed = now() + timedelta(days=1)
        monkeypatch.setattr(physical_asset_records, "now", lambda: observed)
        appraisal = {"date": earlier.isoformat(), "unit_value": "130", "active": True}
        priced = await client.put(asset_url + "/appraisal", headers=headers, json=appraisal)
        assert priced.status_code == 204, priced.text
        detail = (await client.get(asset_url)).json()
        assert detail["holding"]["referenceValuation"]["marketValue"] == "1000.00"
        assert [(row["date"], row["source"], row["value"]) for row in detail["history"]] == [
            (today.isoformat(), "recorded", "1000.00"), (observed.date().isoformat(), "appraisal", "1300.00"),
        ]
        assert (await client.get(account_url + "/manual-holdings")).json()["holdingsValue"] == 130000
        assert (await client.put(asset_url + "/appraisal", headers=headers, json={**appraisal, "active": False})).status_code == 204
        assert (await client.get(account_url + "/manual-holdings")).json()["holdingsValue"] == 100000

        with factory.begin() as db:
            saved_account = db.get(Account, asset["accountId"])
            transaction = Transaction(profile_id=owner[2], account_id=saved_account.id, item_id=saved_account.item_id,
                                      provider_id="physical-purchase-fixture", date=earlier, merchant="Watch Shop",
                                      description="Watch Shop", currency="EUR", amount=-12000, pending=False)
            db.add(transaction)
            db.flush()
            purchase_id = transaction.id
        warranty_id = str(uuid4())
        warranty = await client.put(base + "/warranties/" + warranty_id, headers=headers, json={
            "name": "Watch protection", "purchased_on": earlier.isoformat(), "price": 12000, "currency": "EUR",
            "term_length": 1, "term_unit": "year", "transaction_id": purchase_id,
        })
        assert warranty.status_code == 204, warranty.text
        results = (await client.get(inventory + "/links", params={"query": "watch"})).json()
        assert results["purchases"][0]["id"] == purchase_id and results["warranties"][0]["id"] == warranty_id
        assert (await client.put(asset_url + "/links", headers=headers, json={
            "transaction_id": purchase_id, "warranty_id": warranty_id,
        })).status_code == 204
        file_url = asset_url + "/files/" + str(uuid4())
        document = b"%PDF-1.7\n% Example appraisal"
        uploaded = await client.put(file_url, headers={**headers, "X-Daymark-Filename": "Signed%20appraisal.pdf"}, content=document)
        assert uploaded.status_code == 204, uploaded.text
        assert (await client.get(file_url)).content == document
        exported = (await client.get(inventory + "/export.csv")).text
        assert all(value in exported for value in ("Mechanical watch", "Watch Shop", "Watch protection", "Signed appraisal.pdf"))
        use_identity(client, outsider)
        assert (await client.get(file_url)).status_code == 404
        assert (await client.get(asset_url)).status_code == 404
        use_identity(client, owner)
        assert (await client.delete(file_url, headers=headers)).status_code == 204
        assert (await client.get(file_url)).status_code == 404


@pytest.mark.asyncio
async def test_eur_manual_investment_converts_usd_quotes_and_keeps_values_without_fx(runtime, monkeypatch):
    from decimal import Decimal
    from daymark import manual_holdings, market_prices
    from daymark.fx import ReferenceRates

    settings, factory = runtime
    settings = settings.model_copy(update={"finnhub_api_key": settings.plaid_client_id})
    owner = login(runtime, "eur-manual-owner")
    base = "/api/profiles/" + owner[2]
    quote_day = now().date() - timedelta(days=2)
    rate_day = quote_day - timedelta(days=1)
    rate = ReferenceRates({rate_day: {"EUR": Decimal(1), "USD": Decimal("1.25")}})
    price = Decimal("200")

    def quote():
        stamp = int(datetime.combine(quote_day, time(12), tzinfo=timezone.utc).timestamp())
        return price, stamp, quote_day

    def finnhub(endpoint, key, **query):
        assert endpoint == "search" and query["exchange"] == "US"
        return {"result": [{"symbol": "XYZ", "description": "Example listing", "type": "Common Stock"}]}

    monkeypatch.setattr(market_prices, "finnhub", finnhub)
    monkeypatch.setattr(manual_holdings, "market_quote", lambda key, symbol: quote())
    monkeypatch.setattr(manual_holdings, "current_quotes", lambda key, symbols: {symbol: quote() for symbol in symbols})
    monkeypatch.setattr(manual_holdings, "reference_rates", lambda today: rate)

    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        response = await client.post(base + "/accounts/manual", json={
            "request_id": str(uuid4()), "name": "EUR brokerage", "kind": "investment",
            "currency": "EUR", "opening_date": rate_day.isoformat(), "opening_balance": 50000,
        }, headers=owner[1])
        assert response.status_code == 201
        account = response.json()
        path = base + f"/accounts/{account['id']}/manual-holdings"
        search = await client.get(path + "/search", params={"query": "XYZ"})
        assert search.json()[0]["currency"] == "USD"
        holding = await client.put(path + "/" + str(uuid4()), json={
            "market_symbol": "XYZ", "asset_type": "equity", "quantity": "2", "cost_basis": "300",
        }, headers=owner[1])
        assert holding.status_code == 200
        assert holding.json()["currency"] == "EUR"
        assert holding.json()["marketUnit"] == "USD"
        assert holding.json()["quote"] == "160"
        assert holding.json()["marketValue"] == "320.00"
        assert holding.json()["unrealizedPnl"] == "20.00"
        assert holding.json()["fxRateDate"] == rate_day.isoformat()

        price = Decimal("220")
        quote_day += timedelta(days=1)
        manual_holdings.refresh_scheduled_quotes(factory, "fixture")
        portfolio = (await client.get(base + "/investments", params={"account": account["id"]})).json()
        assert portfolio["unrealized"] == {"EUR": "52.00"}
        rate = ReferenceRates({})
        response = await client.post(path + "/refresh", headers=owner[1])
        assert response.status_code == 502
        saved = (await client.get(path)).json()
        assert saved["cashBalance"] == 50000
        assert saved["holdings"][0]["marketValue"] == "352.00"


@pytest.mark.asyncio
async def test_primary_currency_uses_native_records_and_dated_rates(runtime, monkeypatch):
    from decimal import Decimal
    from daymark import fx

    settings, factory = runtime
    owner = login(runtime, "currency-owner")
    bank, account = refund_fixture(factory, owner)
    today = now().date()
    previous = today - timedelta(days=4)
    table = fx.ReferenceRates({
        previous: {"EUR": Decimal(1), "USD": Decimal("1.25"), "CAD": Decimal("1.50")},
        today: {"EUR": Decimal(1), "USD": Decimal("2"), "CAD": Decimal("3")},
    })
    monkeypatch.setattr(fx, "reference_rates", lambda day: table)
    with factory.begin() as db:
        transaction_id = refund_row(db, owner, bank, account, "Dated purchase", -12500, previous)
    profile = "/api/profiles/" + owner[2]
    endpoint = profile + "/transactions/" + transaction_id
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        initial = (await client.get(endpoint)).json()
        assert initial["amount"] == -12500 and initial["currency"] == "USD" and "displayValue" not in initial
        assert (await client.put("/api/preferences/currency", json={"currency": "EUR", "enabled": True})).status_code == 403
        selected = await client.put("/api/preferences/currency", json={"currency": "EUR", "enabled": True}, headers=owner[1])
        assert selected.json()["currency"] == "EUR"
        with_conversion = (await client.get(endpoint)).json()
        assert with_conversion["displayValue"] == {"amount": -10000, "currency": "EUR", "rateDate": previous.isoformat()}
        assert with_conversion["amount"] == initial["amount"] and with_conversion["date"] == previous.isoformat()

        report = await client.post(profile + "/reports/query", json={
            "start": previous.isoformat(), "end": today.isoformat(), "currency": "EUR", "convert_currency": True,
        })
        assert report.json()["current"]["spending"] == 10000
        assert report.json()["missingRateDays"] == 0

        investment = (await client.post(profile + "/accounts/manual", json={
            "request_id": str(uuid4()), "name": "EUR investments", "kind": "investment", "currency": "EUR",
            "opening_date": previous.isoformat(), "opening_balance": 0,
        }, headers=owner[1])).json()
        holding_id = str(uuid4())
        path = profile + f"/accounts/{investment['id']}/manual-holdings/{holding_id}"
        body = {"name": "Test asset", "quantity": "1", "unit_price": "160", "unit_currency": "USD"}
        recorded = (await client.put(path, json=body, headers=owner[1])).json()
        assert recorded["quote"] == "80" and recorded["currency"] == "EUR"
        assert recorded["originalValue"]["amount"] == "160" and recorded["originalValue"]["currency"] == "USD"
        assert recorded["originalValue"]["recordedAt"][:10] == today.isoformat()

        revised = (await client.put(path, json={**body, "quantity": "2"}, headers=owner[1])).json()
        assert revised["originalValue"] == recorded["originalValue"]
        assert revised["marketValue"] == "160.00"

        await client.put("/api/preferences/currency", json={"currency": "CAD", "enabled": True}, headers=owner[1])
        rerendered = (await client.get(endpoint)).json()
        assert rerendered["displayValue"] == {"amount": -15000, "currency": "CAD", "rateDate": previous.isoformat()}
        assert rerendered["amount"] == -12500 and rerendered["currency"] == "USD"
        portfolio = (await client.get(profile + "/investments")).json()
        assert portfolio["holdings"][0]["display"]["marketValue"] == "480.000000"

        await client.put("/api/preferences/currency", json={"currency": "CAD", "enabled": False}, headers=owner[1])
        assert (await client.get(endpoint)).json() == initial


def test_warranty_end_follows_the_calendar():
    assert warranty_end(date(2026, 3, 2), 1, "year") == date(2027, 3, 2)
    assert warranty_end(date(2024, 2, 29), 1, "year") == date(2025, 2, 28)
    assert warranty_end(date(2026, 8, 31), 18, "month") == date(2028, 2, 29)
    assert warranty_end(date(2026, 12, 9), 90, "day") == date(2027, 3, 9)
    assert warranty_end(date(2026, 12, 9), None, None) is None


@pytest.mark.asyncio
async def test_warranties_link_purchases_and_keep_owner_only_files(runtime, photo_storage):
    settings, factory = runtime
    owner, viewer, stranger = [login(runtime, name) for name in ("owner", "viewer", "stranger")]
    url = "/api/profiles/" + owner[2]
    with factory.begin() as db:
        purchases = []
        for identity in (owner, stranger):
            item = BankItem(profile_id=identity[2], provider_id="warranty-" + identity[2], environment="sandbox",
                            institution="Example", token_ciphertext="fixture")
            db.add(item)
            db.flush()
            account = Account(profile_id=identity[2], item_id=item.id, provider_id="account", name="Checking",
                              kind="checking", currency="USD")
            db.add(account)
            db.flush()
            row = Transaction(profile_id=identity[2], account_id=account.id, item_id=item.id, provider_id="laptop",
                              date=date(2026, 3, 2), merchant="Laptop Shop", description="Laptop Shop",
                              currency="USD", amount=-199_900, pending=False)
            db.add(row)
            db.flush()
            purchases.append(row.id)
    warranty_url = url + "/warranties/" + str(uuid4())
    document_url, photo_url, next_photo_url = [warranty_url + "/files/" + str(uuid4()) for _ in range(3)]
    body = {"name": "  Laptop ", "description": "Work laptop", "model_number": " A2442 ", "serial_number": "SN-1",
            "retailer": "Laptop Shop",
            "purchased_on": "2026-03-02", "price": 199_900, "currency": "USD", "term_length": 1, "term_unit": "year",
            "return_by": "2026-04-01", "transaction_id": purchases[0]}
    contract = b"%PDF-1.4\n% Synthetic warranty terms."
    async with api_client(create_app(settings, factory=factory, receipt_storage=photo_storage), settings.origin) as client:
        use_identity(client, owner)
        headers = owner[1]
        assert (await client.post(url + "/viewers", headers=headers, json={"email": "viewer@example.test"})).status_code == 201
        assert (await client.put(warranty_url, json=body)).status_code == 403
        assert (await client.put(warranty_url, headers=headers, json={**body, "term_unit": None})).status_code == 422
        assert (await client.put(warranty_url, headers=headers, json={**body, "currency": None})).status_code == 422
        assert (await client.put(warranty_url, headers=headers, json={**body, "return_by": "2026-03-01"})).status_code == 422
        assert (await client.put(warranty_url, headers=headers, json={**body, "purchased_on": "2999-01-01"})).status_code == 422
        assert (await client.put(warranty_url, headers=headers, json={**body, "transaction_id": purchases[1]})).status_code == 404
        assert (await client.get(url + "/warranties")).json() == []
        assert (await client.put(warranty_url, headers=headers, json=body)).status_code == 204
        receipt = (await client.post(url + "/transactions/" + purchases[0] + "/photos", headers=headers,
                                     content=receipt_fixture())).json()["id"]
        row, = (await client.get(url + "/warranties")).json()
        assert row["name"] == "Laptop" and row["serialNumber"] == "SN-1" and row["expiresOn"] == "2027-03-02"
        assert row["returnBy"] == "2026-04-01"
        assert row["transaction"] == {"id": purchases[0], "date": "2026-03-02", "merchant": "Laptop Shop",
                                      "amount": -199_900, "currency": "USD", "account": "Checking", "photos": [receipt]}
        assert row["photo"] is None and row["documents"] == []
        assert row["modelNumber"] == "A2442" and row["claimStatus"] == "none" and row["claimUpdatedAt"] is None

        claim_url = warranty_url + "/claim"
        assert (await client.put(claim_url, json={"status": "filed"})).status_code == 403
        assert (await client.put(claim_url, headers=headers, json={"status": "lost"})).status_code == 422
        assert (await client.put(url + "/warranties/" + str(uuid4()) + "/claim", headers=headers,
                                 json={"status": "filed"})).status_code == 404
        assert (await client.put(claim_url, headers=headers, json={"status": "awaiting_refund"})).status_code == 204
        row, = (await client.get(url + "/warranties")).json()
        assert row["claimStatus"] == "awaiting_refund" and row["claimUpdatedAt"].startswith("20")
        assert (await client.put(claim_url, headers=headers, json={"status": "none"})).status_code == 204
        assert (await client.get(url + "/warranties")).json()[0]["claimUpdatedAt"] is None
        assert (await client.put(claim_url, headers=headers, json={"status": "refunded"})).status_code == 204

        named = {**headers, "X-Daymark-Filename": "Warranty%20terms.pdf"}
        assert (await client.put(document_url, headers=named, content=b"<html>")).status_code == 422
        assert (await client.put(document_url, headers=named, content=contract)).status_code == 204
        assert (await client.put(document_url, headers=named, content=contract)).status_code == 204
        pictured = {**headers, "X-Daymark-Filename": "laptop.png"}
        assert (await client.put(photo_url, headers=pictured, params={"kind": "photo"}, content=contract)).status_code == 422
        assert (await client.put(photo_url, headers=pictured, params={"kind": "photo"}, content=receipt_fixture())).status_code == 204
        with factory() as db:
            first_photo = db.scalar(select(WarrantyFile.object_key).where(WarrantyFile.kind == "photo"))
        assert (await client.put(next_photo_url, headers=pictured, params={"kind": "photo"}, content=receipt_fixture())).status_code == 204
        with factory() as db:
            assert db.get(ReceiptObject, first_photo) is None
            keys = list(db.scalars(select(WarrantyFile.object_key)))
        assert len(keys) == 2
        row, = (await client.get(url + "/warranties")).json()
        assert row["photo"] == next_photo_url.rsplit("/", 1)[1]
        assert row["documents"] == [{"id": document_url.rsplit("/", 1)[1], "name": "Warranty terms.pdf",
                                     "contentType": "application/pdf"}]
        download = await client.get(document_url)
        assert download.content == contract and download.headers["content-disposition"].startswith("attachment")
        picture = await client.get(next_photo_url)
        assert picture.headers["content-type"] == "image/jpeg" and picture.headers["content-disposition"].startswith("inline")
        assert picture.content == receipt_image(receipt_fixture())
        assert (await client.get(photo_url)).status_code == 404

        assert (await client.put(warranty_url, headers=headers, json={
            "name": "Laptop", "purchased_on": "2024-02-29", "term_length": 1, "term_unit": "year"})).status_code == 204
        row, = (await client.get(url + "/warranties")).json()
        assert row["expiresOn"] == "2025-02-28" and row["transaction"] is None and row["price"] is None
        # Editing the product leaves its claim where it stands.
        assert row["claimStatus"] == "refunded" and row["modelNumber"] == ""
        assert (await client.put(warranty_url, headers=headers, json=body | {"term_length": None, "term_unit": None})).status_code == 204
        assert (await client.get(url + "/warranties")).json()[0]["expiresOn"] is None

        use_identity(client, viewer)
        assert (await client.get(url + "/warranties")).status_code == 403
        assert (await client.get(document_url)).status_code == 403
        assert (await client.delete(warranty_url, headers=viewer[1])).status_code == 403
        assert (await client.put(warranty_url + "/claim", headers=viewer[1], json={"status": "filed"})).status_code == 403

        use_identity(client, owner)
        with factory.begin() as db:
            db.delete(db.get(Transaction, purchases[0]))
        row, = (await client.get(url + "/warranties")).json()
        assert row["transaction"] is None and row["name"] == "Laptop"
        assert (await client.delete(document_url, headers=headers)).status_code == 204
        assert (await client.get(document_url)).status_code == 404
        assert (await client.delete(warranty_url, headers=headers)).status_code == 204
        assert (await client.delete(warranty_url, headers=headers)).status_code == 204
        assert (await client.get(url + "/warranties")).json() == []
        with factory() as db:
            assert all(db.get(ReceiptObject, key) is None for key in keys)


class FakeMailServer:
    """Replaces smtplib.SMTP and SMTP_SSL and records each session, so no test opens a socket."""

    def __init__(self, monkeypatch):
        import smtplib

        self.sessions, self.bad_passwords, self.refused, self.down = [], set(), set(), False
        server = self

        class Client:
            implicit_tls = False

            def __init__(self, host, port, timeout=None, context=None):
                if server.down:
                    raise ConnectionRefusedError("fixture mail server is down")
                assert not self.implicit_tls or context is not None
                self.record = {"host": host, "port": port, "timeout": timeout, "tls": self.implicit_tls,
                               "starttls": False, "login": None, "messages": [], "closed": False}
                server.sessions.append(self.record)

            def starttls(self, context=None):
                assert context is not None
                self.record["starttls"] = True

            def ehlo_or_helo_if_needed(self):
                pass

            def login(self, username, password):
                self.record["login"] = (username, password)
                if password in server.bad_passwords:
                    raise smtplib.SMTPAuthenticationError(535, b"refused " + password.encode())

            def send_message(self, message):
                if message["To"] in server.refused:
                    raise smtplib.SMTPRecipientsRefused({message["To"]: (550, b"mailbox unavailable")})
                self.record["messages"].append(message)

            def close(self):
                self.record["closed"] = True

            def __enter__(self):
                return self

            def __exit__(self, *error):
                self.close()

        monkeypatch.setattr(smtplib, "SMTP", Client)
        monkeypatch.setattr(smtplib, "SMTP_SSL", type("SecureClient", (Client,), {"implicit_tls": True}))

    @property
    def messages(self):
        return [(session["host"], message) for session in self.sessions for message in session["messages"]]


def test_account_emails_wait_for_verification_and_retry_delivery(runtime, monkeypatch):
    from daymark.account_email import deliver_account_emails
    from daymark.db import AccountEmail

    settings, factory = runtime
    settings = settings.model_copy(update={
        "broker_url": SecretStr("redis://127.0.0.1:6379/0"),
        "smtp_host": "smtp.example.test", "smtp_sender_email": "daymark@example.test",
    })
    claims = {"iss": settings.oidc_issuer, "sub": "new-user", "email": "registered@example.test"}
    with factory.begin() as db:
        create_session(db, settings, {**claims, "email_verified": False}, queue_email=True)
        assert db.scalar(select(AccountEmail)) is None
    mail = FakeMailServer(monkeypatch)
    mail.down = True
    with factory.begin() as db:
        create_session(db, settings, {**claims, "email_verified": True}, queue_email=True)
    deliver_account_emails(factory, settings)
    with factory.begin() as db:
        pending = db.scalar(select(AccountEmail))
        assert pending.welcome
        pending.next_attempt_at = now() - timedelta(seconds=1)
    mail.down = False
    deliver_account_emails(factory, settings)
    deliver_account_emails(factory, settings)
    assert [message["Subject"] for _, message in mail.messages] == ["Welcome to Daymark"]
    assert mail.messages[0][1]["To"] == claims["email"]
    assert claims["email"] in mail.messages[0][1].get_content()

    with factory.begin() as db:
        create_session(db, settings, {**claims, "email_verified": True}, queue_email=True)
        create_session(db, settings, {**claims, "email": "updated@example.test", "email_verified": True}, queue_email=True)
    deliver_account_emails(factory, settings)
    assert [(message["Subject"], message["To"]) for _, message in mail.messages] == [
        ("Welcome to Daymark", claims["email"]), ("New sign-in to Daymark", "updated@example.test"),
    ]
    with factory.begin() as db:
        assert db.scalar(select(AccountEmail)) is None


def test_password_recovery_uses_the_configured_identity_provider(runtime):
    settings, _ = runtime
    assert settings.oidc_flow_url(None) is None
    assert settings.oidc_flow_url("/if/flow/daymark-recovery/") == "https://auth.example.test/if/flow/daymark-recovery/"


def test_smtp_environment_settings_follow_the_validation_rules():
    from pydantic import ValidationError

    base = {
        "_env_file": None, "session_secret": "test-fixture-credentials-are-not-secrets",
        "encryption_key": Fernet.generate_key().decode(), "oidc_client_id": "example-client",
        "oidc_issuer": "https://auth.example.test/application/o/daymark/", "oidc_client_secret": "example-client-secret",
    }
    smtp = {"smtp_host": "smtp.example.test", "smtp_sender_email": "daymark@example.test"}
    unset = Settings(**base)
    assert (unset.smtp_host, unset.smtp_port, unset.smtp_security) == (None, 587, "starttls")
    assert Settings(**base, **smtp).smtp_password is None
    secure = Settings(**base, **smtp, smtp_username="mailer", smtp_password="fixture-password",
                      smtp_security="tls", smtp_port=465)
    assert secure.smtp_password.get_secret_value() == "fixture-password" and "fixture-password" not in repr(secure)
    for host in ("localhost", "127.0.0.1", "::1"):
        assert Settings(**base, **smtp | {"smtp_host": host}, smtp_security="none", smtp_port=25).smtp_port == 25
    for invalid in (
        {"smtp_host": "smtp.example.test"}, {"smtp_sender_email": "daymark@example.test"},
        smtp | {"smtp_username": "mailer"}, smtp | {"smtp_password": "fixture-password"},
        smtp | {"smtp_security": "none"}, smtp | {"smtp_security": "ssl"},
        smtp | {"smtp_port": 0}, smtp | {"smtp_port": 65536},
        smtp | {"smtp_host": "smtp example"}, smtp | {"smtp_sender_email": "Daymark <daymark@example.test>"},
    ):
        with pytest.raises(ValidationError):
            Settings(**base, **invalid)


def test_server_smtp_uses_a_private_ca_for_a_no_send_authentication(runtime, monkeypatch):
    from unittest.mock import Mock
    from daymark import email_delivery

    settings, _ = runtime
    settings = settings.model_copy(update={
        "smtp_host": "smtp.example.test", "smtp_port": 465, "smtp_security": "tls",
        "smtp_sender_email": "daymark@example.test", "smtp_username": "daymark",
        "smtp_password": SecretStr("fixture-password"), "smtp_ca_bundle": "/run/daymark/private-ca.crt",
    })
    mail = FakeMailServer(monkeypatch)
    context = Mock()
    monkeypatch.setattr(email_delivery.ssl, "create_default_context", lambda: context)
    config = email_delivery.server_smtp(settings)
    email_delivery.verify_smtp(config)
    context.load_verify_locations.assert_called_once_with(cafile="/run/daymark/private-ca.crt")
    assert mail.sessions[0]["tls"]
    assert mail.sessions[0]["login"] == ("daymark", "fixture-password")
    assert not mail.messages and "fixture-password" not in repr(config)


@pytest.mark.asyncio
async def test_admin_email_settings_are_protected_verified_and_override_the_environment(runtime, monkeypatch):
    from daymark.db import InstanceSecret

    settings, factory = runtime
    settings = settings.model_copy(update={
        "broker_url": SecretStr("redis://127.0.0.1:6379/0"), "smtp_host": "smtp.server.test",
        "smtp_sender_email": "server@example.test", "smtp_username": "server-user",
        "smtp_password": SecretStr("server-fixture-password"),
    })
    owner = login(runtime, "mail-owner")
    admin = login(runtime, "mail-admin", daymark_admin=True)
    mail = FakeMailServer(monkeypatch)
    password = "saved-fixture-password"
    body = {"host": "smtp.saved.test", "port": 465, "security": "tls", "username": "saved-user",
            "password": password, "sender": "saved@example.test"}
    url = "/api/admin/email"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        seen = []

        async def call(method, path, headers=admin[1], **options):
            response = await client.request(method, path, headers=headers, **options)
            seen.append(response.text)
            return response

        async def email():
            return (await call("GET", "/api/admin/settings", headers=None)).json()["email"]

        assert (await call("PUT", url, json=body)).status_code == 401
        use_identity(client, owner)
        assert (await call("GET", "/api/admin/settings", headers=None)).status_code == 403
        assert (await call("PUT", url, headers=owner[1], json=body)).status_code == 403
        assert (await call("DELETE", url, headers=owner[1])).status_code == 403
        assert (await call("POST", url + "/test", headers=owner[1])).status_code == 403
        use_identity(client, admin)
        for method, path in (("PUT", url), ("DELETE", url), ("POST", url + "/test")):
            assert (await call(method, path, headers=None, json=body)).status_code == 403
        assert mail.sessions == []

        server = {"source": "server", "host": "smtp.server.test", "port": 587, "username": "server-user",
                  "sender": "server@example.test", "security": "starttls", "hasPassword": True, "workerAvailable": True}
        assert await email() == server
        notices = f"/api/profiles/{admin[2]}/notifications"
        assert (await call("GET", notices, headers=None)).json()["emailAvailable"] is True

        for invalid in (
            body | {"security": "none"}, body | {"port": 0}, body | {"port": "465"}, body | {"host": ""},
            body | {"sender": "saved@example.test\r\nBcc: other@example.test"}, body | {"username": ""},
            body | {"password": ""}, body | {"host": ["smtp.saved.test"]}, ["not", "an", "object"],
        ):
            assert (await call("PUT", url, json=invalid)).status_code == 422
        assert (await call("PUT", url, json=body | {"host": "h" * 5000})).status_code == 413
        assert mail.sessions == []

        mail.bad_passwords.add(password)
        refused = await call("PUT", url, json=body)
        assert refused.status_code == 502 and "refused" not in refused.text
        mail.bad_passwords.clear()
        mail.down = True
        assert (await call("PUT", url, json=body)).status_code == 502
        mail.down = False
        with factory() as db:
            assert db.get(InstanceSecret, "smtp_config") is None
        assert await email() == server

        assert (await call("PUT", url, json=body)).status_code == 204
        assert mail.sessions[-1] == {"host": "smtp.saved.test", "port": 465, "timeout": 10, "tls": True,
                                     "starttls": False, "login": ("saved-user", password), "messages": [], "closed": True}
        with factory() as db:
            encrypted = db.get(InstanceSecret, "smtp_config").ciphertext
            assert password not in encrypted and "smtp.saved.test" not in encrypted
            stored = json.loads(Fernet(settings.encryption_key.get_secret_value()).decrypt(encrypted.encode()))
            assert stored == body
        saved = {"source": "daymark", "host": "smtp.saved.test", "port": 465, "username": "saved-user",
                 "sender": "saved@example.test", "security": "tls", "hasPassword": True, "workerAvailable": True}
        assert await email() == saved

        # An empty password keeps the stored one for the same host and username, and for nothing else.
        assert (await call("PUT", url, json=body | {"password": "", "username": "another-user"})).status_code == 422
        assert (await call("PUT", url, json=body | {"password": "", "host": "smtp.other.test"})).status_code == 422
        assert (await call("PUT", url, json=body | {"password": "", "port": 587, "security": "starttls"})).status_code == 204
        assert mail.sessions[-1] == {
            "host": "smtp.saved.test", "port": 587, "timeout": 10, "tls": False, "starttls": True,
            "login": ("saved-user", password), "messages": [], "closed": True}
        assert await email() == saved | {"port": 587, "security": "starttls"}

        assert (await call("POST", url + "/test")).status_code == 204
        host, message = mail.messages[-1]
        assert host == "smtp.saved.test" and message["To"] == "mail-admin@example.test"
        assert message["From"] == "Daymark <saved@example.test>" and message["Subject"] == "Daymark test email"
        mail.refused.add("mail-admin@example.test")
        rejected = await call("POST", url + "/test")
        assert rejected.status_code == 502 and "mailbox" not in rejected.text
        mail.refused.clear()

        assert (await call("DELETE", url)).status_code == 204
        assert (await call("DELETE", url)).status_code == 204
        assert await email() == server
        assert (await call("POST", url + "/test")).status_code == 204
        assert mail.sessions[-1]["login"] == ("server-user", "server-fixture-password")
        assert mail.messages[-1][0] == "smtp.server.test" and len(mail.messages) == 2

        nameless = login(runtime, "mail-admin-without-address", daymark_admin=True, email_verified=False)
        use_identity(client, nameless)
        assert (await call("POST", url + "/test", headers=nameless[1])).status_code == 409
        assert len(mail.messages) == 2
        assert not any(secret in text for text in seen for secret in (password, "server-fixture-password"))

    async with api_client(create_app(runtime[0], factory=factory), settings.origin) as client:
        use_identity(client, admin)
        status = (await client.get("/api/admin/settings")).json()["email"]
        assert status["source"] is None and status["workerAvailable"] is False
        assert (await client.post(url + "/test", headers=admin[1])).status_code == 409


@pytest.mark.asyncio
async def test_notification_email_is_sent_by_saved_smtp_then_server_smtp_then_brevo(runtime, monkeypatch):
    from daymark.db import NotificationPreferences
    from daymark.email_delivery import SmtpConfig, save_smtp
    from daymark.notifications import deliver_notifications

    base, factory = runtime
    brevo = base.model_copy(update={
        "broker_url": SecretStr("redis://127.0.0.1:6379/0"), "brevo_api_key": SecretStr("brevo-fixture-key"),
        "brevo_sender_email": "brevo@example.test",
    })
    server = brevo.model_copy(update={"smtp_host": "smtp.server.test", "smtp_sender_email": "server@example.test"})
    first, second = sorted((login(runtime, name) for name in ("notice-one", "notice-two")), key=lambda row: row[2])
    emails = {}
    with factory.begin() as db:
        for identity in (first, second):
            emails[identity[2]] = db.get(User, identity[3]).email
    mail = FakeMailServer(monkeypatch)
    posts = []

    def post(_client, address, **request):
        posts.append((address, request))
        return httpx.Response(201, request=httpx.Request("POST", address))

    monkeypatch.setattr(httpx.Client, "post", post)

    def reconnect(profile_id, key):
        with factory.begin() as db:
            db.add(BankItem(profile_id=profile_id, environment="sandbox", provider_id=key, token_ciphertext="fixture",
                            institution="Synthetic Bank", status="reconnect"))

    def preferences(profile_id):
        with factory() as db:
            row = db.get(NotificationPreferences, profile_id)
            return len(row.sent_alerts), row.last_digest_on

    reconnect(first[2], "notice-a")
    async with api_client(create_app(base, factory=factory), base.origin) as client:
        use_identity(client, first)
        path = f"/api/profiles/{first[2]}/notifications"
        assert (await client.get(path)).json()["emailAvailable"] is False
        assert (await client.put(path, headers=first[1], json={"digest": False, "alerts": True})).status_code == 409
    async with api_client(create_app(brevo, factory=factory), brevo.origin) as client:
        use_identity(client, first)
        assert (await client.get(path)).json()["emailAvailable"] is True
        assert (await client.put(path, headers=first[1], json={"digest": False, "alerts": True})).status_code == 204

    # Only Brevo is configured: delivery is unchanged.
    deliver_notifications(factory, brevo)
    deliver_notifications(factory, brevo)
    (address, request), = posts
    assert address == "https://api.brevo.com/v3/smtp/email" and request["headers"] == {"api-key": "brevo-fixture-key"}
    text = "Bank connection needs attention: 1\n\nOpen Daymark to review: http://127.0.0.1:4200/settings/notifications"
    assert request["json"] == {
        "sender": {"name": "Daymark", "email": "brevo@example.test"}, "to": [{"email": emails[first[2]]}],
        "subject": "Daymark alerts", "textContent": text, "headers": request["json"]["headers"],
    }
    assert len(request["json"]["headers"]["IdempotencyKey"]) == 64
    assert preferences(first[2]) == (1, None) and mail.sessions == []

    # Server SMTP takes over from Brevo, and a refused message leaves that profile to be retried.
    reconnect(first[2], "notice-b")
    reconnect(second[2], "notice-c")
    with factory.begin() as db:
        db.add(NotificationPreferences(profile_id=second[2], digest_enabled=True, alerts_enabled=True))
    mail.refused.add(emails[first[2]])
    deliver_notifications(factory, server)
    (host, message), = mail.messages
    assert host == "smtp.server.test" and message["To"] == emails[second[2]]
    assert message["From"] == "Daymark <server@example.test>" and message["Subject"] == "Your Daymark digest"
    assert message.get_content() == text + "\n"
    assert all(session["starttls"] and session["login"] is None and session["closed"] and session["timeout"] == 10
               for session in mail.sessions) and len(mail.sessions) == 2
    assert preferences(first[2]) == (1, None) and preferences(second[2]) == (1, now().date())
    mail.refused.clear()

    # A configuration saved in Daymark takes precedence over the environment, without a restart.
    with factory.begin() as db:
        save_smtp(db, server, SmtpConfig(host="smtp.saved.test", port=465, security="tls", username="saved-user",
                                         password="saved-fixture-password", sender="saved@example.test"))
    deliver_notifications(factory, server)
    host, message = mail.messages[-1]
    assert host == "smtp.saved.test" and message["To"] == emails[first[2]] and message["Subject"] == "Daymark alerts"
    assert message.get_content() == text + "\n"
    assert mail.sessions[-1]["tls"] and mail.sessions[-1]["login"] == ("saved-user", "saved-fixture-password")
    assert preferences(first[2]) == (2, None) and len(mail.messages) == 2

    # Nothing new to report, and no worker means no delivery.
    deliver_notifications(factory, server)
    reconnect(first[2], "notice-d")
    deliver_notifications(factory, server.model_copy(update={"broker_url": None}))
    assert len(mail.messages) == 2 and len(posts) == 1



def test_tax_year_follows_each_places_start_day():
    from daymark.db import TaxPlace
    from daymark.taxes import first_tax_year, income_type, tax_year

    assert tax_year(TaxPlace(year_start="01-01"), 2025) == (date(2025, 1, 1), date(2025, 12, 31))
    assert tax_year(TaxPlace(year_start="04-06"), 2027) == (date(2027, 4, 6), date(2028, 4, 5))
    assert income_type(None, "Paychecks", "Renamed") == "employment" and income_type(None, None, "Rendas") == "rental"
    assert income_type(None, None, "Consulting") == "other" and income_type("dividends", "Paychecks", "Rendas") == "dividends"
    # A hint matches the start of a word, never the middle of another one.
    assert [income_type(None, None, name) for name in ("Current account interest", "Parent support", "Apprenticeship")] == [
        "interest", "other", "other"]
    assert income_type(None, None, "Flat rental") == "rental" and income_type(None, None, "Juros") == "interest"
    # A record from before a place's start day belongs to the tax year that began the year before.
    uk, us = TaxPlace(year_start="04-06"), TaxPlace(year_start="01-01")
    assert first_tax_year([us, uk], date(2024, 2, 10)) == 2023 and first_tax_year([us, uk], date(2024, 4, 6)) == 2024
    assert first_tax_year([us], date(2024, 2, 10)) == 2024 == first_tax_year([], date(2024, 2, 10))
    assert first_tax_year([uk], None) is None


@pytest.mark.asyncio
async def test_tax_places_total_income_and_realized_results_in_their_own_currency(runtime, monkeypatch):
    from decimal import Decimal

    from daymark import fx
    from daymark.db import InvestmentSnapshot, InvestmentTrade, TaxRule

    settings, factory = runtime
    owner, viewer, stranger = [login(runtime, name) for name in ("tax-owner", "tax-viewer", "tax-stranger")]
    rated = [date(2025, 3, 10), date(2025, 4, 1), date(2025, 5, 2), date(2025, 6, 2), date(2025, 7, 1)]
    table = fx.ReferenceRates({day: {"EUR": Decimal(1), "USD": Decimal("1.25")} for day in rated})
    monkeypatch.setattr(fx, "reference_rates", lambda today: table)
    ids = {}
    with factory.begin() as db:
        bank = BankItem(profile_id=owner[2], environment="sandbox", provider_id="tax-bank", institution="Synthetic Bank",
                        token_ciphertext="fixture-data")
        broker = BankItem(profile_id=owner[2], environment="ibkr", provider_id="tax-broker", institution="Sample Broker",
                          token_ciphertext="fixture-data")
        db.add_all([bank, broker])
        db.flush()
        for key, item, kind, currency, country in (("us", bank, "checking", "USD", "US"), ("pt", bank, "checking", "EUR", "PT"),
                                                   ("broker", broker, "investment", "USD", None)):
            account = Account(profile_id=owner[2], item_id=item.id, provider_id=key, name=key, kind=kind,
                              currency=currency, balance=0, country=country)
            db.add(account)
            db.flush()
            ids[key] = account.id
        categories = {row.automatic_key: row.id for row in db.scalars(select(Category).where(
            Category.profile_id == owner[2], Category.automatic_key.in_(("Paychecks", "Interest", "Groceries"))))}
        rental = Category(profile_id=owner[2], name="Rental income", kind="income")
        db.add(rental)
        db.flush()
        ids["rental"] = rental.id
        for key, account, day, amount, currency, category, pending in (
            ("pay", "us", rated[0], 500000, "USD", categories["Paychecks"], False),
            ("earlier", "us", date(2024, 12, 31), 400000, "USD", categories["Paychecks"], False),
            ("pending", "us", rated[0], 300000, "USD", categories["Paychecks"], True),
            ("interest", "pt", rated[3], 1000, "EUR", categories["Interest"], False),
            ("unrated", "pt", date(2025, 9, 1), 700, "EUR", categories["Interest"], False),
            ("rent", "us", rated[4], 80000, "EUR", rental.id, False),
            ("deposit", "us", rated[1], 2500, "USD", None, False),
            ("refund", "us", rated[1], 1500, "USD", categories["Groceries"], False),
        ):
            row = Transaction(profile_id=owner[2], account_id=ids[account], item_id=bank.id, provider_id=key, date=day,
                              merchant=key, description=key, amount=amount, currency=currency, pending=pending,
                              category_id=category)
            db.add(row)
            db.flush()
            ids[key] = row.id
        for key, day, side, result in (("gain", rated[1], "SELL", "100.00"), ("loss", rated[2], "SELL", "-40.00"),
                                       ("open", rated[1], "BUY", "0"), ("unknown", rated[2], "SELL", None)):
            # The broker's closed lot dates the gain. The loss has no purchase on record.
            lots = {"lots": [{"opened": "2023-01-05", "quantity": "10", "realizedPnl": result}]} if key == "gain" else {}
            db.add(InvestmentTrade(profile_id=owner[2], account_id=ids["broker"], provider_id=key, date=day, details={
                "id": key, "symbol": "SAMPLE", "description": "Sample Fund", "currency": "USD", "side": side,
                "quantity": "10", "price": "12", "netCash": None, "realizedPnl": result, "statementDate": "2025-12-31",
                **lots}))
        db.add(InvestmentSnapshot(profile_id=owner[2], account_id=ids["broker"], trades_through=date(2025, 6, 30)))

    profile = f"/api/profiles/{owner[2]}"
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.get(profile + "/taxes?year=2025")).json() == {"year": 2025, "firstYear": 2024, "places": []}
        places = {}
        for country, currency, scope in (("US", "USD", "worldwide"), ("PT", "EUR", "source")):
            created = await client.post(profile + "/tax-places", headers=owner[1],
                                        json={"country": country, "currency": currency, "scope": scope})
            assert created.status_code == 201 and created.json()["yearStart"] == "01-01"
            places[country] = created.json()["id"]
        place = {"country": "US", "currency": "USD", "scope": "source"}
        assert (await client.post(profile + "/tax-places", headers=owner[1], json=place)).status_code == 409
        for change in ({"country": "GB", "currency": "XXX"}, {"country": "GB", "year_start": "02-30"}, {"country": "gb"}):
            assert (await client.post(profile + "/tax-places", headers=owner[1], json={**place, **change})).status_code == 422

        async def totals():
            data = (await client.get(profile + "/taxes?year=2025")).json()
            return {row["country"]: row for row in data["places"]}

        report = await totals()
        us, pt = report["US"], report["PT"]
        assert (us["start"], us["end"], us["currency"]) == ("2025-01-01", "2025-12-31", "USD")
        # The worldwide place converts euro income at each date's rate and leaves out the line with no rate.
        assert us["income"]["total"] == 500000 + 1250 + 100000
        assert [(group["type"], group["total"]) for group in us["income"]["types"]] == [
            ("employment", 500000), ("interest", 1250), ("rental", 100000)]
        assert us["income"]["types"][0]["categories"] == [
            {"id": categories["Paychecks"], "name": "Paychecks", "total": 500000, "count": 1}]
        assert us["gains"] == {"gains": 10000, "losses": -4000, "net": 6000, "trades": 2, "estimated": False, "accounts": [
            {"id": ids["broker"], "name": "broker", "gains": 10000, "losses": -4000, "net": 6000, "trades": 2, "estimated": False}],
            # Held for more than a year, so long-term in the United States. The loss could not be dated.
            "terms": {"long": 10000, "short": 0, "unknownGains": 0, "unknownLosses": -4000, "unknownTrades": 1,
                      "moreThanYears": 1}}
        assert us["gaps"] == {"unassignedAccounts": [], "uncategorized": {"count": 1, "total": 2500}, "missingRates": 1,
                              "unreportedSales": 1, "tradesThrough": [
                                  {"id": ids["broker"], "name": "broker", "through": "2025-06-30"}]}
        # The local-only place counts the Portuguese account and flags the account with no country.
        assert pt["income"]["total"] == 1700 and pt["gains"]["trades"] == 0 and pt["gains"]["terms"] is None
        assert pt["gaps"]["unassignedAccounts"] == [{"id": ids["broker"], "name": "broker"}]
        assert pt["gaps"]["uncategorized"] == {"count": 0, "total": 0} and pt["gaps"]["tradesThrough"] == []

        # The 2025 standard deduction covers this investment income until the owner adds their wages.
        assert us["estimate"]["covered"] == {"kinds": ["interest", "dividends", "rental", "gains"], "total": 107250}
        assert [(way["id"], way["total"]) for way in us["estimate"]["scenarios"]] == [("low", 0), ("high", 0)]
        # A non-resident pays Portugal's flat rate: 17.00 of interest at 28%.
        assert pt["estimate"]["scenarios"] == [{"id": "flat", "label": "Flat rates (taxas especiais)", "total": 476, "lines": [
            {"label": "Interest, dividends and gains at 28%", "base": 1700, "tax": 476}]}]
        answers = f"{profile}/tax-places/{places['US']}/estimate?year=2025"
        for wrong in ({"status": "widowed"}, {"other_income": -1}, {"other_income": True}, {"residence": "resident"}):
            assert (await client.put(answers, headers=owner[1], json={"answers": wrong})).status_code == 422
        assert (await client.put(answers, headers=owner[1], json={"answers": {"other_income": 9000000}})).status_code == 204
        assert (await client.put(answers, headers=owner[1], json={"answers": {"status": "joint"}})).status_code == 204
        # Joint filers with 90,000 of wages are in the 12% bracket: 1,012.50 x 12%. The long-term gain, less the loss
        # wherever it falls, is taxed at 0%.
        estimated = (await totals())["US"]["estimate"]
        assert [(way["id"], way["total"]) for way in estimated["scenarios"]] == [("low", 12150), ("high", 12150)]
        assert [(field["id"], field["value"], field["answered"]) for field in estimated["inputs"]] == [
            ("status", "joint", True), ("other_income", 9000000, True)]
        # A country without rates still gets its totals, and has no questions to answer.
        denmark = (await client.post(profile + "/tax-places", headers=owner[1],
                                     json={"country": "DK", "currency": "DKK", "scope": "worldwide"})).json()["id"]
        assert (await totals())["DK"]["estimate"] == {"available": False, "reason": "country"}
        assert (await client.put(f"{profile}/tax-places/{denmark}/estimate?year=2025", headers=owner[1],
                                 json={"answers": {}})).status_code == 404
        # Editing a place keeps its answers. Another country asks other questions, so moving the place there clears them.
        home = {"country": "US", "currency": "USD", "scope": "worldwide"}
        for change, kept in (({}, True), ({"country": "CA", "currency": "CAD"}, None), ({}, False)):
            assert (await client.put(f"{profile}/tax-places/{places['US']}", headers=owner[1],
                                     json={**home, **change})).status_code == 200
            if kept is not None:
                assert (await totals())["US"]["estimate"]["inputs"][0]["answered"] is kept
        assert (await client.delete(f"{profile}/tax-places/{denmark}", headers=owner[1])).status_code == 204

        async def rule(country, subject, key, included, status=204):
            response = await client.put(f"{profile}/tax-places/{places[country]}/rules", headers=owner[1],
                                        json={"subject": subject, "subject_id": key, "included": included})
            assert response.status_code == status

        await rule("PT", "category", ids["rental"], True)
        await rule("PT", "account", ids["broker"], True)
        await rule("US", "transaction", ids["pay"], False)
        await rule("US", "account", str(uuid4()), True, 404)
        report = await totals()
        assert report["PT"]["income"]["total"] == 1700 + 80000
        assert report["PT"]["gains"] == {"gains": 8000, "losses": -3200, "net": 4800, "trades": 2, "estimated": True, "accounts": [
            {"id": ids["broker"], "name": "broker", "gains": 8000, "losses": -3200, "net": 4800, "trades": 2, "estimated": True}],
            "terms": None}
        assert report["PT"]["gaps"]["unassignedAccounts"] == [] and report["PT"]["gaps"]["unreportedSales"] == 1
        assert report["US"]["income"]["total"] == 1250 + 100000 and report["US"]["income"]["leftOut"] == 1
        left_out = (await client.get(f"{profile}/taxes/{places['US']}/items?year=2025&included=false")).json()["items"]
        assert [(row["id"], row["decidedBy"]) for row in left_out] == [(ids["pay"], "transaction")]

        listed = (await client.get(profile + "/tax-places")).json()
        assert [row["country"] for row in listed["places"]] == ["US", "PT"] and "EUR" in listed["currencies"]
        assert sorted((row["subject"], row["included"]) for row in listed["rules"]) == [("account", True), ("category", True)]
        paychecks = (await client.get(f"{profile}/taxes/{places['US']}/items?year=2025&category={categories['Paychecks']}")).json()
        assert paychecks["currency"] == "USD" and not paychecks["truncated"]
        assert [(row["id"], row["amount"], row["included"], row["decidedBy"], row["rule"]) for row in paychecks["items"]] == [
            (ids["pay"], 500000, False, "transaction", False)]
        trades = (await client.get(f"{profile}/taxes/{places['PT']}/items?year=2025&section=gains")).json()["items"]
        assert [(row["id"], row["original"], row["currency"], row["amount"], row["detail"]) for row in trades] == [
            ("gain", 10000, "USD", 8000, "Sell 10"), ("loss", -4000, "USD", -3200, "Sell 10")]
        # Every place shows when a sale's shares were bought. Only a place with a long-term rule names the term.
        assert [(row["acquired"], row["matchedBy"], row.get("term")) for row in trades] == [
            (["2023-01-05", "2023-01-05"], "broker", None), (None, None, None)]
        dated = (await client.get(f"{profile}/taxes/{places['US']}/items?year=2025&section=gains")).json()["items"]
        assert [(row["id"], row["term"], row.get("longTerm")) for row in dated] == [("gain", "long", 10000), ("loss", "unknown", None)]
        deposits = (await client.get(f"{profile}/taxes/{places['US']}/items?year=2025&section=uncategorized")).json()["items"]
        assert [row["id"] for row in deposits] == [ids["deposit"]]

        # The owner's choice of income type wins over the type picked from the category's name.
        kinds = {row["categoryId"]: (row["chosen"], row["automatic"]) for row in listed["incomeTypes"]}
        assert kinds[ids["rental"]] == (None, "rental") and kinds[categories["Paychecks"]] == (None, "employment")
        assert categories["Groceries"] not in kinds

        async def kind(category, value, status=204):
            response = await client.put(f"{profile}/categories/{category}/tax-type", headers=owner[1], json={"type": value})
            assert response.status_code == status

        await kind(ids["rental"], "other")
        await kind(ids["rental"], "wages", 422)
        await kind(categories["Groceries"], "other", 404)
        assert [(group["type"], group["total"]) for group in (await totals())["US"]["income"]["types"]] == [
            ("interest", 1250), ("other", 100000)]
        chosen = {row["categoryId"]: (row["chosen"], row["automatic"])
                  for row in (await client.get(profile + "/tax-places")).json()["incomeTypes"]}
        assert chosen[ids["rental"]] == ("other", "rental")
        await kind(ids["rental"], None)
        assert (await totals())["US"]["income"]["types"][-1]["type"] == "rental"

        await rule("US", "transaction", ids["pay"], None)
        assert (await totals())["US"]["income"]["total"] == 500000 + 1250 + 100000
        country = await client.put(f"{profile}/accounts/{ids['broker']}/country", headers=owner[1], json={"country": "PT"})
        assert country.status_code == 200 and country.json()["country"] == "PT"
        assert (await client.put(f"{profile}/accounts/{ids['broker']}/country", headers=owner[1],
                                 json={"country": "Portugal"})).status_code == 422

        exported = await client.get(f"{profile}/taxes/{places['PT']}/export.csv?year=2025")
        assert exported.headers["content-disposition"] == 'attachment; filename="daymark-taxes-PT-2025.csv"'
        lines = list(csv.reader(StringIO(exported.text)))
        assert lines[0][-4:] == ["Amount (EUR)", "Estimated", "Acquired", "Holding period"] and len(lines) == 6
        assert lines[1][:2] == ["Income", "Interest"]
        assert lines[-2][1:3] + lines[-2][-2:] == ["Gain", "2025-04-01", "2023-01-05", ""]
        assert lines[-1] == ["Realized gains and losses", "Loss", "2025-05-02", "SAMPLE · Sell 10", "broker", "", "-40.00",
                             "USD", "-32.00", "Yes", "", ""]

        updated = await client.put(f"{profile}/tax-places/{places['PT']}", headers=owner[1],
                                   json={"country": "PT", "currency": "EUR", "scope": "source", "year_start": "07-01"})
        assert updated.json()["yearStart"] == "07-01"
        shifted = (await totals())["PT"]
        assert (shifted["start"], shifted["end"], shifted["income"]["total"]) == ("2025-07-01", "2026-06-30", 80700)

        assert (await client.post(profile + "/viewers", headers=owner[1],
                                  json={"email": "tax-viewer@example.test"})).status_code == 201
        use_identity(client, viewer)
        assert (await client.get(profile + "/taxes?year=2025")).status_code == 403
        assert (await client.get(profile + "/tax-places")).status_code == 403
        assert (await client.delete(f"{profile}/tax-places/{places['PT']}", headers=viewer[1])).status_code == 403
        assert (await client.put(answers, headers=viewer[1], json={"answers": {"status": "single"}})).status_code == 403
        use_identity(client, stranger)
        assert (await client.get(f"{profile}/taxes/{places['US']}/export.csv?year=2025")).status_code == 404
        use_identity(client, owner)
        # Deleting a category ends the tax choice made for it.
        async def category_choices():
            rules = (await client.get(profile + "/tax-places")).json()["rules"]
            return [row["subjectId"] for row in rules if row["subject"] == "category"]

        assert await category_choices() == [ids["rental"]]
        assert (await client.delete(f"{profile}/categories/{ids['rental']}?replacement={categories['Interest']}",
                                    headers=owner[1])).status_code == 204
        assert await category_choices() == []
        assert (await client.delete(f"{profile}/tax-places/{places['PT']}", headers=owner[1])).status_code == 204
        assert (await client.get(f"{profile}/taxes/{places['PT']}/items?year=2025")).status_code == 404
    with factory() as db:
        assert db.scalars(select(TaxRule)).all() == []


@pytest.mark.asyncio
async def test_company_research_cache_and_holding_scope(runtime, monkeypatch):
    from daymark import market_prices, market_research
    from daymark.db import InvestmentSnapshot
    from daymark.portfolio import held_research_instruments

    settings, factory = runtime
    settings = settings.model_copy(update={"finnhub_api_key": SecretStr("fixture-key")})
    owner, other = (login(runtime, subject) for subject in ("research-owner", "research-other"))
    base = "/api/profiles/"
    owner_investments = f"{base}{owner[2]}/investments"
    other_investments = f"{base}{other[2]}/investments"
    clock = datetime(2026, 12, 10, 5, 3, tzinfo=timezone.utc)
    calls = []
    fault = False

    def fetch(endpoint, api_key, **params):
        calls.append((endpoint, params))
        assert api_key == "fixture-key"
        if endpoint == "search":
            return {"result": [{"symbol": "JNJ", "description": "Johnson & Johnson", "type": "Common Stock"}]}
        symbol = params["symbol"]
        if endpoint == "stock/profile2":
            if fault:
                raise market_prices.MarketRateLimited
            return {"ticker": symbol, "currency": "USD", "name": symbol + " Company", "marketCapitalization": 12345}
        if endpoint == "quote":
            return {"c": 100, "t": int(clock.timestamp())}
        if endpoint == "stock/metric":
            return {"metric": {"peTTM": 20, "ignored": "bad data"}}
        if endpoint == "stock/price-target":
            raise market_prices.MarketRestricted
        if endpoint == "stock/financials-reported":
            return {"data": [{"endDate": "2025-12-31 00:00:00", "report": {"ic": [
                {"concept": "us-gaap_Revenues", "unit": "usd", "value": 123456},
                {"concept": "us-gaap_NetIncomeLoss", "unit": "usd", "value": 0},
                {"concept": "us-gaap_OperatingIncomeLoss", "unit": "shares", "value": 32},
            ]}}]}
        if endpoint == "stock/dividend2":
            return {"data": [{"exDate": "2026-09-01", "amount": 1.25}]}
        if endpoint == "stock/eps-estimate":
            return {"data": [
                {"period": "2025-12-31", "epsAvg": 3.40},
                {"period": "2026-12-31", "epsAvg": 4.25, "numberAnalysts": 15},
            ]}
        raise market_prices.MarketUnavailable

    def fetch_rows(endpoint, api_key, **params):
        calls.append((endpoint, params))
        assert api_key == "fixture-key"
        if endpoint == "stock/earnings":
            return [{"period": "2026-09-30", "actual": 1.25, "estimate": 1.15}]
        if endpoint == "stock/peers":
            return ["JNJ", "CVX", "bad ticker", "CVX"]
        if endpoint == "company-news":
            return [{"url": "javascript:unsafe", "headline": "Bad link", "datetime": 1}]
        return []

    monkeypatch.setattr(market_research, "now", lambda: clock)
    monkeypatch.setattr(market_prices, "finnhub", fetch)
    monkeypatch.setattr(market_prices, "finnhub_rows", fetch_rows)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        account = await client.post(f"{base}{owner[2]}/accounts/manual", headers=owner[1], json={
            "request_id": str(uuid4()), "name": "Research test", "kind": "investment", "currency": "EUR",
            "opening_date": clock.date().isoformat(), "opening_balance": 10000,
        })
        assert account.status_code == 201, account.text
        with factory.begin() as db:
            db.add(InvestmentSnapshot(profile_id=owner[2], account_id=account.json()["id"], holdings_date=clock.date(),
                                      holdings=[{"id": "held", "symbol": "CVX", "currency": "EUR", "marketUnit": "USD",
                                                 "pricing": "market", "assetType": "equity", "quantity": "3"},
                                                {"id": "manual", "symbol": "CUSTOM", "currency": "EUR",
                                                 "pricing": "manual", "assetType": "equity"}]))
        params = {"symbol": "CVX", "currency": "USD"}
        held = (await client.get(owner_investments + "/research", params=params)).json()
        assert held["status"] == "pending" and held["positions"][0]["quantity"] == "3"
        assert not calls

        with factory() as db:
            assert held_research_instruments(db) == {("CVX", "USD")}
            for _ in range(2):
                market_research.company_cache(db, "CVX", "USD", "fixture-key", nightly=clock.date())
        assert len(calls) == 16
        held = (await client.get(owner_investments + "/research", params=params)).json()
        assert held["profile"]["companyName"] == "CVX Company" and held["metrics"] == {"peTTM": 20}
        assert held["earnings"][0]["actual"] == 1.25 and held["news"] == []
        assert held["coverage"]["targets"] == "restricted"
        assert held["coverage"]["news"] == "missing"
        assert held["coverage"]["ownership"] == "temporary"
        assert held["reported"] == [{"date": "2025-12-31", "amounts": {
            "revenue": {"value": 123456, "currency": "USD"},
            "netIncome": {"value": 0, "currency": "USD"},
        }}]
        assert len(calls) == 16

        for query in ("  Johnson   & Johnson  ", "johnson & johnson"):
            result = await client.get(owner_investments + "/company-search", params={"query": query})
            assert result.json()["matches"][0]["symbol"] == "JNJ"
        assert [endpoint for endpoint, _ in calls].count("search") == 1

        params["symbol"] = "JNJ"
        fresh = (await client.get(owner_investments + "/research", params=params)).json()
        assert fresh["status"] == "available" and fresh["positions"] == []
        assert fresh["peers"] == ["CVX"]
        assert fresh["peerSnapshots"] == {"CVX": {"name": "CVX Company", "pe": 20, "ps": None}}
        assert fresh["epsForecasts"] == [{"date": "2026-12-31", "epsAvg": 4.25, "numberAnalysts": 15}]
        assert fresh["dividends"] == [{"date": "2026-09-01", "amount": 1.25}]
        assert len(calls) == 33
        use_identity(client, other)
        assert (await client.get(owner_investments + "/research", params=params)).status_code in (403, 404)
        assert (await client.get(other_investments + "/research", params=params)).json() == fresh
        assert len(calls) == 33

        clock += timedelta(hours=23, minutes=59)
        assert (await client.get(other_investments + "/research", params=params)).json() == fresh
        assert len(calls) == 33
        clock += timedelta(minutes=1)
        fault = True
        for _ in range(2):
            stale = (await client.get(other_investments + "/research", params=params)).json()
            assert stale["stale"] and stale["profile"] == fresh["profile"]
        assert len(calls) == 34

        clock += market_research.RETRY_AFTER
        fault = False
        renewed = (await client.get(other_investments + "/research", params=params)).json()
        assert not renewed["stale"] and renewed["updatedAt"] != fresh["updatedAt"]
        assert len(renewed["prices"]) == 2


@pytest.mark.parametrize("edited_tax", [False, True])
def test_enable_undated_card_corrections(runtime, edited_tax):
    from daymark.bank_provider_clients import ENABLE_SOURCE, transaction_entry
    from daymark.enable_reconciliation import reconcile_bookings
    from daymark.ledger import persist_transactions

    _, factory = runtime
    profile = login(runtime, "card-corrections")[2]
    day = date(2026, 2, 1)
    fx = "COMPRA 1234 EXAMPLE CLOUD A USD TC   0.876543"
    fee = "CUSTO DE SERVICO INTERNACIONAL"
    tax = "IMPOSTO DO SELO"
    payment = "PAGAMENTO CARTAO DE CREDITO"

    def entry(ref, name, amount, offset=0, account="card", currency="EUR"):
        return transaction_entry(account, ref, (day + timedelta(days=offset)).isoformat(), amount, currency, name, name)

    with factory.begin() as db:
        item = BankItem(profile_id=profile, environment=ENABLE_SOURCE, institution="Bank",
                        provider_id="bank", token_ciphertext="unused")
        db.add(item)
        db.flush()
        accounts = {}
        for key, kind in (("card", "credit"), ("second", "credit"), ("bank", "checking")):
            accounts[key] = Account(profile_id=profile, item_id=item.id, provider_id=key,
                                    name=key, currency="EUR", country="PT", kind=kind)
            db.add(accounts[key])
        db.flush()

        def sync(entries):
            reconcile_bookings(db, item, accounts, entries, day)
            persist_transactions(db, item, accounts, [{"added": entries}])
            return {t.provider_id: t for t in db.scalars(select(Transaction).where(Transaction.item_id == item.id))}

        initial = [entry("fx", fx, "8.76"), entry("fee", fee, "0.32"),
                   *(entry(f"tax-{i}", tax, "0.01") for i in range(3)),
                   entry("payment", payment, "-9.25", 6),
                   entry("regular", "COMPRA 1234 BAKERY", "2.10"),
                   entry("bank", payment, "-13", account="bank"),
                   entry("other", fx, "1.11"), entry("later", fx, "3.33"),
                   entry("again", fx, "6.66"), entry("different", fx, "4.44"),
                   entry("ambiguous", fx, "5.55"), entry("unrelated", fee, "0.21", 2),
                   entry("one", "COMPRA 1234 MARKET", "11"), entry("two", "COMPRA 1234 BOOKS", "12")]
        first = sync(initial)
        original = {k: t.id for k, t in first.items()}
        first[initial[0]["transaction_id"]].note = "Keep this annotation"
        if edited_tax:
            first[initial[2]["transaction_id"]].note = "Unrelated fee"
        db.flush()
        corrected = [entry("new-tax", tax, "0.01", 6), entry("new-fee", fee, "0.32", 6),
                     entry("new-fx", fx, "8.76", 6), entry("new-payment", payment, "-9.25", 11),
                     entry("new-one", "COMPRA 1234 MARKET", "11", 4),
                     entry("new-two", "COMPRA 1234 BOOKS", "12", 4)]
        # Keep the old and new references if both were booked. Don't cross
        # accounts or currencies, infer an isolated fee, or guess between repeats.
        distinct = [entry("repeat", "COMPRA 1234 BAKERY", "2.10", 2),
                    entry("bank2", payment, "-13", 5, "bank"), entry("other2", fx, "1.11", 6, "second"),
                    entry("later2", fx, "3.33", 8), entry("again2", fx, "6.66", 6), initial[10],
                    entry("different2", fx, "4.44", 6, currency="USD"),
                    entry("amb1", fx, "5.55", 3), entry("amb2", fx, "5.55", 4),
                    entry("unrelated2", fee, "0.21", 6)]
        for _ in range(2):
            result = sync(corrected + distinct)
            assert {t.id for t in result.values()} >= set(original.values())
            assert len(result) == len(initial) + len(distinct) - 1 + int(edited_tax)
            assert sum(t.description == tax for t in result.values()) == 3 + int(edited_tax)
            assert result[corrected[2]["transaction_id"]].note == "Keep this annotation"
            for new, old in ((1, 1), (2, 0), (3, 5), (4, 14), (5, 15)):
                assert result[corrected[new]["transaction_id"]].id == original[initial[old]["transaction_id"]]


def test_enable_corrected_bookings(runtime, monkeypatch):
    from daymark.bank_connections import sync_connection
    from daymark.bank_provider_clients import ENABLE_SOURCE, EnableBanking
    from daymark.db import DebtPerson, Reimbursement, ReimbursementTransaction

    settings, factory = runtime
    profile = login(runtime, "booking-owner")[2]
    plaid = Plaid(settings)
    credential = {"country": "PT", "expires": (now() + timedelta(days=30)).isoformat(),
                  "accounts": [{"id": "card", "uid": str(uuid4()), "currency": "EUR", "type": "CARD", "name": "Card"}]}
    with factory.begin() as db:
        item = BankItem(profile_id=profile, environment=ENABLE_SOURCE, provider_id="bank", institution="Bank",
                        token_ciphertext=plaid.seal(json.dumps(credential)))
        db.add(item)
    purchased = now().date() - timedelta(days=2)
    booked = purchased + timedelta(days=1)

    def debit(ref, description, amount, day=purchased, original=None):
        return {"entry_reference": ref, "booking_date": day.isoformat(), "status": "BOOK",
                "transaction_date": original.isoformat() if original else None,
                "credit_debit_indicator": "DBIT", "transaction_amount": {"amount": amount, "currency": "EUR"},
                "remittance_information": [description]}

    initial = [debit("a", "COMPRA 1234 MARKET NORTH", "12.34"), debit("b", "WWW EXAMPLE store", "9.87"),
               debit("c", "COMPRA 1234 BAKERY", "2.50"), debit("d", "COMPRA 1234 FRUIT", "3.50"),
               debit("e", "COMPRA 1234 STORE", "4.50"), debit("f", "COMPRA 1234 STORE", "4.50"),
               debit("g", "COMPRA 1234 SHOPS", "5.50"), debit("h", "COMPRA 1234 TOOLS", "6.50"),
               debit("i", "COMPRA 1234 MUSIC", "7.50")]
    # Repeated identical payments can also have rotating detail lookup IDs.
    initial.extend(dict(debit(None, "Coffee", "1.00"), transaction_id=ref) for ref in ("first", "second"))
    feed = initial
    client = object.__new__(EnableBanking)

    def request(method, path, **kwargs):
        if path.endswith("/balances"):
            return {"balances": []}
        if "continuation_key" in kwargs["params"]:
            return {"transactions": feed[2:]}
        return {"transactions": feed[:2], "continuation_key": "more"}

    monkeypatch.setattr(client, "request", request)
    monkeypatch.setattr("daymark.bank_connections.enable_client", lambda *args: client)

    def sync():
        with factory.begin() as db:
            db.get(BankItem, item.id).next_sync_at = now() - timedelta(seconds=1)
        assert sync_connection(factory, plaid, item.id)
        with factory() as db:
            return list(db.scalars(select(Transaction).where(Transaction.item_id == item.id)))

    rows = sync()
    assert len(rows) == len(initial)
    original = {row.amount: row.id for row in rows}
    with factory.begin() as db:
        db.get(Transaction, original[-1234]).note = "Keep this"
        person = DebtPerson(profile_id=profile, name="Friend", normalized="friend")
        db.add(person)
        db.flush()
        group = Reimbursement(id=str(uuid4()), profile_id=profile, person_id=person.id, expected=987, currency="EUR")
        db.add(group)
        db.flush()
        db.add(ReimbursementTransaction(profile_id=profile, transaction_id=original[-987],
                                        reimbursement_id=group.id, role="purchase"))

    feed = [
        debit("a2", "COMPRA 1234 MARKET NORT CONT", "12.34", booked, purchased),
        debit("b2", "COMPRA 1234 WWW.EXAMPLE order", "9.87", booked, purchased),
        # A real repeat still present on a later page, an unrelated merchant,
        # ambiguous old/new candidates and a missing purchase date stay distinct.
        debit("c2", "COMPRA 1234 BAKERY", "2.50", booked, purchased), initial[2],
        debit("d2", "COMPRA 1234 SHOES", "3.50", booked, purchased),
        debit("e2", "COMPRA 1234 STORE", "4.50", booked, purchased),
        debit("g2", "COMPRA 1234 SHOPS", "5.50", booked, purchased),
        debit("g3", "COMPRA 1234 SHOPS", "5.50", booked, purchased),
        debit("h2", "COMPRA 1234 TOOLS", "6.50", booked),
        debit("i2", "COMPRA 1234 MUSIC", "7.50"),
        dict(initial[-2], transaction_id="changed"), dict(initial[-1], transaction_id="again"),
    ]
    for _ in range(2):
        after = {row.id: row for row in sync()}
        assert len(after) == len(initial) + 6
        assert {row.id for row in rows} <= after.keys()
        assert after[original[-1234]].note == "Keep this"
        assert after[original[-1234]].date == after[original[-987]].date == booked
        assert after[original[-987]].merchant == feed[1]["remittance_information"][0]
        with factory() as db:
            assert db.get(ReimbursementTransaction, (profile, original[-987])).reimbursement_id == group.id


@pytest.mark.asyncio
async def test_enable_banking_import_renews_consent_without_replacing_account(runtime, monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from daymark.bank_provider_clients import EnableBanking
    from daymark.db import EnableBankingSettings

    settings, factory = runtime
    owner, other = (login(runtime, name) for name in ("portuguese-bank-owner", "other-profile"))
    base = "/api/profiles/" + owner[2]
    endpoint = base + "/bank-providers/enable-banking"
    callback = "/api/bank-connections/enable-banking/callback"
    bank = {"name": "Banco Comercial Portugues", "country": "PT", "maximum_consent_validity": 7776000}
    day = now().date().isoformat()
    revoked = []
    exchanged = []
    first_session, renewed_session = str(uuid4()), str(uuid4())

    def provider(self, method, path, **kwargs):
        if path == "/application":
            return {}
        if path == "/aspsps":
            assert kwargs["params"]["country"] == "PT"
            return {"aspsps": [bank]}
        if path == "/auth":
            assert kwargs["json"]["aspsp"] == {"name": bank["name"], "country": "PT"}
            assert kwargs["json"]["redirect_url"] == settings.origin + callback
            access = kwargs["json"]["access"]
            assert access["balances"] and access["transactions"] and not access["transactions_extended_history"]
            return {"url": "https://auth.enablebanking.com/ais/start"}
        if path == "/sessions":
            exchanged.append(kwargs["json"]["code"])
            return {"session_id": first_session if len(exchanged) == 1 else renewed_session,
                    "aspsp": {"name": bank["name"], "country": "PT"},
                    "access": {"valid_until": (now() + timedelta(days=90)).isoformat()},
                    "accounts": [{"uid": str(uuid4()), "currency": "EUR", "cash_account_type": "CACC",
                                  "identification_hash": "same-account", "account_id": {"iban": "PT000001234"}}]}
        if method == "DELETE":
            revoked.append(path.rsplit("/", 1)[-1])
            return None
        if path.endswith("/balances"):
            return {"balances": [{"balance_type": "CLAV", "balance_amount": {"currency": "EUR", "amount": "500"}},
                                 {"balance_type": "CLBD", "balance_amount": {"currency": "EUR", "amount": "495.67"}}]}
        assert path.endswith("/transactions")
        if kwargs["params"].get("continuation_key"):
            return {"transactions": [{"entry_reference": "credit", "status": "BOOK", "booking_date": day,
                                      "transaction_amount": {"amount": "50", "currency": "EUR"},
                                      "credit_debit_indicator": "CRDT", "debtor": {"name": "Example employer"},
                                      "remittance_information": ["Processamento mensal"],
                                      "bank_transaction_code": {"code": "RCDT", "sub_code": "SALA"}}]}
        return {"continuation_key": "second", "transactions": [
            {"entry_reference": "debit", "status": "BOOK", "booking_date": day,
             "transaction_amount": {"amount": "20.15", "currency": "EUR"},
             "credit_debit_indicator": "DBIT", "creditor": {"name": "Generic POS terminal"},
             "merchant_category_code": "5411"},
            {"status": "PDNG"}]}

    monkeypatch.setattr(EnableBanking, "request", provider)
    pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.put(endpoint, headers=owner[1], json={
            "application_id": str(uuid4()), "private_key": pem})).status_code == 204
        with factory() as db:
            assert "BEGIN PRIVATE KEY" not in db.get(EnableBankingSettings, owner[2]).key_ciphertext
        config = (await client.get(base + "/bank-providers")).json()
        assert config["enableBanking"] == {"configured": True, "callback": settings.origin + callback}
        assert (await client.get(endpoint + "/institutions", params={"country": "PT"})).json() == [bank["name"]]
        link = (await client.post(endpoint + "/links", headers=owner[1], json={
            "bank": bank["name"], "country": "PT"})).json()
        use_identity(client, other)
        assert (await client.get(callback, params={"state": link["id"], "code": "other"})).status_code == 404
        assert not exchanged
        use_identity(client, owner)
        completed = await client.get(callback, params={"state": link["id"], "code": "owner-approved"})
        assert completed.headers["location"] == "/accounts?bankConnection=connected"
        await client.get(callback, params={"state": link["id"], "code": "replayed"})
        assert len(exchanged) == 1
        snapshot = (await client.get(base + "/snapshot")).json()
        account, = snapshot["accounts"]
        assert (account["currency"], account["balance"], account["country"]) == ("EUR", 49567, "PT")
        assert sorted(row["amount"] for row in snapshot["transactions"]) == [-2015, 5000]
        categories = {row["name"]: row["id"] for row in snapshot["categories"]}
        debit = next(row for row in snapshot["transactions"] if row["amount"] < 0)
        credit = next(row for row in snapshot["transactions"] if row["amount"] > 0)
        assert debit["categoryReason"] == "Merchant category code"
        assert debit["categoryId"] == categories["Groceries"]
        assert credit["categoryReason"] == "Bank transaction code"
        assert credit["categoryId"] == categories["Paychecks"]
        assert credit["description"] == "Processamento mensal"
        connection, = snapshot["connections"]
        assert connection["status"] == "ready" and connection["consentExpiresAt"]
        renew = (await client.post(endpoint + "/links", headers=owner[1], json={
            "bank": bank["name"], "country": "PT", "reconnect_item_id": connection["id"]})).json()
        assert (await client.get(callback, params={"state": renew["id"], "code": "renewed"})).status_code == 303
        again = (await client.get(base + "/snapshot")).json()
        assert again["accounts"][0]["id"] == account["id"]
        assert {row["id"] for row in again["transactions"]} == {row["id"] for row in snapshot["transactions"]}
        assert revoked == [first_session]
        assert (await client.delete(base + "/connections/" + connection["id"], headers=owner[1])).status_code == 204
        assert revoked == [first_session, renewed_session]
        history = (await client.get(base + "/snapshot")).json()
        assert history["connections"][0]["status"] == "disconnected" and len(history["transactions"]) == 2


@pytest.mark.asyncio
async def test_retired_teller_keeps_history_and_never_syncs(runtime):
    from daymark.bank_connections import sync_connection
    from daymark.db import TELLER_SOURCE

    settings, factory = runtime
    owner = login(runtime, "teller-owner")
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment=TELLER_SOURCE,
                        provider_id="retired-enrollment", institution="Example US Bank",
                        token_ciphertext="unreadable-retired-credential", status="reconnect",
                        error_code="TELLER_RECONNECT_REQUIRED")
        db.add(item)
        db.flush()
        account = Account(profile_id=owner[2], item_id=item.id, provider_id="retired-account",
                          name="Imported checking", kind="checking", currency="USD", balance=2345)
        db.add(account)
        db.flush()
        db.add(Transaction(profile_id=owner[2], item_id=item.id, account_id=account.id,
                           provider_id="retired-transaction", date=now().date(),
                           merchant="Example merchant", description="Imported expense",
                           amount=-2400, currency="USD", pending=False))
        item_id, account_id = item.id, account.id

    assert sync_connection(factory, None, item_id) is False
    base = "/api/profiles/" + owner[2]
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.post(base + "/bank-providers/teller/links", json={}, headers=owner[1])).status_code == 404
        assert (await client.post(base + "/sync", headers=owner[1])).json()["queued"] == 0
        before = (await client.get(base + "/snapshot")).json()
        assert before["connections"][0]["status"] == "retired"
        assert before["connections"][0]["errorCode"] is None
        assert before["accounts"][0]["id"] == account_id
        assert before["transactions"][0]["amount"] == -2400
        alerts = (await client.get(base + "/notifications")).json()["items"]
        assert not any(row["id"] == "connection/" + item_id for row in alerts)

        assert (await client.delete(base + "/connections/" + item_id, headers=owner[1])).status_code == 204
        after = (await client.get(base + "/snapshot")).json()
        assert after["connections"][0]["status"] == "disconnected"
        assert after["accounts"] == before["accounts"]
        assert after["transactions"] == before["transactions"]
    with factory() as db:
        assert db.get(BankItem, item_id).token_ciphertext == ""


def test_statement_cues_backfill_without_overriding_manual_or_ambiguous_entries(runtime):
    from daymark.ledger import persist_transactions

    settings, factory = runtime
    owner = login(runtime, "statement-cues-owner")
    with factory.begin() as db:
        item = BankItem(profile_id=owner[2], environment=settings.plaid_environment,
                        provider_id="statement-cues-feed", institution="Example Bank",
                        token_ciphertext="unused-in-this-test")
        db.add(item)
        db.flush()
        account = Account(profile_id=owner[2], item_id=item.id, provider_id="fixture-account",
                          name="Checking", kind="checking", currency="EUR")
        db.add(account)
        db.flush()
        choices = provider_categories(db, owner[2])
        day = now().date() - timedelta(days=180)
        patterns = [
            ("credit-card", "PAGAMENTO CARTÃO DE CRÉDITO", -75, "unassigned", None, "Credit Card Payment"),
            ("stamp", "Imposto do Selo", -12, "unassigned", None, "Miscellaneous"),
            ("grocery", "COMPRA PINGO DOCE LISBOA", -75, "unassigned", None, "Groceries"),
            ("inter-account", "Transf entre contas próprias", 50, "unassigned", None, "Transfer"),
            ("unclear", "TRF DE CONTACTO A", 50, "unassigned", None, None),
            ("multibanco", "Pagamento Multibanco referência 84757", -50, "unassigned", None, None),
            ("wrong-sign", "Ordenado", -75, "unassigned", None, None),
            ("manual-choice", "PAGAMENTO CARTÃO DE CRÉDITO", -75, "manual", choices["Rent"], "Rent"),
            ("manual-clear", "Imposto do Selo", -12, "manual", None, None),
        ]
        rows = {}
        for key, label, amount, source, initial, expected in patterns:
            row = Transaction(profile_id=owner[2], item_id=item.id, account_id=account.id,
                              provider_id=key, date=day, merchant=label, description=label,
                              amount=amount, currency="EUR", pending=False, category_source=source, category_id=initial)
            rows[key] = row
            db.add(row)
        db.flush()
        persist_transactions(db, item, {account.provider_id: account}, [])
        for key, _, _, source, _, expected in patterns:
            assert rows[key].category_id == choices.get(expected), key
            if source == "manual":
                assert rows[key].category_source == "manual"
            elif expected:
                assert rows[key].category_reason == "Statement cues"


@pytest.mark.parametrize(("description", "bank_code", "amount", "expected"), [
    ("Periodieke rekeningkosten", {"code": "mdop", "sub_code": "chrg"}, -300, "Miscellaneous"),
    ("Écriture mensuelle", {"code": "MDOP", "sub_code": "CHRG"}, -300, "Miscellaneous"),
    ("利息の入金", {"code": "MCOP", "sub_code": "INTR"}, 980, "Interest"),
    ("Uitkering op effecten", {"code": "CUST", "sub_code": "DVCA"}, 980, "Dividends & Capital Gains"),
    ("Periodieke rekeningkosten", {"code": "MDOP", "sub_code": "CHRG"}, 300, None),
    ("SEPA overschrijving", {"code": "RCDT", "sub_code": "ESCT"}, 300, None),
    ("Betaling via iDEAL", {"code": "12", "sub_code": "32", "description": "Monthly account fee"}, -300, None),
    ("Kaartbetaling", {"code": "CCRD", "sub_code": "POSC"}, -300, None),
    ("Automatische incasso", {"code": ["MDOP"], "sub_code": "CHRG"}, -300, None),
    ("€ Bijschrijving", "MCOP:INTR", 980, None),
])
def test_bank_codes_classify_independently_of_statement_language(description, bank_code, amount, expected):
    from daymark.bank_provider_clients import enable_bank_transaction_code
    from daymark.ledger import apply_feed_categories, needs_review

    choices = {name: name for name in ("Interest", "Miscellaneous", "Dividends & Capital Gains")}
    row = Transaction(merchant=description, description=description, amount=amount, pending=False)
    apply_feed_categories(row, {"bank_transaction_code": enable_bank_transaction_code(bank_code)})
    classify(row, [], choices)
    assert row.category_id == expected
    assert row.category_reason == ("Bank transaction code" if expected else None)
    assert needs_review(row) == (expected is None)

    row.category_id, row.category_source = "Custom category", "manual"
    classify(row, [], choices)
    assert (row.category_id, row.category_source) == ("Custom category", "manual")


@pytest.mark.asyncio
async def test_ai_admin_controls_and_review_suggestions(runtime, monkeypatch):
    from daymark import ai_routes
    from daymark.ai_categorization import TASK, run_suggestions
    from daymark.db import AICategoryAssessment, AIProvider, AITaskSetting, Rule

    settings, factory = runtime
    settings = settings.model_copy(update={
        "broker_url": SecretStr("redis://127.0.0.1:6379/0"),
        "ai_compatible_origins": ("https://models.example.test",),
        "ai_openai_api_key": SecretStr("synthetic-openai-server-key"),
        "ai_openai_models": ("cloud-mini",),
    })
    admin = login(runtime, "ai-admin", daymark_admin=True)
    owner = login(runtime, "ai-owner")
    stranger = login(runtime, "ai-stranger")
    api = "/api/admin/ai/providers"
    features = "/api/admin/ai/features"
    profile = "/api/profiles/" + owner[2]
    key = "synthetic-compatible-test-key"
    with factory.begin() as db:
        feed = BankItem(profile_id=owner[2], environment="enablebank", provider_id="test-ai-feed",
                        institution="Fixture Bank", token_ciphertext="fixture")
        db.add(feed)
        db.flush()
        account = Account(profile_id=owner[2], item_id=feed.id, provider_id="statement-ai",
                          name="Example Account", kind="checking", currency="EUR")
        db.add(account)
        db.flush()
        categories = provider_categories(db, owner[2])
        rows = []
        for index, (merchant, attrs) in enumerate([
            ("Example Pharmacy", {}), ("Stadshart Apotheek", {}), ("SEPA overboeking", {}),
            ("Already categorized", {"category_id": categories["Groceries"], "category_source": "provider"}),
            ("Pending medicine", {"pending": True}), ("Own account transfer", {"transfer": True}),
            ("Cleared manually", {"category_source": "manual"}),
        ]):
            values = {"pending": False, "category_source": "unassigned", **attrs}
            row = Transaction(profile_id=owner[2], item_id=feed.id, account_id=account.id,
                              provider_id=f"tx-{index}", merchant=merchant,
                              description=merchant + " alice@example.test https://fixture.test/ref 12345678901234",
                              amount=-300, currency="EUR", date=now().date(), **values)
            db.add(row)
            rows.append(row)
        db.flush()
        first, second, ambiguous = [row.id for row in rows[:3]]

    calls = []

    def test_request(provider, model, schema, instruction, data, **_):
        assert provider.api_key == key and model == "local-qwen"
        assert data["description"] == "Fictional Corner Grocery"
        return {"category": "groceries"}

    def categorize(provider, model, schema, instruction, data, **_):
        calls.append(data["merchant"])
        assert provider.api_key == key and model == "local-qwen"
        assert not {"account", "amount", "currency", "date"} & data.keys()
        assert all(secret not in repr(data) for secret in ("12345678901234", "alice@example.test", "fixture.test"))
        if data["merchant"] == "SEPA overboeking":
            return {"category": "unknown"}
        code, = [id_ for id_, label in data["categories"].items() if label.endswith(" / Pharmacy")]
        assert code in schema["properties"]["category"]["enum"]
        return {"category": code}

    monkeypatch.setattr(ai_routes, "structured_output", test_request)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.get(api)).status_code == 403
        assert (await client.get(features)).status_code == 403
        assert (await client.put(features + "/" + TASK, headers=owner[1], json={"enabled": False})).status_code == 403
        assert (await client.get(profile + "/ai")).status_code == 404
        run_suggestions(factory, settings, categorize)
        assert not calls
        use_identity(client, admin)
        baseline = (await client.get(api)).json()["providers"]
        assert [(item["id"], item["source"]) for item in baseline] == [("openai", "server")]
        connection = {"name": "Model gateway", "kind": "compatible", "models": ["local-qwen", "another-model"]}
        bad = await client.post(api, headers=admin[1], json={
            **connection, "api_key": key, "endpoint": "https://elsewhere.example.test/v1",
        })
        assert bad.status_code == 422 and key not in bad.text
        saved = await client.post(api, headers=admin[1], json={
            **connection, "api_key": key, "endpoint": "https://models.example.test/v1",
        })
        assert saved.status_code == 201 and key not in saved.text
        provider = next(item for item in saved.json()["providers"] if item["kind"] == "compatible")
        provider_path = api + "/" + provider["id"]
        with factory() as db:
            ciphertext = db.get(AIProvider, provider["id"]).key_ciphertext
            assert key not in ciphertext and Fernet(settings.encryption_key.get_secret_value()).decrypt(ciphertext.encode()).decode() == key
        assert (await client.post(provider_path + "/test", headers=admin[1], json={"model": "local-qwen"})).status_code == 204

        use_identity(client, stranger)
        assert (await client.get(profile + "/ai")).status_code == 404
        use_identity(client, owner)
        task_path = features + "/" + TASK
        config = {"enabled": True, "provider_id": provider["id"], "model": "local-qwen"}
        assert (await client.put(profile + "/ai/" + TASK, headers=owner[1], json=config)).status_code == 404
        assert (await client.put(task_path, headers=owner[1], json=config)).status_code == 403
        use_identity(client, admin)
        assert not (await client.get(features)).json()["features"][0]["enabled"]
        assert (await client.put(task_path, headers=admin[1], json={"enabled": True})).status_code == 422
        assert (await client.put(task_path, headers=admin[1], json={**config, "model": None})).status_code == 422
        saved = await client.put(task_path, headers=admin[1], json={**config, "enabled": False})
        assert saved.json()["features"][0]["model"] == "local-qwen"
        assert not saved.json()["features"][0]["enabled"]
        assert key not in saved.text and "consent" not in saved.text
        run_suggestions(factory, settings, categorize)
        assert not calls
        enabled = await client.put(task_path, headers=admin[1], json={"enabled": True})
        assert enabled.json()["features"][0]["active"]
        use_identity(client, owner)
        run_suggestions(factory, settings, categorize)
        assert set(calls) == {"Example Pharmacy", "Stadshart Apotheek", "SEPA overboeking"}
        review = (await client.get(profile + "/review")).json()
        assert {id_: entry["categoryId"] for id_, entry in review["suggestions"].items()} == {
            first: categories["Pharmacy"], second: categories["Pharmacy"],
        }
        use_identity(client, admin)
        assert (await client.put(task_path, headers=admin[1], json={"enabled": False})).status_code == 200
        use_identity(client, owner)
        assert not (await client.get(profile + "/review")).json()["suggestions"]
        use_identity(client, admin)
        assert (await client.put(task_path, headers=admin[1], json={"enabled": True})).status_code == 200
        use_identity(client, owner)
        assert next(row for row in review["rows"] if row["id"] == first)["categoryId"] is None
        answer = {"action": "accept", "category_id": categories["Pharmacy"], "remember": True}
        pharma_path = profile + "/review/" + first + "/suggestion"
        assert (await client.put(pharma_path, headers=owner[1], json=answer)).status_code == 204
        assert (await client.put(pharma_path, headers=owner[1], json=answer)).status_code == 409
        dismiss_path = profile + "/review/" + second + "/suggestion"
        assert (await client.put(dismiss_path, headers=owner[1], json={**answer, "action": "dismiss"})).status_code == 204
        with factory.begin() as db:
            row = db.get(Transaction, first)
            assert (row.category_id, row.category_source, row.review_status) == (categories["Pharmacy"], "manual", "reviewed")
            assert db.scalar(select(Rule).where(Rule.profile_id == owner[2], Rule.phrase == "Example Pharmacy")).from_correction
            assert db.get(AICategoryAssessment, ambiguous).category_id is None
            db.get(AITaskSetting, (owner[2], TASK)).next_run_at = now()
        run_suggestions(factory, settings, categorize)
        assert len(calls) == 3
        use_identity(client, admin)
        updated = await client.put(provider_path, headers=admin[1], json={
            **connection, "endpoint": "https://models.example.test/replacement/v1",
        })
        assert updated.status_code == 200
        assert not next(item for item in updated.json()["providers"] if item["id"] == provider["id"])["hasKey"]
        assert not (await client.get(features)).json()["features"][0]["active"]
        assert (await client.put(task_path, headers=admin[1], json={"enabled": False})).is_success
        assert (await client.put(task_path, headers=admin[1], json={"enabled": True})).status_code == 422
        run_suggestions(factory, settings, categorize)
        assert len(calls) == 3


@pytest.mark.parametrize("kind,base,path", [
    ("openai", "https://api.openai.com/v1", "/v1/chat/completions"),
    ("anthropic", "https://api.anthropic.com/v1", "/v1/messages"),
    ("compatible", "http://ollama.test:11434/v1", "/v1/chat/completions"),
    ("compatible", "https://vllm.test/service/v1", "/service/v1/chat/completions"),
])
def test_ai_structured_provider_protocols(kind, base, path, monkeypatch):
    from daymark.ai_providers import ModelUnavailable, Provider, structured_output

    body = {"description": "Fictional grocery purchase"}
    schema = {"type": "object", "properties": {"category": {"type": "string", "enum": ["groceries"]}},
              "required": ["category"], "additionalProperties": False}
    provider = Provider("fixture", "Fixture", kind, base, ("model/id:tag",), None if kind == "compatible" else "synthetic-key")
    seen = []
    mode = "success"

    def gateway(request):
        seen.append(str(request.url))
        assert request.url.path == path
        assert request.url.netloc == httpx.URL(base).netloc
        payload = json.loads(request.content)
        assert payload["model"] == "model/id:tag"
        assert json.loads(payload["messages"][-1]["content"]) == body
        if kind == "anthropic":
            assert request.headers["x-api-key"] == "synthetic-key"
            assert payload["output_config"]["format"]["schema"] == schema
            reply = {"stop_reason": "end_turn", "content": [{"type": "text", "text": '{"category":"groceries"}'}]}
        else:
            assert request.headers.get("authorization") == ("Bearer synthetic-key" if kind == "openai" else None)
            assert payload["response_format"]["json_schema"]["schema"] == schema
            reply = {"choices": [{"finish_reason": "stop", "message": {"content": '{"category":"groceries"}'}}]}
        if mode == "redirect":
            return httpx.Response(307, headers={"location": "https://other.example.test"})
        return httpx.Response(200, json=reply if mode == "success" else [])

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **options: client(transport=httpx.MockTransport(gateway), **options))
    assert structured_output(provider, "model/id:tag", schema, "Categorize", body) == {"category": "groceries"}
    mode = "redirect"
    with pytest.raises(ModelUnavailable):
        structured_output(provider, "model/id:tag", schema, "Categorize", body)
    mode = "invalid"
    with pytest.raises(ModelUnavailable):
        structured_output(provider, "model/id:tag", schema, "Categorize", body)
    assert len(seen) == 3


@pytest.mark.asyncio
async def test_assistant_global_activation_profile_scope_tools_and_web(runtime, monkeypatch):
    from daymark import assistant
    from daymark.db import BudgetLimit, Viewer

    settings, factory = runtime
    settings = settings.model_copy(update={"ai_openai_models": ("test-model",),
                                           "ai_openai_api_key": SecretStr("fake-model-key")})
    admin = login(runtime, "assistant-admin", daymark_admin=True)
    owner = login(runtime, "assistant-owner")
    other = login(runtime, "assistant-other")
    path = f"/api/profiles/{owner[2]}/ai/assistant"
    with factory.begin() as db:
        db.add(Viewer(profile_id=owner[2], user_id=other[3], can_edit=True))
        category = provider_categories(db, owner[2])["Groceries"]
        for who, merchant in [(owner, "Fixture Store"), (other, "Other Store")]:
            item = BankItem(profile_id=who[2], provider_id=who[2], environment="enablebank",
                            institution="Sample", token_ciphertext="fixture")
            db.add(item)
            db.flush()
            account = Account(profile_id=who[2], item_id=item.id, provider_id=who[2], name=merchant,
                              balance=14000, kind="checking", currency="EUR")
            db.add(account)
            db.flush()
            db.add(Transaction(profile_id=who[2], account_id=account.id, item_id=item.id, provider_id=who[2],
                               currency="EUR", amount=-3500, merchant=merchant, date=date(2026, 8, 3),
                               pending=False, description="private bank statement"))

    requests, searches = [], []
    calls = []

    def generate(provider, model, schema, instruction, data, **kwargs):
        assert provider.kind == "openai" and model == "test-model"
        assert all(text not in repr(data) for text in ("fake-model-key", "fake-brave-key", "Other Store",
                                                       "private bank statement"))
        requests.append(data)
        if "tools" in data:
            return {"answer": "General answer", "calls": [{"tool": name, "arguments": json.dumps(args)}
                                                          for name, args in calls]}
        return {"answer": "Your spending was 35 EUR."}

    def search(key, query):
        assert key == "fake-brave-key"
        searches.append(query)
        return [{"url": "https://example.test/", "title": "Example", "excerpt": "Untrusted web content"}]

    monkeypatch.setattr(assistant, "structured_output", generate)
    monkeypatch.setattr(assistant, "web_search", search)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, owner)
        assert (await client.get(path)).json() is None
        msg = {"policy": "x" * 64, "question": "What did I spend?", "history": []}

        async def ask(**kwargs):
            return await client.post(path, headers=owner[1], json={**msg, **kwargs})

        assert (await ask()).status_code == 409
        config = {"provider_id": "openai", "model": "test-model", "enabled": True}
        assert (await client.put(path, headers=owner[1], json=config)).status_code == 405
        use_identity(client, admin)
        assert (await client.put("/api/admin/ai/features/assistant", headers=admin[1], json=config)).is_success
        use_identity(client, other)
        assert (await client.get(f"/api/profiles/{other[2]}/ai/assistant")).json()["model"] == "test-model"
        use_identity(client, owner)
        status = (await client.get(path)).json()
        assert status["model"] == "test-model" and not status["web"]
        assert (await ask()).status_code == 409
        msg["policy"] = status["policy"]
        assert (await ask(search="public query")).status_code == 409
        assert (await client.post(path, json=msg)).status_code == 403
        assert (await ask(profile_id=other[2])).status_code == 422
        use_identity(client, other)
        assert (await client.get(path)).status_code == 403
        assert (await client.post(path, headers=other[1], json=msg)).status_code == 403
        assert requests == []
        use_identity(client, admin)
        result = await client.put("/api/admin/integrations/brave", headers=admin[1], json={"apiKey": "fake-brave-key"})
        assert result.json()["braveSource"] == "daymark" and "fake-brave-key" not in result.text
        use_identity(client, owner)
        calls[:] = [("search_transactions", {"query": "Store"}), ("list_accounts", {}),
                    ("spending_summary", {"start": "2026-08-01", "end": "2026-08-31"})]
        reply = (await ask(search="public query", history=[{"question": "private question", "answer": "ok"}])).json()
        assert searches == ["public query"]
        assert reply["sources"] == [{"url": "https://example.test/", "title": "Example"}]
        assert requests[-1]["history"][0]["question"] == "private question"
        results = requests[-1]["results"]
        assert results[0]["data"]["rows"][0]["merchant"] == "Fixture Store"
        assert results[1]["data"][0]["balance"] == 14000
        assert results[2]["data"][0]["spending"] == 3500
        calls[:] = [("get_budget", {"month": "2026-08", "currency": "EUR"}), ("get_portfolio", {}), ("list_goals", {})]
        assert (await ask()).is_success
        calls[:] = [("get_overview", {}), ("draft_budget", {"category": "Groceries", "month": "2026-08",
                                                           "currency": "EUR", "amount": 50000})]
        assert (await ask()).json()["draft"]["categoryId"] == category
        for forbidden in [("set_budget", {}), ("get_receipt_photo", {}), ("search_transactions", {"profile_id": other[2]})]:
            calls[:] = [forbidden]
            assert (await ask()).status_code == 502
        with factory() as db:
            assert db.scalar(select(BudgetLimit)) is None
        budget_url = path.rsplit("/ai", 1)[0] + "/budgets/" + category
        change = {"month": "2026-08", "currency": "EUR", "amount": 50000, "expected_amount": None}
        assert (await client.put(budget_url, json=change, headers=owner[1])).status_code == 204
        stale = await client.put(budget_url, json={**change, "amount": 40000}, headers=owner[1])
        assert stale.status_code == 409
        assert (await client.put(budget_url, json={**change, "expected_amount": 50000}, headers=owner[1])).is_success
        use_identity(client, admin)
        assert (await client.put("/api/admin/ai/features/assistant", headers=admin[1], json={"enabled": False})).is_success
        use_identity(client, owner)
        assert (await client.get(path)).json() is None
        assert (await ask()).status_code == 409


def test_assistant_brave_sources(monkeypatch):
    from daymark import assistant
    from fastapi import HTTPException

    def reply(request):
        assert request.method == "POST" and request.url == "https://api.search.brave.com/res/v1/llm/context"
        assert request.headers["X-Subscription-Token"] == "test-key"
        payload = json.loads(request.content)
        if payload["q"] == "bad":
            return httpx.Response(403, text="sensitive provider error")
        assert payload == {"q": "public search", "maximum_number_of_tokens": 2048}
        return httpx.Response(200, json={"grounding": {"generic": [
            {"url": url, "title": "Source", "snippets": ["First", "second"]}
            for url in ["javascript:alert(1)", "https://a@b.example/", "https://example.test/article"]
        ]}})

    client = httpx.Client
    monkeypatch.setattr(assistant.httpx, "Client", lambda **kw: client(**kw, transport=httpx.MockTransport(reply)))
    assert assistant.web_search("test-key", "public search") == [
        {"url": "https://example.test/article", "title": "Source", "excerpt": "First second"}]
    with pytest.raises(HTTPException) as error:
        assistant.web_search("test-key", "bad")
    assert error.value.status_code == 502 and "sensitive" not in error.value.detail


@pytest.mark.parametrize("kind", ["openai", "anthropic", "compatible"])
def test_ai_model_discovery(kind, monkeypatch):
    from daymark.ai_providers import ModelUnavailable, discover_models

    key = None if kind == "compatible" else "test-credential"
    mode = "ok"
    requests = []

    def gateway(request):
        requests.append(request)
        assert request.method == "GET" and request.url.path == "/v1/models"
        assert request.headers.get("authorization") == ("Bearer test-credential" if kind == "openai" else None)
        assert request.headers.get("x-api-key") == (key if kind == "anthropic" else None)
        if mode == "error":
            return httpx.Response(403, text="secret-error")
        if mode == "redirect":
            return httpx.Response(307, headers={"Location": "https://elsewhere.example.test"})
        if mode == "empty":
            return httpx.Response(200, json={"data": []})
        page = {"data": [{"id": "model/test:1"}, {"id": "model/test:1"}, {"id": "bad id"}]}
        if kind == "anthropic":
            if request.url.params.get("after_id") == "next":
                return httpx.Response(200, json={"data": [{"id": "second"}], "has_more": False})
            page.update(has_more=True, last_id="next")
            page["data"].append({"id": "old", "capabilities": {"structured_outputs": {"supported": False}}})
        elif kind == "openai":
            page["data"].extend([{"id": "text-embedding-3-small"}, {"id": "dall-e-3"}, {"id": "test-credential"}])
        return httpx.Response(200, json=page)

    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(gateway), **kw))
    def discover():
        return discover_models(kind, "https://gateway.example.test/v1", key, None)

    assert discover() == (("model/test:1", "second") if kind == "anthropic" else ("model/test:1",))
    for mode in ("redirect", "empty", "error"):
        with pytest.raises(ModelUnavailable) as exc:
            discover()
        assert "secret-error" not in str(exc.value)
    assert all(request.url.host == "gateway.example.test" for request in requests)


@pytest.mark.asyncio
async def test_ai_global_default_and_feature_override(runtime, monkeypatch):
    from daymark import ai_routes
    from daymark.ai_categorization import TASK, effective_task
    from daymark.ai_providers import ModelUnavailable
    from daymark.db import AITaskSetting

    settings, factory = runtime
    settings = settings.model_copy(update={"broker_url": SecretStr("redis://127.0.0.1:6379/0")})
    admin = login(runtime, "model-admin", daymark_admin=True)
    owner = login(runtime, "model-owner")
    api = "/api/admin/ai/providers"
    default = "/api/admin/ai/default-model"
    profile = f"/api/profiles/{owner[2]}/ai"
    assistant = profile + "/assistant"
    models = [f"model-{i}" for i in range(40)]
    calls = []

    def discover(kind, base, key, ca):
        calls.append((kind, base))
        assert key == "fake-model-key"
        if not models:
            raise ModelUnavailable("Discovery failed")
        return tuple(models)

    monkeypatch.setattr(ai_routes, "discover_models", discover)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, admin)
        body = {"name": "One", "kind": "openai", "api_key": "fake-model-key"}
        invalid = await client.post(api, headers=admin[1], json={
            **body, "kind": "compatible", "endpoint": "https://unapproved.example.test/v1"})
        assert invalid.status_code == 422 and not calls
        result = await client.post(api, headers=admin[1], json=body)
        assert result.status_code == 201 and body["api_key"] not in result.text
        one, = result.json()["providers"]
        assert one["models"] == models and calls == [("openai", "https://api.openai.com/v1")]
        saved = await client.post(api, headers=admin[1], json={**body, "name": "Two", "models": ["alt"]})
        assert len(calls) == 1
        two = next(p for p in saved.json()["providers"] if p["name"] == "Two")
        choice = {"provider_id": one["id"], "model": "model-31"}
        assert (await client.put(default, headers=admin[1], json={**choice, "model": "missing"})).status_code == 422
        assert (await client.put(default, headers=admin[1], json=choice)).is_success
        use_identity(client, owner)
        assert (await client.put(default, headers=owner[1], json=choice)).status_code == 403
        refresh = api + "/" + one["id"] + "/refresh"
        assert (await client.post(refresh, headers=owner[1])).status_code == 403
        features = "/api/admin/ai/features"
        use_identity(client, admin)
        with factory.begin() as db:
            db.add(AITaskSetting(profile_id=owner[2], task="assistant", enabled=True,
                                 provider_id=one["id"], model="model-31"))
        state = (await client.get(features)).json()
        assert all(not t["enabled"] and not t["active"] for t in state["features"])
        assert "consent" not in state["providers"][0]
        follow = {"enabled": True, "provider_id": None, "model": None}
        explicit = {"enabled": True, **choice}
        assert (await client.put(features + "/assistant", headers=admin[1], json=follow)).is_success
        assert (await client.put(features + "/" + TASK, headers=admin[1], json=explicit)).is_success
        use_identity(client, owner)
        assert (await client.get(assistant)).json()["model"] == "model-31"
        use_identity(client, admin)
        assert (await client.put(default, headers=admin[1], json={**choice, "model": "model-32"})).is_success
        models.clear()
        assert (await client.post(refresh, headers=admin[1])).status_code == 502
        use_identity(client, owner)
        assert (await client.get(assistant)).json()["model"] == "model-32"
        with factory() as db:
            assert effective_task(db, settings, TASK)[1] == "model-31"
        use_identity(client, admin)
        assert (await client.put(features + "/" + TASK, headers=admin[1], json=follow)).is_success
        with factory() as db:
            assert effective_task(db, settings, TASK)[1] == "model-32"
        models.append("model-33")
        assert (await client.post(refresh, headers=admin[1])).is_success
        paused = (await client.get(features)).json()
        assert paused["defaultUnavailable"] and all(t["enabled"] and not t["active"] for t in paused["features"])
        assert (await client.put(default, headers=admin[1], json={"provider_id": two["id"], "model": "alt"})).is_success
        use_identity(client, owner)
        assert (await client.get(assistant)).json()["model"] == "alt"
        use_identity(client, admin)
        assert (await client.put(default, headers=admin[1], json={"provider_id": None, "model": None})).is_success
        use_identity(client, owner)
        assert (await client.get(assistant)).json() is None


@pytest.mark.asyncio
async def test_global_suggestions_cover_new_profiles_and_stop_in_flight(runtime):
    from daymark.ai_categorization import TASK, run_suggestions
    from daymark.db import AICategoryAssessment, AITaskSetting

    settings, factory = runtime
    settings = settings.model_copy(update={
        "ai_openai_models": ("test-model",),
        "ai_openai_api_key": SecretStr("fake-model-key"),
        "broker_url": SecretStr("redis://127.0.0.1:6379/0"),
    })
    admin = login(runtime, "global-admin", daymark_admin=True)
    existing = login(runtime, "existing-owner")
    path = "/api/admin/ai/features/" + TASK
    config = {"enabled": True, "provider_id": "openai", "model": "test-model"}
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        use_identity(client, admin)
        assert (await client.put(path, headers=admin[1], json=config)).is_success
        new = login(runtime, "new-owner")
        with factory.begin() as db:
            db.add(AITaskSetting(profile_id=existing[2], task=TASK, enabled=False, model="legacy"))
            for owner in [existing, new]:
                pid = owner[2]
                item = BankItem(profile_id=pid, provider_id=pid, environment="enablebank",
                                institution="Sample", token_ciphertext="fixture")
                db.add(item)
                db.flush()
                account = Account(profile_id=pid, item_id=item.id, provider_id=pid, name="Sample",
                                  balance=14000, kind="checking", currency="EUR")
                db.add(account)
                db.flush()
                db.add(Transaction(profile_id=pid, account_id=account.id, item_id=item.id, provider_id=pid,
                                   currency="EUR", amount=-3500, merchant="Sample", date=now().date(),
                                   pending=False, description="Example", category_source="unassigned"))

        def request(provider, model, schema, instruction, data, **kwargs):
            assert model == "test-model"
            return {"category": next(k for k, v in data["categories"].items() if v.endswith("/ Pharmacy"))}

        run_suggestions(factory, settings, request)
        for owner in [existing, new]:
            use_identity(client, owner)
            result = (await client.get(f"/api/profiles/{owner[2]}/review")).json()
            suggestion, = result["suggestions"].values()
            with factory() as db:
                assert suggestion["categoryId"] == provider_categories(db, owner[2])["Pharmacy"]

        with factory.begin() as db:
            for lease in db.scalars(select(AITaskSetting)):
                lease.next_run_at = now()
            for item in db.scalars(select(AICategoryAssessment)):
                db.delete(item)

        def stop_during_request(*args, **kwargs):
            from daymark.ai_categorization import feature_key
            from daymark.db import InstanceSecret
            with factory.begin() as db:
                db.delete(db.get(InstanceSecret, feature_key(TASK)))
            return request(*args, **kwargs)

        run_suggestions(factory, settings, stop_during_request)
        with factory() as db:
            assert not db.scalar(select(AICategoryAssessment))


def local_runtime(runtime, **kwargs):
    from daymark.local_auth import manage
    original, factory = runtime
    settings = Settings(_env_file=None, database_url=original.database_url,
                        session_secret=original.session_secret, encryption_key=original.encryption_key, **kwargs)
    with factory.begin() as db:
        manage(db, "create-admin", "Owner@example.test", "Owner", "fixture owner passphrase")
    return settings, factory


async def local_admin(client):
    client.headers["Origin"] = str(client.base_url).rstrip("/")
    result = await client.post("/api/auth/local", json={"email": "owner@example.test", "password": "fixture owner passphrase"})
    assert result.status_code == 200 and "HttpOnly" in result.headers["set-cookie"]
    session = (await client.get("/api/session")).json()
    assert session["admin"] and not session["plaidConfigured"]
    client.headers["X-Daymark-CSRF"] = session["csrfToken"]
    return session["profiles"][0]["id"]


@pytest.mark.asyncio
async def test_local_accounts_without_oidc_mail_or_banks(runtime):
    from daymark.db import LocalAccount
    from daymark.local_auth import manage

    settings, factory = local_runtime(runtime)
    app = create_app(settings, factory=factory)
    async with api_client(app, settings.origin) as client:
        assert (await client.get("/api/auth/options")).json() == {"local": True, "sso": False, "passwordRecoveryUrl": None}
        for path in ("/api/auth/login", "/api/auth/callback"):
            assert (await client.get(path)).status_code == 404
        assert (await client.post("/api/admin/users", json={})).status_code == 401
        assert (await client.post("/api/auth/local", json={})).status_code == 403
        owner = await local_admin(client)
        info = (await client.get("/api/admin/settings")).json()
        assert info["authentikAdminUrl"] is None and info["integrations"]["sso"] is None
        assert (await client.post("/api/admin/sso/verify", json={})).status_code == 403
        users = "/api/admin/users"
        email = "guest@example.test"
        record = {"email": email, "name": "Guest"}
        assert (await client.post(users, json=record, headers={"X-Daymark-CSRF": ""})).status_code == 403
        assert (await client.post(users, json=record)).status_code == 409
        assert (await client.post(users, json={**record, "password": "weak"})).status_code == 422
        credentials = {"email": email, "password": "temporary example fixture"}
        created = await client.post(users, json={**credentials, "name": "Guest"})
        assert created.status_code == 201
        assert (await client.post(users, json={**credentials, "name": "Guest"})).status_code == 409
        assert credentials["password"] not in (await client.get(users)).text
        with factory() as db:
            row = db.get(LocalAccount, created.json()["id"])
            assert row.must_change and row.password_hash.startswith("$argon2id$") and not row.admin
        assert (await client.post("/api/logout")).status_code == 204
        login_path = "/api/auth/local"
        assert (await client.post(login_path, json=credentials)).json() == {"changeRequired": True}
        assert (await client.get("/api/session")).status_code == 401
        assert (await client.post(login_path, json={**credentials, "newPassword": credentials["password"]})).status_code == 422
        password = "a different fixture passphrase"
        assert (await client.post(login_path, json={**credentials, "newPassword": password})).status_code == 200
        session = (await client.get("/api/session")).json()
        assert not session["admin"] and len(session["profiles"]) == 1
        client.headers["X-Daymark-CSRF"] = session["csrfToken"]
        assert (await client.get(users)).status_code == 403
        assert (await client.post(users, json=record)).status_code == 403
        assert (await client.get(f"/api/profiles/{owner}/snapshot")).status_code == 404
        profile = session["profiles"][0]["id"]
        manual = await client.post(f"/api/profiles/{profile}/accounts/manual", json={
            "request_id": str(uuid4()), "name": "Wallet", "kind": "other", "currency": "EUR",
            "opening_date": now().date().isoformat(), "opening_balance": 10000,
        })
        assert manual.status_code == 201 and manual.json()["isManual"]
        assert (await client.post("/api/logout")).status_code == 204
        assert (await client.post(login_path, json=credentials)).status_code == 401
        assert (await client.post(login_path, json={"email": email, "password": password})).status_code == 200
        assert (await client.get("/api/session")).json()["profiles"][0]["id"] == profile
        with factory.begin() as db:
            manage(db, "reset-password", email, None, "another example fixture")
        assert (await client.get("/api/session")).status_code == 401


@pytest.mark.asyncio
async def test_local_email_invites(runtime, monkeypatch):
    from daymark.db import LocalAccount
    from daymark.email_delivery import EmailUnavailable

    settings, factory = local_runtime(runtime, smtp_host="smtp.example.test", smtp_sender_email="mail@example.test",
                                      origin="https://private.example.test", public_origin="https://public.example.test")
    sent = []
    def deliver(config, to, subject, text):
        if to == "failure@example.test":
            raise EmailUnavailable
        sent.append((to, text))
    monkeypatch.setattr("daymark.email_delivery.send_smtp", deliver)
    def token():
        return sent[-1][1].split("#invite=")[1].split()[0]

    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        await local_admin(client)
        path = "/api/admin/users"
        failed = await client.post(path, json={"name": "Guest", "email": "failure@example.test"})
        assert failed.status_code == 502 and len((await client.get(path)).json()) == 1
        email = "invite@example.test"
        data = {"name": "Guest", "email": email.upper()}
        result = await client.post(path, json=data)
        assert result.status_code == 201 and sent[-1][0] == email
        assert settings.public_origin + "/sign-in#invite=" in sent[-1][1]
        first = token()
        assert first not in result.text and first not in (await client.get(path)).text
        item = path + "/" + result.json()["id"]
        with factory.begin() as db:
            account = db.get(LocalAccount, result.json()["id"])
            assert account.link_digest == digest(first)
            account.link_expires_at = now() - timedelta(seconds=1)
        async def accept(value):
            return await client.post("/api/auth/accept", json={"token": value, "password": "example guest password"})
        assert (await accept(first)).status_code == 400
        assert (await client.post(item + "/resend")).status_code == 204
        second = token()
        assert (await client.post(item + "/resend")).status_code == 204
        assert (await accept(second)).status_code == 400
        assert (await client.delete(item + "/invitation")).status_code == 204
        assert (await accept(token())).status_code == 400
        assert (await client.post(path, json=data)).status_code == 201
        await client.post("/api/logout")
        assert (await accept(token())).status_code == 200
        assert (await accept(token())).status_code == 400
        guest = (await client.get("/api/session")).json()
        assert not guest["admin"]
        with factory() as db:
            assert db.get(User, guest["user"]["id"]).email == email


@pytest.mark.asyncio
async def test_local_and_oidc_identities_stay_separate(runtime):
    from pydantic import ValidationError

    sso, factory = runtime
    oidc = login(runtime, "owner", daymark_admin=True)
    base = dict(_env_file=None, session_secret=sso.session_secret, encryption_key=sso.encryption_key)
    with pytest.raises(ValidationError):
        Settings(**base, local_auth=False)
    with pytest.raises(ValidationError):
        Settings(**base, oidc_issuer=sso.oidc_issuer)
    mixed, _ = local_runtime(runtime, oidc_issuer=sso.oidc_issuer, oidc_client_id=sso.oidc_client_id,
                             oidc_client_secret=sso.oidc_client_secret, local_auth=True)
    async with api_client(create_app(mixed, factory=factory), mixed.origin) as client:
        use_identity(client, oidc)
        assert (await client.get("/api/admin/users")).status_code == 200
        client.cookies.clear()
        assert (await local_admin(client)) != oidc[2]
        local_cookie = client.cookies[COOKIE_NAME]
        assert (await client.post("/api/admin/sso/verify", json={})).status_code == 403
    async with api_client(create_app(sso, factory=factory), sso.origin) as client:
        client.cookies.set(COOKIE_NAME, local_cookie)
        assert (await client.get("/api/session")).status_code == 401
        assert (await client.post("/api/auth/local", json={})).status_code == 404
        assert (await client.get("/api/admin/users")).status_code == 404


@pytest.mark.asyncio
async def test_local_login_throttles_and_rejects_wrong_origin(runtime):
    settings, factory = local_runtime(runtime)
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        url = "/api/auth/local"
        assert (await client.post(url, headers={"Origin": "https://other.test"}, json={})).status_code == 403
        client.headers["Origin"] = settings.origin
        for _ in range(12):
            assert (await client.post(url, json={})).status_code == 422
        assert (await client.post(url, json={})).status_code == 429


@pytest.mark.asyncio
async def test_password_recovery_and_admin_reset_with_smtp(runtime, monkeypatch):
    from daymark.db import LocalAccount

    settings, factory = local_runtime(runtime, smtp_host="smtp.example.test", smtp_sender_email="mail@example.test")
    sent = []
    monkeypatch.setattr("daymark.email_delivery.send_smtp", lambda config, to, subject, text: sent.append(text))
    app = create_app(settings, factory=factory)
    email = "guest@example.test"
    forgot = "/api/auth/forgot"
    reset = "/api/auth/reset"
    async with api_client(app, settings.origin) as client:
        await local_admin(client)
        created = await client.post("/api/admin/users", json={
            "name": "Guest", "email": email, "password": "temporary fixture password"})
        assert created.status_code == 201 and not sent
        endpoint = "/api/admin/users/" + created.json()["id"] + "/temporary-password"
        admin_id = next(row["id"] for row in (await client.get("/api/admin/users")).json() if row["admin"])
        assert (await client.post(f"/api/admin/users/{admin_id}/temporary-password", json={})).status_code == 403
        await client.post("/api/logout")
        assert (await client.post("/api/auth/local", json={
            "email": email, "password": "temporary fixture password", "newPassword": "my new fixture password",
        })).status_code == 200
        session = (await client.get("/api/session")).json()
        assert session["emailVerified"] is False
        client.headers["X-Daymark-CSRF"] = session["csrfToken"]
        assert (await client.post(endpoint, json={})).status_code == 403
        verify = "/api/auth/verify-email"
        assert (await client.post(verify, json={})).status_code == 204
        code = sent.pop().split("\n\n")[1]
        assert (await client.post(reset, json={"token": code, "password": "not a reset token"})).status_code == 400
        assert (await client.post(verify, json={"code": code})).status_code == 204
        assert (await client.get("/api/session")).json()["emailVerified"]
        # A new API process has fresh rate-limit counters.
        cookies = client.cookies[COOKIE_NAME]
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        client.headers["Origin"] = settings.origin
        client.cookies.set(COOKIE_NAME, cookies)
        anonymous = await client.post(forgot, json={"email": "unknown@example.test"})
        assert not sent and anonymous.status_code == 202
        known = await client.post(forgot, json={"email": email})
        assert known.status_code == 202 and known.json() == anonymous.json()
        assert (await client.post(forgot, json={"email": email})).status_code == 202 and len(sent) == 1
        token = sent.pop().split("#reset=")[1].split()[0]
        with factory() as db:
            assert db.get(LocalAccount, created.json()["id"]).link_digest == digest(token)
        body = {"token": token, "password": "reset fixture passphrase"}
        assert (await client.post("/api/auth/accept", json=body)).status_code == 400
        assert (await client.post(reset, json=body)).status_code == 204
        assert (await client.post(reset, json=body)).status_code == 400
        assert (await client.get("/api/session")).status_code == 401
        client.cookies.clear()
        assert (await client.post("/api/auth/local", json={"email": email, "password": body["password"]})).status_code == 200
        session = (await client.get("/api/session")).json()
        change = {"password": body["password"], "newPassword": "changed fixture passphrase"}
        assert (await client.post("/api/auth/password", json=change)).status_code == 403
        client.headers["X-Daymark-CSRF"] = session["csrfToken"]
        assert (await client.post("/api/auth/password", json=change)).status_code == 204
        assert (await client.get("/api/session")).status_code == 401
    async with api_client(create_app(settings, factory=factory), settings.origin) as client:
        await local_admin(client)
        assert (await client.post(forgot, json={"email": email})).status_code == 202
        body["token"] = sent.pop().split("#reset=")[1].split()[0]
        assert (await client.post(endpoint, json={"password": "temporary replacement"})).status_code == 204
        assert not sent
        assert (await client.post(reset, json=body)).status_code == 400
        assert (await client.post("/api/auth/local", json={
            "email": email, "password": "temporary replacement"})).json() == {"changeRequired": True}
