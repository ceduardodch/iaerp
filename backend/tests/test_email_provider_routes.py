"""Independent QA: provider isolation, routes, consumers and durable send recovery."""

import asyncio
import base64
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import func, select

from app.core.auth import AuthContext, get_auth_context
from app.db.session import SessionFactory
from app.main import app
from app.models.crm import GmailIntegration, Lead, LeadActivity, MicrosoftIntegration
from app.models.email import EmailSendClaim
from app.models.masters import Party
from app.models.platform import AuditEvent, Membership
from app.schemas.crm import GmailSyncResult
from app.schemas.receivables import ReminderInput
from app.services import billing, crm, crm_integrations, email_claims, microsoft_mail, receivables
from app.services.fiscal_settings import encrypt_secret
from tests.conftest import TENANT_A, TENANT_B, USER_A, USER_B
from tests.test_crm_features import auth, token_for
from tests.test_receivables_reminder_template import _seed_receivable_with_policy

DIRECTORY = uuid.UUID("c3333333-3333-4333-8333-333333333333")


def actor(tenant=TENANT_A, user=USER_A):
    return AuthContext(
        actor_id=str(user),
        actor_type="USER",
        tenant_id=tenant,
        roles=frozenset({"owner"}),
        scopes=frozenset({"communications:write"}),
        token_id="qa",
    )


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setattr(microsoft_mail.settings, "MICROSOFT_CLIENT_ID", "qa-synthetic-client")
    monkeypatch.setattr(
        microsoft_mail.settings, "MICROSOFT_CLIENT_SECRET", SecretStr("qa-synthetic-secret")
    )
    monkeypatch.setattr(microsoft_mail.settings, "MICROSOFT_TENANT_ID", DIRECTORY)
    monkeypatch.setattr(
        microsoft_mail.settings, "MICROSOFT_OAUTH_REDIRECT_URI", "http://localhost:8000/callback"
    )


async def mailbox(session, tenant=TENANT_A, user=USER_A, **changes):
    values = dict(
        tenant_id=tenant,
        user_id=user,
        email=f"sender-{str(user)[:3]}@example.test",
        microsoft_user_id=f"remote-{user}",
        directory_tenant_id=str(DIRECTORY),
        connection_id=uuid.uuid4(),
        access_token_encrypted=encrypt_secret("qa-access"),
        refresh_token_encrypted=encrypt_secret("qa-refresh"),
        token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        scopes_granted=["User.Read", "Mail.ReadWrite", "Mail.Send"],
        active=True,
    )
    values.update(changes)
    row = MicrosoftIntegration(**values)
    session.add(row)
    await session.flush()
    return row


async def gmail(session, tenant=TENANT_A, user=USER_A, **changes):
    values = dict(
        tenant_id=tenant,
        user_id=user,
        email=f"google-{str(user)[:3]}@example.test",
        scopes_granted=["https://www.googleapis.com/auth/gmail.send"],
        active=True,
        access_token_encrypted=encrypt_secret("qa-google-access"),
        refresh_token_encrypted=encrypt_secret("qa-google-refresh"),
    )
    values.update(changes)
    row = GmailIntegration(**values)
    session.add(row)
    await session.flush()
    return row


def graph(monkeypatch, handler):
    original = httpx.AsyncClient
    monkeypatch.setattr(
        microsoft_mail.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )


def forbidden_google(monkeypatch):
    async def forbidden(*args, **kwargs):
        pytest.fail("Selected Microsoft mailbox must never fall back to Google")

    for name in (
        "send_google_email",
        "send_google_email_with_thread",
        "prepare_google_sender",
        "sync_google_inbox",
        "google_thread_pdfs",
        "find_google_sent_reference",
    ):
        monkeypatch.setattr(crm_integrations, name, forbidden)


async def ms_lead():
    async with SessionFactory() as session, session.begin():
        await mailbox(session)
        party = Party(
            tenant_id=TENANT_A,
            name="Cliente QA correo",
            identification_type="RUC",
            identification_number="1790000001001",
            roles=["CUSTOMER"],
            email="recipient@example.test",
        )
        session.add(party)
        await session.flush()
        lead = Lead(tenant_id=TENANT_A, party_id=party.id, title="Oportunidad QA")
        session.add(lead)
        await session.flush()
        return lead.id


