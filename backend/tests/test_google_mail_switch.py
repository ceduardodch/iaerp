"""Switching back to Google cannot restore a revoked operator's mailbox."""

import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import select

from app.core.auth import AuthContext
from app.db.session import SessionFactory
from app.models.crm import GmailIntegration, MicrosoftIntegration
from app.models.email import EmailRoutingPolicy
from app.models.platform import Membership
from app.services import crm_integrations
from tests.conftest import TENANT_A, USER_A


@pytest.mark.parametrize("revoked", [False, True])
async def test_google_callback_checks_current_permission_and_sets_explicit_routing(
    monkeypatch, revoked
):
    state = json.dumps(
        {
            "tenant_id": str(TENANT_A),
            "user_id": str(USER_A),
            "roles": ["owner"],
            "scopes": ["communications:write"],
        }
    )

    class StateRedis:
        async def getdel(self, key):
            nonlocal state
            result, state = state, None
            return result

        async def aclose(self):
            pass

    fake = StateRedis()
    monkeypatch.setattr(crm_integrations, "Redis", SimpleNamespace(from_url=lambda *a, **k: fake))
    monkeypatch.setattr(crm_integrations.settings, "GOOGLE_CLIENT_ID", "test-client")
    monkeypatch.setattr(crm_integrations.settings, "GOOGLE_CLIENT_SECRET", SecretStr("test-secret"))
    monkeypatch.setattr(
        crm_integrations.settings, "GOOGLE_OAUTH_REDIRECT_URI", "http://localhost/callback"
    )
    original = httpx.AsyncClient

    def exchange(request):
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(
                200,
                json={
                    "access_token": "test-access",
                    "refresh_token": "test-refresh",
                    "expires_in": 3600,
                    "scope": crm_integrations.GOOGLE_SCOPES,
                },
            )
        assert request.url.host == "openidconnect.googleapis.com"
        return httpx.Response(200, json={"email": "sender@example.com"})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(exchange), **kw),
    )
    async with SessionFactory() as session, session.begin():
        session.add(
            MicrosoftIntegration(
                tenant_id=TENANT_A,
                user_id=USER_A,
                directory_tenant_id="test-directory",
                microsoft_user_id="test-user",
                email="sender@example.com",
                scopes_granted=[],
                sync_enabled=True,
                active=True,
            )
        )
        session.add(EmailRoutingPolicy(tenant_id=TENANT_A, user_id=USER_A, provider="MICROSOFT"))
        if revoked:
            member = await session.scalar(
                select(Membership).where(
                    Membership.tenant_id == TENANT_A,
                    Membership.user_id == USER_A,
                )
            )
            member.active = False
    async with SessionFactory() as session:
        if revoked:
            with pytest.raises(HTTPException) as error:
                await crm_integrations.complete_google_oauth(
                    session, state="test-state", code="code"
                )
            assert error.value.status_code == 403
            await session.rollback()
        else:
            await crm_integrations.complete_google_oauth(session, state="test-state", code="code")
            await session.commit()
    async with SessionFactory() as session:
        routing = await session.get(EmailRoutingPolicy, TENANT_A)
        microsoft = await session.scalar(select(MicrosoftIntegration))
        gmail = await session.scalar(select(GmailIntegration))
        assert routing.provider == ("MICROSOFT" if revoked else "GOOGLE")
        assert microsoft.active is revoked
        assert (gmail is not None) is not revoked


async def test_google_authorization_disallows_service_accounts():
    context = AuthContext(
        actor_id=str(USER_A),
        actor_type="SERVICE_ACCOUNT",
        tenant_id=TENANT_A,
        roles=frozenset({"owner"}),
        scopes=frozenset({"communications:write"}),
        token_id="test",
    )
    with pytest.raises(HTTPException) as error:
        await crm_integrations.google_authorization_url(context)
    assert error.value.status_code == 403
