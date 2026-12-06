import json
from contextlib import asynccontextmanager
import os
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from daymark.app import create_app
from daymark.config import Settings
from daymark.db import Account, Base, BankItem, Profile, Transaction, User, now, session_factory
from daymark.ledger import sync_item
from daymark.plaid import Plaid
from daymark.security import COOKIE_NAME, create_oauth, create_session, csrf_token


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


def login(runtime, subject):
    settings, factory = runtime
    with factory.begin() as db:
        cookie = create_session(db, settings, {"iss": settings.oidc_issuer, "sub": subject,
                                "email": subject + "@example.test", "email_verified": True, "name": subject.title()})
        user = db.scalar(select(User).where(User.subject == subject))
        profile = db.scalar(select(Profile).where(Profile.owner_id == user.id))
        return cookie, {"X-Daymark-CSRF": csrf_token(settings, cookie)}, profile.id, user.id


@asynccontextmanager
async def api_client(app, origin):
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(base_url=origin, transport=httpx.ASGITransport(app=app)) as client:
            yield client


def use_identity(client, identity):
    client.cookies.set(COOKIE_NAME, identity[0])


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
        assert {tool["name"] for tool in tools} == {"list_accounts", "list_transactions", "spending_summary", "sync_status"}
        assert all(tool["annotations"]["readOnlyHint"] for tool in tools)
        result = (await request_mcp(client, "tools/call", {"name": "list_accounts", "arguments": {}}, token["token"])).json()
        assert result["result"]["structuredContent"]["result"] == []
        use_identity(client, owner)
        assert (await client.delete(url + "/viewers/" + viewer[3], headers=owner[1])).status_code == 204
        assert (await client.delete(url + "/mcp-tokens/" + token["id"], headers=owner[1])).status_code == 204
        assert (await request_mcp(client, "tools/list", {}, token["token"])).status_code == 401
        use_identity(client, viewer)
        assert (await client.get(url + "/snapshot")).status_code == 404


@pytest.mark.asyncio
async def test_hosted_link_sync_cursor_pending_and_rule_correction(runtime):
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
    async with api_client(create_app(settings, factory=factory, plaid=plaid), settings.origin) as client:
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
        assert (await client.post(url + "/sync", headers=owner[1])).status_code == 202
        posted = (await client.get(url + "/snapshot")).json()["transactions"]
        assert [(row["pending"], row["categoryId"], row["categorySource"]) for row in posted] == [(False, preferred, "manual")]
        with factory() as db:
            item = db.scalar(select(BankItem))
            assert item.cursor == "second"
            assert item.token_ciphertext != "sandbox-access-test"
        token = (await client.post(url + "/mcp-tokens", headers=owner[1], json={"label": "Hermes"})).json()["token"]
        result = (await request_mcp(client, "tools/call", {"name": "list_transactions", "arguments": {}}, token)).json()
        assert result["result"]["structuredContent"]["result"][0]["amount"] == -650


@pytest.mark.asyncio
async def test_signed_oidc_callback_with_pkce_and_state(runtime):
    import base64
    import hashlib
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    settings, factory = runtime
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
            "nonce": auth_params["nonce"][0], "email": "signed@example.test", "email_verified": True,
            "iat": now(), "exp": now() + timedelta(minutes=3)}, key, algorithm="RS256", headers={"kid": "test"})
        return httpx.Response(200, json={"access_token": "synthetic-test-value", "token_type": "Bearer", "id_token": token})

    oauth.client_kwargs["transport"] = httpx.MockTransport(authentik_fixture)
    async with api_client(create_app(settings, factory=factory, oauth=oauth), settings.origin) as client:
        redirect = await client.get("/api/auth/login")
        assert redirect.status_code == 302
        auth_params.update(parse_qs(urlsplit(redirect.headers["location"]).query))
        assert auth_params["code_challenge_method"] == ["S256"]
        invalid = await client.get("/api/auth/callback", params={"code": "test-auth-code", "state": "wrong"})
        assert invalid.status_code == 401
        response = await client.get("/api/auth/callback", params={"code": "test-auth-code", "state": auth_params["state"][0]})
        assert response.status_code == 303
        assert "httponly" in response.headers["set-cookie"].lower()
        session = (await client.get("/api/session")).json()
        assert len(session["profiles"]) == 1 and session["profiles"][0]["owner"] is True
        replay = await client.get("/api/auth/callback", params={"code": "test-auth-code", "state": auth_params["state"][0]})
        assert replay.status_code == 401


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
                        status="reconnect", cursor="existing-cursor", error_code="ITEM_LOGIN_REQUIRED")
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
        assert older["rows"][0]["categorySource"] == "manual"
        assert (await client.get(url + "/transactions", params={"query": "Store #20"})).json()["rows"][0]["merchant"] == "Market"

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