async def test_status_isolated_for_two_tenants_and_read_role(client):
    async with SessionFactory() as session, session.begin():
        await mailbox(session)
        await mailbox(session, TENANT_B, USER_B)
        member = await session.scalar(select(Membership).where(Membership.tenant_id == TENANT_B))
        member.roles = ["viewer"]
    ta = await token_for(client, "a@iaerp.local", TENANT_A, ["communications:read"])
    tb = await token_for(client, "b@iaerp.local", TENANT_B, ["communications:read"])
    a = await client.get("/api/v1/crm/integrations", headers=auth(ta))
    b = await client.get("/api/v1/crm/integrations", headers=auth(tb))
    assert a.status_code == b.status_code == 200
    assert a.json()["emailProvider"] == b.json()["emailProvider"] == "MICROSOFT"
    assert a.json()["microsoftEmail"] != b.json()["microsoftEmail"]
    assert "qa-access" not in a.text and "qa-refresh" not in b.text
    denied = await client.post("/api/v1/crm/integrations/microsoft/authorize", headers=auth(tb))
    assert denied.status_code == 403


async def test_status_and_disconnect_do_not_cross_actor_same_tenant(client):
    async with SessionFactory() as session, session.begin():
        session.add(Membership(tenant_id=TENANT_A, user_id=USER_B, roles=["viewer"]))
        await mailbox(session)
        await mailbox(session, TENANT_A, USER_B)
        await mailbox(session, TENANT_B, USER_B)
    ta = await token_for(client, "a@iaerp.local", TENANT_A, ["communications:write"])
    first = await client.delete(
        "/api/v1/crm/integrations/microsoft", headers=auth(ta, "qa-disconnect-microsoft-0001")
    )
    repeated = await client.delete(
        "/api/v1/crm/integrations/microsoft", headers=auth(ta, "qa-disconnect-microsoft-0001")
    )
    assert first.status_code == repeated.status_code == 200, (first.text, repeated.text)
    assert first.json() == repeated.json()
    assert first.json()["microsoftConnected"] is False
    assert first.json()["emailProvider"] is None
    async with SessionFactory() as session:
        own = await session.scalar(
            select(MicrosoftIntegration).where(
                MicrosoftIntegration.tenant_id == TENANT_A,
                MicrosoftIntegration.user_id == USER_A,
            )
        )
        assert own.access_token_encrypted is own.refresh_token_encrypted is None
        others = list(
            await session.scalars(
                select(MicrosoftIntegration).where(
                    MicrosoftIntegration.user_id == USER_B,
                )
            )
        )
        assert len(others) == 2 and all(row.active for row in others)
        audit = list(await session.scalars(select(AuditEvent)))
        assert len(audit) == 1
        assert all(row.tenant_id == TENANT_A and row.actor_id == str(USER_A) for row in audit)
        assert audit[0].action == "email.microsoft.disconnected"


@pytest.mark.parametrize(
    "path,method",
    [
        ("/integrations/microsoft/authorize", "POST"),
        ("/integrations/microsoft", "DELETE"),
        ("/email/sync/now", "POST"),
    ],
)
async def test_service_account_cannot_manage_personal_mailbox(client, path, method):
    app.dependency_overrides[get_auth_context] = lambda: replace(
        actor(), actor_type="SERVICE_ACCOUNT"
    )
    try:
        response = await client.request(
            method,
            "/api/v1/crm" + path,
            headers={
                "Idempotency-Key": "qa-service-account-denied-0001",
            },
        )
    finally:
        app.dependency_overrides.pop(get_auth_context, None)
    assert response.status_code == 403, response.text


