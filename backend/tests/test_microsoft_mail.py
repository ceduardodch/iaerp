"""Synthetic Microsoft OAuth/Graph contract, isolation and ambiguous send cases."""

import asyncio
import base64
import hashlib
import json
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from email import policy
from email.parser import BytesParser
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr, ValidationError
from sqlalchemy import select

from app.core.auth import AuthContext
from app.core.config import Settings
from app.db.session import SessionFactory
from app.models.crm import GmailIntegration, Lead, LeadActivity, MicrosoftIntegration
from app.models.masters import Party
from app.models.platform import AuditEvent, Membership
from app.services import microsoft_mail as mail
from app.services.fiscal_settings import decrypt_secret, encrypt_secret
from tests.conftest import TENANT_A, TENANT_B, USER_A, USER_B

DIRECTORY = uuid.UUID("c3333333-3333-4333-8333-333333333333")
CONNECTION = uuid.UUID("d4444444-4444-4444-8444-444444444444")
SCOPES = "User.Read Mail.ReadWrite Mail.Send"
BROWSER_NONCE = "synthetic-browser-proof-" + "a" * 32
MAILBOX = uuid.uuid5(uuid.NAMESPACE_URL, str(DIRECTORY) + ":microsoft-user-a")


def context(tenant=TENANT_A, user=USER_A):
    return AuthContext(
        actor_id=str(user),
        actor_type="USER",
        tenant_id=tenant,
        roles=frozenset({"owner"}),
        scopes=frozenset({"communications:write"}),
        token_id="test",
    )


@pytest.fixture(autouse=True)
def microsoft_config(monkeypatch):
    monkeypatch.setattr(mail.settings, "MICROSOFT_CLIENT_ID", "synthetic-client")
    monkeypatch.setattr(mail.settings, "MICROSOFT_CLIENT_SECRET", SecretStr("synthetic-secret"))
    monkeypatch.setattr(mail.settings, "MICROSOFT_TENANT_ID", DIRECTORY)
    monkeypatch.setattr(
        mail.settings, "MICROSOFT_OAUTH_REDIRECT_URI", "http://localhost:8000/callback"
    )


@pytest.fixture
def redis_state(monkeypatch):
    class MemoryRedis:
        values = {}
        ttl = {}

        @classmethod
        def from_url(cls, *args, **kwargs):
            return cls()

        async def setex(self, key, ttl, value):
            self.values[key], self.ttl[key] = value, ttl

        async def get(self, key):
            return self.values.get(key)

        async def getdel(self, key):
            return self.values.pop(key, None)

        async def aclose(self):
            pass

    monkeypatch.setattr(mail, "Redis", MemoryRedis)
    return MemoryRedis


def graph_mock(monkeypatch, handler):
    factory = httpx.AsyncClient
    monkeypatch.setattr(
        mail.httpx,
        "AsyncClient",
        lambda **kwargs: factory(transport=httpx.MockTransport(handler), **kwargs),
    )


async def seed_mailbox(session, *, tenant=TENANT_A, user=USER_A, **overrides):
    values = dict(
        tenant_id=tenant,
        user_id=user,
        email="sender@example.test",
        microsoft_user_id="microsoft-user-a",
        directory_tenant_id=str(DIRECTORY),
        connection_id=CONNECTION,
        access_token_encrypted=encrypt_secret("synthetic-access"),
        refresh_token_encrypted=encrypt_secret("synthetic-refresh"),
        token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        scopes_granted=SCOPES.split(),
        active=True,
    )
    values.update(overrides)
    entity = MicrosoftIntegration(**values)
    session.add(entity)
    await session.flush()
    return entity


def response(request, status=200, **payload):
    return httpx.Response(status, json=payload, request=request)


