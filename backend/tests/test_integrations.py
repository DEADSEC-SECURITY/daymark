import json
from contextlib import asynccontextmanager
import os
from datetime import timedelta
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
from daymark.db import Base, BankItem, Profile, User, now, session_factory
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