async def test_authorize_user_endpoint_does_not_accept_client_tenant(client, monkeypatch):
    seen = []

    async def authorize(context, *, browser_nonce):
        assert len(browser_nonce) >= 32
        seen.append(context)
        return "https://login.microsoftonline.com/synthetic/authorize?state=qa-browser-state-0001"

    monkeypatch.setattr(microsoft_mail, "microsoft_authorization_url", authorize)
    token = await token_for(client, "a@iaerp.local", TENANT_A, ["communications:write"])
    response = await client.post(
        "/api/v1/crm/integrations/microsoft/authorize?tenant_id=" + str(TENANT_B),
        headers=auth(token),
        json={"tenantId": str(TENANT_B)},
    )
    assert response.status_code == 200
    assert len(seen) == 1 and seen[0].tenant_id == TENANT_A
    assert seen[0].actor_id == str(USER_A)


async def test_sync_route_is_idempotent_and_audits_only_active_actor(client, monkeypatch):
    calls = []

    async def sync(session, context):
        calls.append((context.tenant_id, context.actor_id))
        return GmailSyncResult(
            messages_processed=3,
            activities_created=1,
            leads_matched=1,
            errors=[],
            last_sync_at=datetime(2026, 12, 1, 15, tzinfo=UTC),
        )

    monkeypatch.setattr(crm_integrations, "sync_email_inbox", sync)
    token = await token_for(client, "a@iaerp.local", TENANT_A, ["communications:write"])
    headers = auth(token, "qa-mailbox-sync-idempotent-0001")
    first = await client.post("/api/v1/crm/email/sync/now", headers=headers)
    replay = await client.post("/api/v1/crm/email/sync/now", headers=headers)
    assert first.status_code == replay.status_code == 200
    assert first.json() == replay.json()
    assert calls == [(TENANT_A, str(USER_A))]
    async with SessionFactory() as session:
        rows = list(await session.scalars(select(AuditEvent)))
        assert len(rows) == 1
        assert rows[0].tenant_id == TENANT_A and rows[0].actor_id == str(USER_A)
        assert rows[0].action == "email.synchronized"


async def test_expired_microsoft_never_falls_back_to_google(monkeypatch):
    forbidden_google(monkeypatch)
    calls = []

    def handler(request):
        calls.append(request)
        assert request.url.host == "login.microsoftonline.com"
        return httpx.Response(400, json={"error": "invalid_grant"}, request=request)

    graph(monkeypatch, handler)
    async with SessionFactory() as session, session.begin():
        await mailbox(session, token_expires_at=datetime.now(UTC) - timedelta(hours=1))
        await gmail(session)
        with pytest.raises(HTTPException) as exc:
            await crm_integrations.send_email(
                session, actor(), recipient="customer@example.com", subject="QA", message="QA"
            )
        assert exc.value.status_code == 422
    assert len(calls) == 1


@pytest.mark.parametrize(
    "provider,thread_id",
    [
        ("MICROSOFT", "gmail-thread-only"),
        ("GOOGLE", "ms:c3333333-3333-4333-8333-333333333333:graph-conversation"),
    ],
)
async def test_historical_threads_do_not_cross_providers(monkeypatch, provider, thread_id):
    forbidden_google(monkeypatch)

    async def forbidden(*args, **kwargs):
        pytest.fail("Must reject provider mismatch before Graph request")

    monkeypatch.setattr(microsoft_mail, "thread_pdfs", forbidden)
    async with SessionFactory() as session, session.begin():
        if provider == "MICROSOFT":
            await mailbox(session)
        else:
            await gmail(session)
        with pytest.raises(HTTPException) as exc:
            await crm_integrations.email_thread_pdfs(
                session, actor(), thread_id=thread_id, max_bytes=1000
            )
        assert exc.value.status_code == 422