@pytest.mark.asyncio
async def test_authorization_pkce_scope_actor_and_single_use_state(redis_state):
    url = await mail.microsoft_authorization_url(context(), browser_nonce=BROWSER_NONCE)
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    assert parsed.netloc == "login.microsoftonline.com"
    assert parsed.path == f"/{DIRECTORY}/oauth2/v2.0/authorize"
    assert set(query["scope"][0].split()) == set(mail.SCOPES.split())
    key = "iaerp:microsoft-oauth:" + query["state"][0]
    state = json.loads(redis_state.values[key])
    assert state["tenant_id"] == str(TENANT_A)
    assert state["user_id"] == str(USER_A)
    assert redis_state.ttl[key] == 600
    expected = (
        base64.urlsafe_b64encode(hashlib.sha256(state["verifier"].encode()).digest())
        .decode()
        .rstrip("=")
    )
    assert query["code_challenge"] == [expected]
    assert query["code_challenge_method"] == ["S256"]
    assert "synthetic-secret" not in url
    with pytest.raises(HTTPException) as exc:
        await mail.microsoft_authorization_url(
            replace(context(), actor_type="SERVICE_ACCOUNT"), browser_nonce=BROWSER_NONCE
        )
    assert exc.value.status_code == 403
    with pytest.raises(HTTPException):
        await mail.microsoft_authorization_url(
            replace(context(), scopes=frozenset()), browser_nonce=BROWSER_NONCE
        )


@pytest.mark.asyncio
async def test_callback_encrypts_switches_only_own_actor_and_rejects_replay(
    monkeypatch, redis_state
):
    url = await mail.microsoft_authorization_url(context(), browser_nonce=BROWSER_NONCE)
    state = parse_qs(urlsplit(url).query)["state"][0]
    captured = []

    def handler(request):
        captured.append(request)
        if request.url.path.endswith("/token"):
            body = parse_qs(request.content.decode())
            assert body["grant_type"] == ["authorization_code"]
            assert body["code_verifier"]
            return response(
                request, access_token="new-access", refresh_token="new-refresh", scope=SCOPES
            )
        assert request.url.path == "/v1.0/me"
        return response(request, id="remote-user", mail="mailbox@example.test")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        for tenant, user in ((TENANT_A, USER_A), (TENANT_B, USER_B)):
            session.add(
                GmailIntegration(
                    tenant_id=tenant,
                    user_id=user,
                    email="old@example.test",
                    scopes_granted=[],
                    active=True,
                )
            )
        await session.commit()
        await mail.complete_microsoft_oauth(
            session, state=state, code="synthetic-code", browser_nonce=BROWSER_NONCE
        )
        await session.commit()
        ms = await mail.integration_for_actor(session, context())
        assert ms.email == "mailbox@example.test"
        assert ms.microsoft_user_id == "remote-user"
        assert decrypt_secret(ms.access_token_encrypted) == "new-access"
        assert decrypt_secret(ms.refresh_token_encrypted) == "new-refresh"
        assert await mail.integration_for_actor(session, context(TENANT_B, USER_B)) is None
        gmail_a = await session.scalar(
            select(GmailIntegration).where(GmailIntegration.tenant_id == TENANT_A)
        )
        gmail_b = await session.scalar(
            select(GmailIntegration).where(GmailIntegration.tenant_id == TENANT_B)
        )
        assert not gmail_a.active and gmail_b.active
        audit = await session.scalar(select(AuditEvent).where(AuditEvent.tenant_id == TENANT_A))
        assert audit.action == "communications.microsoft.connect"
        assert "new-access" not in json.dumps(audit.details)
        with pytest.raises(HTTPException) as exc:
            await mail.complete_microsoft_oauth(
                session, state=state, code="synthetic-code", browser_nonce=BROWSER_NONCE
            )
        assert exc.value.status_code == 400
        assert len(captured) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["revoked", "roles", "missing_scope"])
async def test_callback_revalidates_membership_and_scopes_before_storing(
    monkeypatch, redis_state, mutation
):
    url = await mail.microsoft_authorization_url(context(), browser_nonce=BROWSER_NONCE)
    state = parse_qs(urlsplit(url).query)["state"][0]
    calls = []

    def handler(request):
        calls.append(request)
        return response(
            request, access_token="access", refresh_token="refresh", scope="User.Read Mail.Send"
        )

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        if mutation != "missing_scope":
            membership = await session.scalar(
                select(Membership).where(Membership.user_id == USER_A)
            )
            if mutation == "revoked":
                membership.active = False
            else:
                membership.roles = ["viewer"]
            await session.commit()
        with pytest.raises(HTTPException) as exc:
            await mail.complete_microsoft_oauth(
                session, state=state, code="code", browser_nonce=BROWSER_NONCE
            )
        assert exc.value.status_code == (422 if mutation == "missing_scope" else 403)
        assert len(calls) == (1 if mutation == "missing_scope" else 0)
        assert await mail.integration_for_actor(session, context()) is None


