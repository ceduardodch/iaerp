"""Independent QA regressions for scheduler ownership and invoice provider I/O."""

import asyncio
import base64
import uuid

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import select

from app.db.session import SessionFactory
from app.models.email import EmailRoutingPolicy
from app.models.platform import Membership, Tenant
from app.services import crm_integrations, email_accounts, microsoft_mail
from tests.conftest import TENANT_A, USER_A, USER_B
from tests.test_billing_api import auth
from tests.test_email_provider_routes import actor, forbidden_google, gmail, graph, mailbox
from tests.test_email_provider_routes import settings as settings
from tests.test_ios_invoice_delivery import delivery_case as delivery_case


@pytest.mark.parametrize("provider", ["MICROSOFT", "GOOGLE"])
@pytest.mark.parametrize("roles", [["billing"], ["auditor"]])
async def test_personal_connection_cannot_replace_collection_scheduler(provider, roles):
    async with SessionFactory() as session, session.begin():
        session.add(Membership(tenant_id=TENANT_A, user_id=USER_B, roles=roles))
        session.add(EmailRoutingPolicy(tenant_id=TENANT_A, user_id=USER_A, provider="MICROSOFT"))
        await session.flush()
        await email_accounts.select_scheduler_account(
            session, tenant_id=TENANT_A, user_id=USER_B, provider=provider
        )
        selected = await session.get(EmailRoutingPolicy, TENANT_A, populate_existing=True)
        assert selected.user_id == USER_A and selected.provider == "MICROSOFT"


async def test_first_billing_only_connection_does_not_enable_collection_scheduler():
    async with SessionFactory() as session, session.begin():
        membership = await session.scalar(
            select(Membership).where(
                Membership.tenant_id == TENANT_A,
                Membership.user_id == USER_A,
            )
        )
        membership.roles = ["billing"]
        await mailbox(session)
        await session.flush()
        await email_accounts.select_scheduler_account(
            session, tenant_id=TENANT_A, user_id=USER_A, provider="MICROSOFT"
        )
        assert await session.get(EmailRoutingPolicy, TENANT_A) is None
        assert await email_accounts.integration_for_tenant(session, TENANT_A) is None


@pytest.mark.parametrize("roles", [["owner"], ["admin"], ["collections"]])
async def test_collection_roles_may_select_the_scheduler_account(roles):
    async with SessionFactory() as session, session.begin():
        session.add(Membership(tenant_id=TENANT_A, user_id=USER_B, roles=roles))
        session.add(EmailRoutingPolicy(tenant_id=TENANT_A, user_id=USER_A, provider="GOOGLE"))
        await session.flush()
        await email_accounts.select_scheduler_account(
            session, tenant_id=TENANT_A, user_id=USER_B, provider="MICROSOFT"
        )
        selected = await session.get(EmailRoutingPolicy, TENANT_A, populate_existing=True)
        assert selected.user_id == USER_B and selected.provider == "MICROSOFT"


async def test_invoice_delayed_graph_does_not_hold_the_tenant_business_lock(
    client, delivery_case, monkeypatch
):
    _, url, native, _, _, _, _ = delivery_case
    monkeypatch.setattr(
        microsoft_mail.settings,
        "IAERP_SECRETS_ENCRYPTION_KEY",
        SecretStr(base64.urlsafe_b64encode(b"Q" * 32).decode()),
    )
    async with SessionFactory() as session, session.begin():
        await mailbox(session, email="sender@example.com")
    entered, release = asyncio.Event(), asyncio.Event()
    writes = []

    async def handler(request):
        writes.append(request.url.path)
        if request.url.path == "/v1.0/me/messages":
            entered.set()
            await release.wait()
            return httpx.Response(
                201, json={"id": "qa-slow-message", "conversationId": "qa-slow-thread"}
            )
        assert request.url.path.endswith("/send")
        return httpx.Response(202)

    graph(monkeypatch, handler)
    preview_response = await client.get(url + "/email-preview", headers=auth(native))
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    sending = asyncio.create_task(
        client.post(
            url + "/email",
            headers=auth(native, str(uuid.uuid4())),
            json={"recipient": preview["recipient"], "previewDigest": preview["previewDigest"]},
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), timeout=3)
        # A slow mail provider must not serialize an unrelated financial write.
        async with SessionFactory() as business, business.begin():
            await asyncio.wait_for(
                business.scalar(select(Tenant.id).where(Tenant.id == TENANT_A).with_for_update()),
                timeout=2,
            )
    finally:
        release.set()
        response = await asyncio.wait_for(sending, timeout=5)
    assert response.status_code == 200, response.text
    assert writes == ["/v1.0/me/messages", "/v1.0/me/messages/qa-slow-message/send"]


@pytest.mark.parametrize("change", ["reconsent", "switch_to_google"])
async def test_invoice_connection_pin_rejects_changed_account_before_provider_post(
    monkeypatch, change
):
    forbidden_google(monkeypatch)
    requests = []

    def unexpected_network(request):
        requests.append(request)
        pytest.fail("A changed connection must be rejected before the provider POST")

    graph(monkeypatch, unexpected_network)
    async with SessionFactory() as session:
        microsoft = await mailbox(session)
        await session.commit()
        expected = await crm_integrations.email_connection_identity(session, actor())
        if change == "reconsent":
            microsoft.connection_id = uuid.uuid4()
        else:
            microsoft.active = False
            await gmail(session)
        await session.commit()
        with pytest.raises(HTTPException) as rejected:
            await crm_integrations.send_email(
                session,
                actor(),
                recipient="buyer@example.com",
                subject="QA pinned invoice",
                message="Confirmed email envelope",
                expected_connection=expected,
            )
        assert rejected.value.status_code in {409, 422}
    assert not requests