async def test_claim_survives_business_rollback_and_payload_conflict():
    async with SessionFactory() as session:
        await mailbox(session)
        await session.commit()
        first = await email_claims.reserve(
            session,
            actor(),
            operation="qa.send",
            idempotency_key="qa-persist-claim-0001",
            request_payload={"document": "synthetic"},
        )
        assert first.owns_send
        await session.rollback()
        second = await email_claims.reserve(
            session,
            actor(),
            operation="qa.send",
            idempotency_key="qa-persist-claim-0001",
            request_payload={"document": "synthetic"},
        )
        # Reserving does not claim the provider POST; an unstarted row is reclaimable.
        assert second.owns_send and second.id == first.id
        unstarted = await session.get(EmailSendClaim, first.id)
        assert unstarted.message_hash is None
        with pytest.raises(HTTPException) as exc:
            await email_claims.reserve(
                session,
                actor(),
                operation="qa.send",
                idempotency_key="qa-persist-claim-0001",
                request_payload={"document": "different"},
            )
        assert exc.value.status_code == 409
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count(EmailSendClaim.id))) == 1


async def test_pending_claim_blocks_provider_change_to_google():
    async with SessionFactory() as session:
        ms = await mailbox(session)
        await session.commit()
        await email_claims.reserve(
            session,
            actor(),
            operation="qa.send",
            idempotency_key="qa-provider-change-0001",
            request_payload={},
        )
        ms.active = False
        await gmail(session)
        await session.commit()
        with pytest.raises(HTTPException) as exc:
            await email_claims.reserve(
                session,
                actor(),
                operation="qa.send",
                idempotency_key="qa-provider-change-0001",
                request_payload={},
            )
        assert exc.value.status_code == 409


async def test_pending_claim_blocks_another_microsoft_connection():
    async with SessionFactory() as session:
        ms = await mailbox(session)
        await session.commit()
        await email_claims.reserve(
            session,
            actor(),
            operation="qa.send",
            idempotency_key="qa-mailbox-change-0001",
            request_payload={},
        )
        ms.connection_id = uuid.uuid4()
        ms.microsoft_user_id = "different-microsoft-mailbox"
        ms.email = "another-mailbox@example.com"
        await session.commit()
        with pytest.raises(HTTPException) as exc:
            await email_claims.reserve(
                session,
                actor(),
                operation="qa.send",
                idempotency_key="qa-mailbox-change-0001",
                request_payload={},
            )
        assert exc.value.status_code == 409


async def test_claim_cannot_be_used_by_another_tenant_actor(monkeypatch):
    forbidden_google(monkeypatch)
    async with SessionFactory() as session:
        await mailbox(session)
        await mailbox(session, TENANT_B, USER_B)
        await session.commit()
        reservation = await email_claims.reserve(
            session,
            actor(),
            operation="qa.send",
            idempotency_key="qa-no-cross-tenant-0001",
            request_payload={},
        )
        with pytest.raises(HTTPException) as exc:
            await email_claims.send(
                session,
                actor(TENANT_B, USER_B),
                reservation,
                recipient="customer@example.com",
                subject="QA",
                message="QA",
            )
        assert exc.value.status_code == 409


async def test_invoice_prepared_delivery_routes_through_microsoft_with_xml_pdf(monkeypatch):
    forbidden_google(monkeypatch)
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path == "/v1.0/me/messages":
            mime = base64.b64decode(request.content)
            assert b"application/xml" in mime and b"application/pdf" in mime
            assert b"factura.xml" in mime and b"factura.pdf" in mime
            return httpx.Response(
                201, json={"id": "graph-message", "conversationId": "graph-thread"}
            )
        assert request.url.path.endswith("/send")
        return httpx.Response(202)

    graph(monkeypatch, handler)
    delivery = billing.InvoiceEmailDelivery(
        recipient="customer@example.com",
        sender_address=None,
        sender_name="Empresa QA",
        subject="Factura QA",
        message="Su factura",
        attachment_names=["factura.xml", "factura.pdf"],
        artifacts={},
        report_object_key=None,
        report_sha256=None,
        due_date=date(2026, 12, 1),
        payment_terms_days=0,
    )
    async with SessionFactory() as session, session.begin():
        await mailbox(session)
        result = await billing.send_prepared_invoice(
            session,
            actor(),
            delivery,
            "customer@example.com",
            [
                ("factura.xml", "application/xml", b"<factura/>"),
                ("factura.pdf", "application/pdf", b"%PDF-1.4 QA"),
            ],
        )
        assert result.message_id.startswith("ms:")
    assert len(requests) == 2