@pytest.mark.asyncio
async def test_refresh_rotates_secret_but_preserves_connection_fingerprint(monkeypatch):
    def handler(request):
        assert request.url.path.endswith("/token")
        return response(
            request, access_token="refreshed-access", refresh_token="rotated-refresh", scope=SCOPES
        )

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        entity = await seed_mailbox(
            session, token_expires_at=datetime.now(UTC) - timedelta(minutes=1)
        )
        before = await mail.configured_sender(session, context())
        assert await mail.prepare_sender(session, context()) == "sender@example.test"
        after = await mail.configured_sender(session, context())
        assert before == after
        assert after.connection_fingerprint == "MICROSOFT:" + str(CONNECTION)
        assert decrypt_secret(entity.refresh_token_encrypted) == "rotated-refresh"
        with pytest.raises(HTTPException):
            await mail.prepare_sender(session, context(TENANT_B, USER_B))


@pytest.mark.asyncio
async def test_send_reserves_immutable_id_mime_attachments_and_thread(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["Prefer"] == 'IdType="ImmutableId"'
        if request.url.path == "/v1.0/me/messages":
            mime = BytesParser(policy=policy.default).parsebytes(base64.b64decode(request.content))
            assert mime["Message-ID"] == "<stable-ref@iaerp.test>"
            assert mime["To"] == "buyer@example.test"
            assert mime["Reply-To"] == "sender@example.test"
            assert mime["From"] == "Empresa <sender@example.test>"
            files = list(mime.iter_attachments())
            assert [item.get_filename() for item in files] == ["ride.pdf", "invoice.xml"]
            assert [item.get_payload(decode=True) for item in files] == [
                b"%PDF-synthetic",
                b"<synthetic/>",
            ]
            return response(request, 201, id="immutable-A/+==", conversationId="thread-A")
        assert request.url.path == "/v1.0/me/messages/immutable-A/+==/send"
        return response(request, 202)

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        await seed_mailbox(session)
        sent = await mail.send_email_with_thread(
            session,
            context(),
            recipient="buyer@example.test",
            subject="Synthetic invoice",
            message="Text",
            html_message="<p>Text</p>",
            sender_name="Empresa",
            reply_to="sender@example.test",
            provider_reference="stable-ref@iaerp.test",
            attachments=[
                ("ride.pdf", "application/pdf", b"%PDF-synthetic"),
                ("invoice.xml", "application/xml", b"<synthetic/>"),
            ],
        )
        assert sent.message_id == f"ms:{MAILBOX}:immutable-A/+=="
        assert sent.thread_id == f"ms:{MAILBOX}:thread-A"
        assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stage,status,rejected", [("draft", 503, True), ("send", 403, True), ("send", 503, False)]
)
async def test_send_failure_classification_no_retries(monkeypatch, stage, status, rejected):
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/send") or stage == "draft":
            return response(request, status)
        return response(request, 201, id="immutable", conversationId="thread")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        await seed_mailbox(session)
        with pytest.raises(HTTPException) as exc:
            await mail.send_email_with_thread(
                session,
                context(),
                recipient="buyer@example.test",
                subject="Subject",
                message="Text",
            )
        assert isinstance(exc.value, mail.MicrosoftSendRejected) is rejected
        assert len(calls) == (1 if stage == "draft" else 2)


