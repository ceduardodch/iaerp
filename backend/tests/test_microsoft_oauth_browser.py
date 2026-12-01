"""OAuth HTTP integration: only the browser that started consent can finish it."""

import hashlib
import json
from dataclasses import dataclass
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import func, select

from app.db.session import SessionFactory
from app.main import app
from app.models.crm import MicrosoftIntegration
from app.models.platform import AuditEvent
from app.services import microsoft_mail
from tests.conftest import TENANT_A, USER_A
from tests.test_crm_features import auth, token_for
from tests.test_microsoft_mail import DIRECTORY, SCOPES
from tests.test_microsoft_mail import microsoft_config as microsoft_config

ORIGIN = "https://mail-api.example.test"
CALLBACK = "/api/v1/crm/integrations/microsoft/callback"
AUTHORIZE = "/api/v1/crm/integrations/microsoft/authorize"


@dataclass(frozen=True)
class BrowserFlow:
    state: str
    cookie_name: str
    cookie_value: str
    response: httpx.Response


@pytest_asyncio.fixture
async def oauth_server(client, monkeypatch):
    monkeypatch.setattr(microsoft_mail.settings, "MICROSOFT_OAUTH_REDIRECT_URI", ORIGIN + CALLBACK)
    token = await token_for(client, "a@iaerp.local", TENANT_A, ["communications:write"])
    calls, states = [], []

    def provider(request):
        calls.append(request)
        if request.url.host == "login.microsoftonline.com":
            assert request.url.path == f"/{DIRECTORY}/oauth2/v2.0/token"
            assert parse_qs(request.content.decode())["code_verifier"]
            return httpx.Response(
                200,
                json={
                    "access_token": "synthetic-browser-access",
                    "refresh_token": "synthetic-browser-refresh",
                    "scope": SCOPES,
                    "expires_in": 3600,
                },
            )
        assert request.url.host == "graph.microsoft.com" and request.url.path == "/v1.0/me"
        return httpx.Response(
            200, json={"id": "synthetic-browser-user", "mail": "connected@example.com"}
        )

    monkeypatch.setattr(
        microsoft_mail.httpx,
        "AsyncClient",
        lambda **kwargs: AsyncClient(transport=httpx.MockTransport(provider), **kwargs),
    )
    redis = Redis.from_url(microsoft_mail.settings.REDIS_URL, decode_responses=True)
    try:
        yield token, calls, states, redis
    finally:
        if states:
            await redis.delete(*(f"iaerp:microsoft-oauth:{state}" for state in states))
        await redis.aclose()


async def start(browser, token, states):
    response = await browser.post(AUTHORIZE, headers=auth(token))
    assert response.status_code == 200, response.text
    assert response.headers.get("cache-control") == "no-store"
    state = parse_qs(urlsplit(response.json()["authorizationUrl"]).query)["state"][0]
    states.append(state)
    name = "__Host-iaerp_ms_oauth_" + hashlib.sha256(state.encode()).hexdigest()[:24]
    cookies = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookies.load(header)
    assert name in cookies
    return BrowserFlow(state, name, cookies[name].value, response)


async def callback(browser, flow, **kwargs):
    response = await browser.get(
        CALLBACK,
        params={"state": flow.state, "code": "synthetic-browser-code"},
        follow_redirects=False,
        **kwargs,
    )
    assert response.headers.get("cache-control") == "no-store"
    return response


async def test_start_sets_host_only_secure_cookie_and_hides_browser_proof(oauth_server):
    token, calls, states, redis = oauth_server
    async with AsyncClient(transport=ASGITransport(app), base_url=ORIGIN) as browser:
        flow = await start(browser, token, states)
        cookies = SimpleCookie()
        cookies.load(flow.response.headers["set-cookie"])
        proof = cookies[flow.cookie_name]
        assert proof["httponly"] and proof["secure"]
        assert proof["samesite"].casefold() == "lax"
        assert proof["path"] == "/" and not proof["domain"]
        assert proof["max-age"] == "600"
        assert set(flow.response.json()) == {"authorizationUrl"}
        assert flow.cookie_value not in flow.response.text
        stored = json.loads(await redis.get("iaerp:microsoft-oauth:" + flow.state))
        assert (
            stored["browser_nonce_hash"]
            == hashlib.sha256(("microsoft365:" + flow.cookie_value).encode()).hexdigest()
        )
        assert flow.cookie_value not in json.dumps(stored)
        assert 590 <= await redis.ttl("iaerp:microsoft-oauth:" + flow.state) <= 600
        assert not calls