async def test_manual_collection_uses_microsoft_facade(monkeypatch):
    forbidden_google(monkeypatch)
    rid = await _seed_receivable_with_policy(payment_instructions="Banco QA, cuenta SINTETICA")
    calls = []

    async def send(session, context, **kwargs):
        calls.append((context, kwargs))
        return microsoft_mail.MicrosoftSentMessage("ms:qa:message", "ms:qa:thread")

    monkeypatch.setattr(microsoft_mail, "send_email_with_thread", send)
    async with SessionFactory() as session:
        await mailbox(session)
        await session.commit()
        reservation = await email_claims.reserve(
            session,
            actor(),
            operation="receivables.reminder",
            idempotency_key="qa-collection-mail-0001",
            request_payload={"receivable": str(rid)},
        )
        async with session.begin():
            result = await receivables.send_real_reminder(
                session,
                actor(),
                receivable_id=rid,
                reminder=ReminderInput(channel="EMAIL"),
                mail_claim=reservation,
            )
            assert result.status == "SENT", result.error_message
            assert result.provider_message_id == "ms:qa:message"
    assert len(calls) == 1
    assert calls[0][0].tenant_id == TENANT_A
    assert "Banco QA" in calls[0][1]["message"]


@pytest.mark.parametrize(
    "retry_key",
    [
        "qa-crm-ambiguous-send-0001",
        "qa-crm-new-key-after-timeout-0002",
    ],
)
async def test_crm_timeout_replay_never_posts_graph_twice(client, monkeypatch, retry_key):
    forbidden_google(monkeypatch)
    lead_id = await ms_lead()
    posts = []

    def handler(request):
        if request.method == "POST":
            posts.append(request.url.path)
        if request.url.path == "/v1.0/me/messages":
            return httpx.Response(201, json={"id": "qa-message", "conversationId": "qa-thread"})
        if request.url.path.endswith("/send"):
            raise httpx.ReadTimeout("Synthetic accepted-but-unconfirmed send", request=request)
        assert request.method == "GET" and "sentitems" in request.url.path
        return httpx.Response(200, json={"value": []})

    graph(monkeypatch, handler)
    token = await token_for(client, "a@iaerp.local", TENANT_A, ["communications:write"])
    headers = auth(token, "qa-crm-ambiguous-send-0001")
    payload = {"channel": "EMAIL", "subject": "QA oferta", "message": "Texto QA"}
    first = await client.post(
        f"/api/v1/crm/leads/{lead_id}/messages", headers=headers, json=payload
    )
    again = await client.post(
        f"/api/v1/crm/leads/{lead_id}/messages", headers=auth(token, retry_key), json=payload
    )
    assert first.status_code == again.status_code == 409, (first.text, again.text)
    assert first.json()["detail"] == again.json()["detail"] == "email_send_pending"
    assert posts == ["/v1.0/me/messages", "/v1.0/me/messages/qa-message/send"]
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count(EmailSendClaim.id))) == 1
        assert await session.scalar(select(func.count(LeadActivity.id))) == 0


@pytest.mark.parametrize(
    "retry_key",
    [
        "qa-crm-rollback-after-send-0001",
        "qa-crm-new-key-after-rollback-0002",
    ],
)
async def test_crm_commit_failure_after_send_reuses_receipt_without_resending(
    client, monkeypatch, retry_key
):
    forbidden_google(monkeypatch)
    lead_id = await ms_lead()
    posts = []

    def handler(request):
        posts.append(request.url.path)
        if request.url.path == "/v1.0/me/messages":
            return httpx.Response(201, json={"id": "qa-message", "conversationId": "qa-thread"})
        assert request.url.path.endswith("/send")
        return httpx.Response(202)

    graph(monkeypatch, handler)
    original_create = crm.create_activity
    attempts = []

    async def fail_first(*args, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise HTTPException(503, "Synthetic business commit failure")
        return await original_create(*args, **kwargs)

    monkeypatch.setattr(crm, "create_activity", fail_first)
    token = await token_for(client, "a@iaerp.local", TENANT_A, ["communications:write"])
    headers = auth(token, "qa-crm-rollback-after-send-0001")
    payload = {"channel": "EMAIL", "subject": "QA oferta", "message": "Texto QA"}
    first = await client.post(
        f"/api/v1/crm/leads/{lead_id}/messages", headers=headers, json=payload
    )
    again = await client.post(
        f"/api/v1/crm/leads/{lead_id}/messages", headers=auth(token, retry_key), json=payload
    )
    assert first.status_code == 503, first.text
    assert again.status_code == 201, again.text
    assert posts == ["/v1.0/me/messages", "/v1.0/me/messages/qa-message/send"]
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count(LeadActivity.id))) == 1
        saved = await session.scalar(select(EmailSendClaim))
        assert saved.message_id.startswith("ms:") and saved.thread_id.startswith("ms:")