@pytest.mark.asyncio
async def test_timeout_after_send_is_unknown_and_alias_never_falls_back(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/send"):
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        return response(request, 201, id="immutable", conversationId="thread")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        await seed_mailbox(session)
        with pytest.raises(mail.MicrosoftSendRejected):
            await mail.send_email_with_thread(
                session,
                context(),
                recipient="buyer@example.test",
                subject="Subject",
                message="Text",
                sender_address="alias@example.test",
            )
        assert not calls
        with pytest.raises(httpx.ReadTimeout):
            await mail.send_email_with_thread(
                session,
                context(),
                recipient="buyer@example.test",
                subject="Subject",
                message="Text",
            )
        assert len(calls) == 2


@pytest.mark.asyncio
async def test_reconcile_only_sent_reference_and_immutable_ids(monkeypatch):
    def handler(request):
        assert request.url.path == "/v1.0/me/mailFolders/sentitems/messages"
        assert request.url.params["$filter"] == "internetMessageId eq '<reference@iaerp.test>'"
        return response(request, value=[{"id": "sent-id", "conversationId": "sent-thread"}])

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        await seed_mailbox(session)
        sent = await mail.sent_for_reference(session, context(), "reference@iaerp.test")
        assert sent.message_id == f"ms:{MAILBOX}:sent-id"
        assert sent.thread_id == f"ms:{MAILBOX}:sent-thread"


@pytest.mark.asyncio
async def test_thread_pdf_refuses_other_provider_or_connection_and_unsafe_paging(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return response(request, value=[], **{"@odata.nextLink": "https://attacker.test/token"})

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        await seed_mailbox(session)
        for thread in ("gmail-old-thread", f"ms:{uuid.uuid4()}:old-ms-thread"):
            with pytest.raises(HTTPException) as exc:
                await mail.thread_pdfs(session, context(), thread_id=thread)
            assert exc.value.status_code == 409
        assert not calls
        with pytest.raises(HTTPException) as exc:
            await mail.thread_pdfs(session, context(), thread_id=f"ms:{MAILBOX}:thread")
        assert exc.value.status_code == 502
        assert len(calls) == 1


@pytest.mark.asyncio
async def test_sync_exact_sender_matching_tenant_isolation_and_repeat(monkeypatch):
    def handler(request):
        return response(
            request,
            value=[
                {
                    "id": "inbox-id",
                    "conversationId": "inbox-thread",
                    "subject": "Reply",
                    "from": {"emailAddress": {"address": "Buyer_1@example.test"}},
                    "bodyPreview": "Synthetic reply",
                }
            ],
        )

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        await seed_mailbox(session)
        leads = []
        for tenant, number, email in (
            (TENANT_A, "001", "buyer_1@example.test"),
            (TENANT_A, "002", "buyerX1@example.test"),
            (TENANT_B, "001", "buyer_1@example.test"),
        ):
            party = Party(
                tenant_id=tenant,
                name="Synthetic buyer",
                identification_type="OTHER",
                identification_number=number,
                roles=["CUSTOMER"],
                email=email,
            )
            session.add(party)
            await session.flush()
            lead = Lead(tenant_id=tenant, party_id=party.id, title="Synthetic lead")
            session.add(lead)
            await session.flush()
            leads.append(lead)
        first = await mail.sync_inbox(session, context())
        second = await mail.sync_inbox(session, context())
        assert first.activities_created == 1 and second.activities_created == 0
        activities = (await session.scalars(select(LeadActivity))).all()
        assert len(activities) == 1
        assert activities[0].lead_id == leads[0].id
        assert activities[0].tenant_id == TENANT_A
        assert activities[0].source_email_id == f"ms:{MAILBOX}:inbox-id"


@pytest.mark.parametrize(
    "url",
    [
        "https://graph.microsoft.com.attacker.test/v1.0/me/messages",
        "https://graph.microsoft.com@attacker.test/v1.0/me/messages",
        "http://graph.microsoft.com/v1.0/me/messages",
        "https://graph.microsoft.com:443/v1.0/me/messages",
        "https://graph.microsoft.com/v1.0/users/other/messages",
        "https://graph.microsoft.com/v1.0/me/messages#fragment",
    ],
)
def test_continuation_url_never_discloses_bearer_to_another_origin(url):
    with pytest.raises(HTTPException):
        mail._graph_url(url)


def test_directory_configuration_rejects_arbitrary_authority():
    with pytest.raises(ValidationError):
        Settings(MICROSOFT_TENANT_ID="../../attacker")


@pytest.mark.asyncio
async def test_reconsent_keeps_mailbox_ids_and_cursor_but_invalidates_previews(
    monkeypatch, redis_state
):
    current_remote = {"id": "microsoft-user-a"}

    def handler(request):
        if request.url.path.endswith("/token"):
            return response(
                request, access_token="new-access", refresh_token="new-refresh", scope=SCOPES
            )
        return response(request, id=current_remote["id"], mail="sender@example.test")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        cursor = datetime(2026, 1, 1, tzinfo=UTC)
        entity = await seed_mailbox(session, last_sync_at=cursor)
        await session.commit()
        before_sender = await mail.configured_sender(session, context())
        before_namespace = mail._mailbox_id(entity)
        url = await mail.microsoft_authorization_url(context(), browser_nonce=BROWSER_NONCE)
        state = parse_qs(urlsplit(url).query)["state"][0]
        await mail.complete_microsoft_oauth(
            session, state=state, code="same-mailbox", browser_nonce=BROWSER_NONCE
        )
        await session.commit()
        same = await mail.integration_for_actor(session, context())
        assert mail._mailbox_id(same) == before_namespace
        assert same.last_sync_at == cursor
        assert (await mail.configured_sender(session, context())).connection_fingerprint != (
            before_sender.connection_fingerprint
        )
        current_remote["id"] = "another-mailbox"
        url = await mail.microsoft_authorization_url(context(), browser_nonce=BROWSER_NONCE)
        state = parse_qs(urlsplit(url).query)["state"][0]
        await mail.complete_microsoft_oauth(
            session, state=state, code="different-mailbox", browser_nonce=BROWSER_NONCE
        )
        changed = await mail.integration_for_actor(session, context())
        assert mail._mailbox_id(changed) != before_namespace
        assert changed.last_sync_at is None
        with pytest.raises(HTTPException) as exc:
            await mail.thread_pdfs(
                session, context(), thread_id=f"ms:{before_namespace}:old-thread"
            )
        assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_thread_metadata_then_bounded_pdf_total_and_odata_escape(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path == "/v1.0/me/messages":
            assert request.url.params["$filter"] == "conversationId eq 'thread''A'"
            return response(
                request,
                value=[
                    {
                        "id": "message",
                        "conversationId": "thread'A",
                        "hasAttachments": True,
                        "from": {"emailAddress": {"address": "buyer@example.test"}},
                        "bodyPreview": "Signed document",
                    }
                ],
            )
        if request.url.path.endswith("/attachments"):
            assert request.url.params["$select"] == "id,name,contentType,size,isInline"
            return response(
                request,
                value=[
                    {
                        "@odata.type": "#microsoft.graph.fileAttachment",
                        "id": "large",
                        "size": 99999999,
                        "name": "large.pdf",
                        "contentType": "application/pdf",
                    },
                    {
                        "@odata.type": "#microsoft.graph.fileAttachment",
                        "id": "small",
                        "size": 6,
                        "name": "signed.pdf",
                        "contentType": "application/pdf",
                    },
                    {
                        "@odata.type": "#microsoft.graph.fileAttachment",
                        "id": "total-limit",
                        "size": 6,
                        "name": "second.pdf",
                        "contentType": "application/pdf",
                    },
                ],
            )
        assert request.url.path.endswith("/attachments/small")
        return response(request, contentBytes=base64.b64encode(b"%PDF-1").decode())

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        await seed_mailbox(session)
        checked, senders, pdfs = await mail.thread_pdfs(
            session, context(), thread_id=f"ms:{MAILBOX}:thread'A", max_bytes=8
        )
        assert checked == 1
        assert senders == [(f"ms:{MAILBOX}:message", "buyer@example.test")]
        assert len(pdfs) == 1 and pdfs[0].data == b"%PDF-1"
        assert len(calls) == 3


@pytest.mark.asyncio
async def test_pagination_limit_leaves_cursor_and_activities_untouched(monkeypatch):
    def handler(request):
        return response(
            request,
            value=[],
            **{"@odata.nextLink": mail.GRAPH + "/me/mailFolders/inbox/messages?$skiptoken=repeat"},
        )

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        entity = await seed_mailbox(session)
        with pytest.raises(HTTPException) as exc:
            await mail.sync_inbox(session, context())
        assert exc.value.status_code == 422
        assert entity.last_sync_at is None
        assert not (await session.scalars(select(LeadActivity))).all()


@pytest.mark.parametrize("value", ["", "  ", None])
def test_empty_directory_keeps_the_existing_application_usable(value):
    assert Settings(MICROSOFT_TENANT_ID=value).MICROSOFT_TENANT_ID is None


@pytest.mark.parametrize(
    "value",
    [
        "https://app.example.test/callback#token",
        "http://remote.test/callback",
        "https://name:secret@app.example.test/callback",  # pragma: allowlist secret -- test URL
    ],
)
def test_unsafe_callback_configuration_is_rejected(value):
    with pytest.raises(ValidationError):
        Settings(MICROSOFT_OAUTH_REDIRECT_URI=value)


@pytest.mark.asyncio
async def test_inbox_continuation_advances_across_bounded_batches(monkeypatch):
    monkeypatch.setattr(mail, "MAX_PAGES", 1)
    next_url = mail.GRAPH + "/me/mailFolders/inbox/messages?$skiptoken=second"
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.params.get("$skiptoken") == "second":
            return response(request, value=[])
        assert "receivedDateTime lt " in request.url.params["$filter"]
        return response(request, value=[], **{"@odata.nextLink": next_url})

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        entity = await seed_mailbox(session)
        first = await mail.sync_inbox(session, context())
        assert first.has_more and entity.last_sync_at is None
        assert entity.sync_next_link == next_url
        window_end = entity.sync_window_end_at
        second = await mail.sync_inbox(session, context())
        assert not second.has_more
        assert entity.sync_next_link is None and entity.sync_window_end_at is None
        assert entity.last_sync_at == window_end
        assert len(calls) == 2


@pytest.mark.asyncio
async def test_revoked_mailbox_owner_cannot_send_or_refresh_but_selection_stays_microsoft(
    monkeypatch,
):
    calls = []

    def handler(request):
        calls.append(request)
        raise AssertionError("Revoked owner must never reach Microsoft")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        await seed_mailbox(session)
        member = await session.scalar(select(Membership).where(Membership.user_id == USER_A))
        member.active = False
        await session.commit()
        assert await mail.integration_for_actor(session, context()) is not None
        with pytest.raises(mail.MicrosoftSendRejected) as exc:
            await mail.send_email_with_thread(
                session,
                replace(context(), actor_type="SYSTEM"),
                recipient="buyer@example.test",
                subject="Synthetic reminder",
                message="Text",
            )
        assert "no longer has access" in exc.value.detail
        assert not calls


@pytest.mark.asyncio
async def test_scheduler_rejects_member_without_collection_role(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        raise AssertionError("A viewer must never send a scheduled reminder")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        await seed_mailbox(session)
        member = await session.scalar(select(Membership).where(Membership.user_id == USER_A))
        member.roles = ["auditor"]
        await session.commit()
        with pytest.raises(mail.MicrosoftSendRejected) as exc:
            await mail.send_email_with_thread(
                session,
                replace(context(), actor_type="SYSTEM"),
                recipient="buyer@example.test",
                subject="Synthetic reminder",
                message="Text",
            )
        assert "cannot send collection reminders" in exc.value.detail
        assert not calls


@pytest.mark.asyncio
async def test_oauth_sets_scheduler_route_only_for_its_tenant_and_disconnect_keeps_selection(
    monkeypatch,
    redis_state,
):
    from app.models.email import EmailRoutingPolicy
    from app.services import email_accounts

    def handler(request):
        if request.url.path.endswith("/token"):
            return response(
                request, access_token="new-access", refresh_token="new-refresh", scope=SCOPES
            )
        return response(request, id="remote-a", mail="sender@example.test")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        session.add(EmailRoutingPolicy(tenant_id=TENANT_B, user_id=USER_B, provider="GOOGLE"))
        # Another actor's Gmail remains a valid connection, but may not take over
        # the scheduler when the operator disconnects its chosen Microsoft mailbox.
        session.add(Membership(tenant_id=TENANT_A, user_id=USER_B, roles=["owner"]))
        session.add(
            GmailIntegration(
                tenant_id=TENANT_A,
                user_id=USER_B,
                email="other@example.test",
                scopes_granted=[],
                active=True,
            )
        )
        await session.commit()
        url = await mail.microsoft_authorization_url(context(), browser_nonce=BROWSER_NONCE)
        state = parse_qs(urlsplit(url).query)["state"][0]
        await mail.complete_microsoft_oauth(
            session, state=state, code="route-a", browser_nonce=BROWSER_NONCE
        )
        await session.commit()
        route_a = await session.get(EmailRoutingPolicy, TENANT_A)
        route_b = await session.get(EmailRoutingPolicy, TENANT_B)
        assert route_a.user_id == USER_A and route_a.provider == "MICROSOFT"
        assert route_b.user_id == USER_B and route_b.provider == "GOOGLE"
        selected = await email_accounts.integration_for_tenant(session, TENANT_A)
        assert isinstance(selected, MicrosoftIntegration) and selected.user_id == USER_A
        await mail.disconnect_microsoft(session, context())
        await session.commit()
        assert await email_accounts.integration_for_tenant(session, TENANT_A) is None
        assert route_a.user_id == USER_A and route_a.provider == "MICROSOFT"


@pytest.mark.asyncio
async def test_connection_epoch_changed_after_read_rejects_before_any_graph_post(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        raise AssertionError("Changed connection must be rejected before provider effects")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as caller:
        entity = await seed_mailbox(caller)
        await caller.commit()
        old_epoch = "MICROSOFT:" + str(entity.connection_id)
        assert await mail.integration_for_actor(caller, context()) is entity
        async with SessionFactory() as oauth, oauth.begin():
            changed = await mail.integration_for_actor(oauth, context())
            changed.connection_id = uuid.uuid4()
        with pytest.raises(mail.MicrosoftSendRejected) as exc:
            await mail.send_email_with_thread(
                caller,
                context(),
                recipient="buyer@example.test",
                subject="Pinned",
                message="Text",
                expected_connection=old_epoch,
            )
        assert exc.value.status_code == 422 and "cambió" in exc.value.detail
        assert not calls


@pytest.mark.asyncio
async def test_rollback_after_send_timeout_can_refresh_old_pair_and_reconcile_only(monkeypatch):
    token_posts, draft_posts, send_posts, sent_lookups = [], [], [], []

    def handler(request):
        if request.url.path.endswith("/token"):
            form = parse_qs(request.content.decode())
            token_posts.append(form["refresh_token"][0])
            # Microsoft documents that refresh does not itself revoke the old
            # refresh token. The same committed token remains usable on rollback.
            assert form["refresh_token"] == ["synthetic-refresh"]
            return response(
                request, access_token="new-access", refresh_token="new-refresh", scope=SCOPES
            )
        if request.url.path == "/v1.0/me/messages":
            draft_posts.append(request)
            return response(request, 201, id="immutable", conversationId="conversation")
        if request.url.path.endswith("/send"):
            send_posts.append(request)
            raise httpx.ReadTimeout("Synthetic send accepted, response lost", request=request)
        assert request.url.path == "/v1.0/me/mailFolders/sentitems/messages"
        sent_lookups.append(request)
        assert request.headers["Authorization"] == "Bearer new-access"
        return response(request, value=[{"id": "immutable", "conversationId": "conversation"}])

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as caller:
        await seed_mailbox(caller, token_expires_at=datetime.now(UTC) - timedelta(minutes=1))
        await caller.commit()
        with pytest.raises(httpx.ReadTimeout):
            await mail.send_email_with_thread(
                caller,
                context(),
                recipient="buyer@example.test",
                subject="Synthetic",
                message="Text",
                provider_reference="rollback-reference@iaerp.test",
                expected_connection="MICROSOFT:" + str(CONNECTION),
            )
        await caller.rollback()
    async with SessionFactory() as retry:
        stored = await mail.integration_for_actor(retry, context())
        assert decrypt_secret(stored.refresh_token_encrypted) == "synthetic-refresh"
        receipt = await mail.sent_for_reference(retry, context(), "rollback-reference@iaerp.test")
        assert receipt.message_id == f"ms:{MAILBOX}:immutable"
        await retry.commit()
    assert token_posts == ["synthetic-refresh", "synthetic-refresh"]
    assert len(draft_posts) == len(send_posts) == len(sent_lookups) == 1
    async with SessionFactory() as verify:
        stored = await mail.integration_for_actor(verify, context())
        assert decrypt_secret(stored.refresh_token_encrypted) == "new-refresh"


@pytest.mark.asyncio
async def test_concurrent_expired_token_renewals_use_one_token_post(monkeypatch):
    calls = []
    entered, release = asyncio.Event(), asyncio.Event()

    async def handler(request):
        assert request.url.path.endswith("/token")
        calls.append(request)
        entered.set()
        await release.wait()
        return response(
            request, access_token="new-access", refresh_token="new-refresh", scope=SCOPES
        )

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as seed:
        await seed_mailbox(seed, token_expires_at=datetime.now(UTC) - timedelta(minutes=1))
        await seed.commit()

    async def prepare():
        async with SessionFactory() as caller:
            # Load the expired account before acquiring the update lock: the
            # second request must repopulate this object after the first commits.
            await mail.integration_for_actor(caller, context())
            sender = await mail.prepare_sender(caller, context())
            await caller.commit()
            return sender

    first = asyncio.create_task(prepare())
    await asyncio.wait_for(entered.wait(), timeout=3)
    second = asyncio.create_task(prepare())
    try:
        await asyncio.sleep(0.05)
        assert len(calls) == 1
    finally:
        release.set()
    results = await asyncio.wait_for(asyncio.gather(first, second), timeout=3)
    assert results == ["sender@example.test", "sender@example.test"]
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_scheduler_reloads_revoked_roles_from_an_existing_identity_map(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        raise AssertionError("Revoked role must not reach Microsoft")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as caller:
        await seed_mailbox(caller)
        await caller.commit()
        member = await caller.scalar(select(Membership).where(Membership.user_id == USER_A))
        assert member.roles == ["owner"]
        async with SessionFactory() as admin, admin.begin():
            changed = await admin.scalar(select(Membership).where(Membership.user_id == USER_A))
            changed.roles = ["auditor"]
        with pytest.raises(mail.MicrosoftSendRejected) as exc:
            await mail.send_email_with_thread(
                caller,
                replace(context(), actor_type="SYSTEM"),
                recipient="buyer@example.test",
                subject="Synthetic",
                message="Text",
            )
        assert "cannot send collection reminders" in exc.value.detail
        assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize("proof", [None, "other-browser-proof-0123456789abcdef", "short"])
async def test_browser_proof_missing_or_wrong_never_consumes_state_or_calls_graph(
    monkeypatch,
    redis_state,
    proof,
):
    url = await mail.microsoft_authorization_url(context(), browser_nonce=BROWSER_NONCE)
    state = parse_qs(urlsplit(url).query)["state"][0]
    key = "iaerp:microsoft-oauth:" + state
    before = redis_state.values[key]
    calls = []

    def handler(request):
        calls.append(request)
        raise AssertionError("A browser without the proof must never reach Microsoft")

    async def forbidden_context(*args, **kwargs):
        pytest.fail("Browser binding must be checked before local identity or database writes")

    graph_mock(monkeypatch, handler)
    monkeypatch.setattr(mail, "_callback_context", forbidden_context)
    async with SessionFactory() as session:
        with pytest.raises(HTTPException) as exc:
            await mail.complete_microsoft_oauth(
                session,
                state=state,
                code="synthetic-code",
                browser_nonce=proof,
            )
        assert exc.value.status_code == 400
    assert redis_state.values[key] == before
    assert not calls


@pytest.mark.asyncio
async def test_browser_nonce_stays_secret_and_cannot_complete_another_flow(
    monkeypatch, redis_state
):
    nonce_a = "synthetic-browser-a-proof-" + "a" * 32
    nonce_b = "synthetic-browser-b-proof-" + "b" * 32
    url_a = await mail.microsoft_authorization_url(context(), browser_nonce=nonce_a)
    url_b = await mail.microsoft_authorization_url(context(), browser_nonce=nonce_b)
    state_a = parse_qs(urlsplit(url_a).query)["state"][0]
    state_b = parse_qs(urlsplit(url_b).query)["state"][0]
    assert state_a != state_b
    for state, nonce, url in ((state_a, nonce_a, url_a), (state_b, nonce_b, url_b)):
        stored = redis_state.values["iaerp:microsoft-oauth:" + state]
        payload = json.loads(stored)
        assert nonce not in url and nonce not in stored
        assert (
            payload["browser_nonce_hash"]
            == hashlib.sha256(("microsoft365:" + nonce).encode()).hexdigest()
        )
        assert redis_state.ttl["iaerp:microsoft-oauth:" + state] == 600

    def handler(request):
        pytest.fail("Proof from another flow must not contact Graph")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        with pytest.raises(HTTPException) as exc:
            await mail.complete_microsoft_oauth(
                session,
                state=state_a,
                code="synthetic-code",
                browser_nonce=nonce_b,
            )
        assert exc.value.status_code == 400
    assert "iaerp:microsoft-oauth:" + state_a in redis_state.values
    assert "iaerp:microsoft-oauth:" + state_b in redis_state.values


@pytest.mark.asyncio
async def test_legacy_unbound_state_is_rejected_without_consuming_or_contacting_graph(
    monkeypatch,
    redis_state,
):
    url = await mail.microsoft_authorization_url(context(), browser_nonce=BROWSER_NONCE)
    state = parse_qs(urlsplit(url).query)["state"][0]
    key = "iaerp:microsoft-oauth:" + state
    payload = json.loads(redis_state.values[key])
    del payload["browser_nonce_hash"]
    redis_state.values[key] = json.dumps(payload)

    def handler(request):
        pytest.fail("Legacy unbound OAuth state must not contact Graph")

    graph_mock(monkeypatch, handler)
    async with SessionFactory() as session:
        with pytest.raises(HTTPException) as exc:
            await mail.complete_microsoft_oauth(
                session,
                state=state,
                code="synthetic-code",
                browser_nonce=BROWSER_NONCE,
            )
        assert exc.value.status_code == 400
    assert key in redis_state.values