async def test_same_browser_callback_connects_only_authenticated_company_and_clears_cookie(
    oauth_server,
):
    token, calls, states, redis = oauth_server
    async with AsyncClient(transport=ASGITransport(app), base_url=ORIGIN) as browser:
        flow = await start(browser, token, states)
        response = await callback(browser, flow)
        assert response.status_code in {302, 303, 307}, response.text
        assert response.headers["location"] == "/?integration=microsoft-connected#empresa"
        assert flow.cookie_name not in browser.cookies
        assert "max-age=0" in response.headers["set-cookie"].lower()
        assert await redis.get("iaerp:microsoft-oauth:" + flow.state) is None
    assert len(calls) == 2
    async with SessionFactory() as session:
        rows = list(await session.scalars(select(MicrosoftIntegration)))
        assert len(rows) == 1
        assert rows[0].tenant_id == TENANT_A and rows[0].user_id == USER_A
        assert rows[0].email == "connected@example.com"


@pytest.mark.parametrize("proof", ["missing", "wrong", "different_browser_flow"])
async def test_cross_browser_callback_rejects_before_token_exchange_and_preserves_real_flow(
    oauth_server, proof
):
    token, calls, states, redis = oauth_server
    async with (
        AsyncClient(transport=ASGITransport(app), base_url=ORIGIN) as owner,
        AsyncClient(transport=ASGITransport(app), base_url=ORIGIN) as another_browser,
    ):
        flow = await start(owner, token, states)
        if proof == "wrong":
            another_browser.cookies.set(flow.cookie_name, "wrong-browser-proof", path="/")
        elif proof == "different_browser_flow":
            other_flow = await start(another_browser, token, states)
            another_browser.cookies.set(flow.cookie_name, other_flow.cookie_value, path="/")
        rejected = await callback(another_browser, flow)
        assert rejected.status_code in {400, 403}, rejected.text
        assert not calls
        assert await redis.get("iaerp:microsoft-oauth:" + flow.state) is not None
        async with SessionFactory() as session:
            assert await session.scalar(select(func.count(MicrosoftIntegration.id))) == 0
            assert await session.scalar(select(func.count(AuditEvent.id))) == 0
        # A mismatched callback cannot consume the user's valid one-time state.
        accepted = await callback(owner, flow)
        assert accepted.status_code in {302, 303, 307}, accepted.text
        assert len(calls) == 2


async def test_successful_state_cannot_be_replayed_even_with_original_cookie(oauth_server):
    token, calls, states, _ = oauth_server
    async with AsyncClient(transport=ASGITransport(app), base_url=ORIGIN) as browser:
        flow = await start(browser, token, states)
        first = await callback(browser, flow)
        assert first.status_code in {302, 303, 307}, first.text
        replay = await callback(
            browser, flow, headers={"Cookie": f"{flow.cookie_name}={flow.cookie_value}"}
        )
        assert replay.status_code in {400, 403}, replay.text
        assert len(calls) == 2
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count(MicrosoftIntegration.id))) == 1
        assert await session.scalar(select(func.count(AuditEvent.id))) == 1


async def test_parallel_flows_in_one_browser_have_separate_proof_cookies(oauth_server):
    token, calls, states, _ = oauth_server
    async with AsyncClient(transport=ASGITransport(app), base_url=ORIGIN) as browser:
        one = await start(browser, token, states)
        two = await start(browser, token, states)
        assert one.state != two.state and one.cookie_name != two.cookie_name
        assert one.cookie_value != two.cookie_value
        assert one.cookie_name in browser.cookies and two.cookie_name in browser.cookies
        response = await callback(browser, one)
        assert response.status_code in {302, 303, 307}, response.text
        assert one.cookie_name not in browser.cookies and two.cookie_name in browser.cookies
        assert len(calls) == 2