async def test_concurrent_reservations_share_one_reclaimable_unstarted_claim():
    async with SessionFactory() as session, session.begin():
        await mailbox(session)

    async def reserve():
        async with SessionFactory() as session:
            return await email_claims.reserve(
                session,
                actor(),
                operation="qa.send",
                idempotency_key="qa-claim-concurrency-0001",
                request_payload={"document": "synthetic"},
            )

    a, b = await asyncio.gather(reserve(), reserve())
    # The atomic lock in send(), tested independently, grants the single POST.
    assert a.id == b.id and a.owns_send and b.owns_send
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count(EmailSendClaim.id))) == 1
        row = await session.get(EmailSendClaim, a.id)
        assert row.message_hash is None and row.message_id is None


async def test_contract_same_version_changed_text_cannot_bypass_pending_send(monkeypatch):
    sends = []

    async def timeout(*args, **kwargs):
        sends.append(kwargs)
        raise httpx.ReadTimeout("Synthetic ambiguous Microsoft send")

    monkeypatch.setattr(crm_integrations, "send_email_with_thread", timeout)
    version_id = str(uuid.UUID("e5555555-5555-4555-8555-555555555555"))
    async with SessionFactory() as session:
        await mailbox(session)
        await session.commit()
        reservation = await email_claims.reserve(
            session,
            actor(),
            operation="commercial.contract_versions.email",
            idempotency_key="qa-contract-version-0001",
            request_payload={"version_id": version_id, "subject": "Primera revisión"},
        )
        with pytest.raises(HTTPException) as uncertain:
            await email_claims.send(
                session,
                actor(),
                reservation,
                recipient="customer@example.com",
                subject="Primera revisión",
                message="Mensaje QA",
            )
        assert uncertain.value.status_code == 409
        await session.rollback()
        with pytest.raises(HTTPException) as conflict:
            await email_claims.reserve(
                session,
                actor(),
                operation="commercial.contract_versions.email",
                idempotency_key="qa-contract-version-new-key-0002",
                request_payload={"version_id": version_id, "subject": "Texto distinto"},
            )
        assert conflict.value.status_code == 409
    assert len(sends) == 1
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count(EmailSendClaim.id))) == 1


async def test_reconsent_same_mailbox_keeps_unstarted_claim_reclaimable():
    async with SessionFactory() as session:
        ms = await mailbox(session)
        await session.commit()
        original = await email_claims.reserve(
            session,
            actor(),
            operation="qa.send",
            idempotency_key="qa-same-mailbox-0001",
            request_payload={"document": "same"},
        )
        ms.connection_id = uuid.uuid4()
        ms.access_token_encrypted = encrypt_secret("new-synthetic-access")
        await session.commit()
        reconsent = await email_claims.reserve(
            session,
            actor(),
            operation="qa.send",
            idempotency_key="qa-same-mailbox-new-0002",
            request_payload={"document": "same"},
        )
        assert reconsent.id == original.id
        assert original.owns_send and reconsent.owns_send
        row = await session.get(EmailSendClaim, original.id)
        assert row.message_hash is None and row.message_id is None
        assert row.connection_identity == f"MICROSOFT:{ms.connection_id}"
