"""Delegated Microsoft 365 mail. Never retry an ambiguous Graph send.

Draft + send with ImmutableId preserves message/conversation IDs for the same
invoice confirmation and contract-reply flows used by the Gmail adapter.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr
from typing import Any, cast
from urllib.parse import quote, urlencode, urlsplit

import httpx
from fastapi import HTTPException
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.core.config import get_settings
from app.core.ios_permissions import IOS_COLLECTION_WRITER_ROLES
from app.models.crm import GmailIntegration, Lead, LeadActivity, MicrosoftIntegration
from app.models.masters import Party
from app.models.platform import Membership, Tenant, User
from app.schemas.crm import GmailSyncResult
from app.services.fiscal_settings import decrypt_secret, encrypt_secret
from app.services.unit_of_work import append_audit

settings = get_settings()
GRAPH = "https://graph.microsoft.com/v1.0"
# ReadWrite is necessary to reserve a draft ID before sending (not directory write).
REQUIRED_SCOPES = frozenset({"User.Read", "Mail.ReadWrite", "Mail.Send"})
SCOPES = "offline_access User.Read Mail.ReadWrite Mail.Send"
MAX_MAIL_BYTES = 3 * 1024 * 1024
MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PAGES = 10
MAX_MESSAGES = 500
PREFIX = "ms:"


@dataclass(frozen=True)
class MicrosoftSentMessage:
    message_id: str
    thread_id: str


@dataclass(frozen=True)
class MicrosoftThreadPdf:
    message_id: str
    sender: str
    snippet: str
    file_name: str
    data: bytes


@dataclass(frozen=True)
class MicrosoftInvoiceSender:
    mailbox: str
    address: str
    connection_fingerprint: str


class MicrosoftSendRejected(HTTPException):
    """No send was accepted; unlike a timeout after POST /send this is retryable."""


def configured() -> bool:
    return bool(
        settings.MICROSOFT_CLIENT_ID
        and settings.MICROSOFT_CLIENT_SECRET
        and settings.MICROSOFT_TENANT_ID
        and settings.MICROSOFT_OAUTH_REDIRECT_URI
    )


def _authority() -> str:
    if not configured():
        raise HTTPException(503, "Microsoft 365 OAuth is not configured")
    return f"https://login.microsoftonline.com/{settings.MICROSOFT_TENANT_ID}/oauth2/v2.0"


def _scopes(value: object) -> set[str]:
    if not isinstance(value, str):
        return set()
    return {item.rsplit("/", 1)[-1].casefold() for item in value.split()}


def _required_scopes(value: object) -> None:
    if not {item.casefold() for item in REQUIRED_SCOPES} <= _scopes(value):
        raise HTTPException(422, "Reconnect Microsoft 365 and grant mail permissions")


def _expiry(tokens: dict[str, Any]) -> datetime:
    try:
        seconds = int(tokens.get("expires_in", 3600))
        if not 1 <= seconds <= 86400:
            raise ValueError
    except (ValueError, TypeError, OverflowError) as exc:
        raise HTTPException(502, "Microsoft 365 returned an invalid token expiry") from exc
    return datetime.now(UTC) + timedelta(seconds=seconds)


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(502, "Microsoft 365 returned an invalid response") from exc
    if not isinstance(payload, dict):
        raise HTTPException(502, "Microsoft 365 returned an invalid response")
    return cast(dict[str, Any], payload)


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Prefer": 'IdType="ImmutableId"'}


def _mailbox_id(entity: MicrosoftIntegration) -> uuid.UUID:
    """Stable mailbox namespace survives reconsent, unlike the credential epoch."""
    return uuid.uuid5(
        uuid.NAMESPACE_URL, entity.directory_tenant_id + ":" + entity.microsoft_user_id
    )


def _raw_id(value: str, connection_id: uuid.UUID | None = None) -> str:
    parts = value.split(":", 2)
    if len(parts) != 3 or parts[0] != "ms" or not 1 <= len(parts[2]) <= 472:
        raise HTTPException(409, "This email belongs to another mail connection")
    try:
        stored_connection = uuid.UUID(parts[1])
    except ValueError as exc:
        raise HTTPException(409, "This email belongs to another mail connection") from exc
    if connection_id is not None and stored_connection != connection_id:
        raise HTTPException(409, "This email belongs to a previous Microsoft 365 connection")
    return parts[2]


def _id(value: object, connection_id: uuid.UUID) -> str:
    if not isinstance(value, str) or not value or len(value) > 472:
        raise HTTPException(502, "Microsoft 365 returned an invalid message identifier")
    return f"{PREFIX}{connection_id}:{value}"


def _graph_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "graph.microsoft.com"
        or parsed.username is not None
        or parsed.password is not None
        or not parsed.path.startswith("/v1.0/me/")
        or parsed.fragment
    ):
        raise HTTPException(502, "Microsoft 365 returned an unsafe continuation URL")
    return value


def _browser_nonce_hash(nonce: str) -> str:
    if not 32 <= len(nonce) <= 128:
        raise HTTPException(400, "Microsoft OAuth browser proof is invalid")
    return hashlib.sha256(("microsoft365:" + nonce).encode()).hexdigest()


async def microsoft_authorization_url(context: AuthContext, *, browser_nonce: str) -> str:
    authority = _authority()
    if context.actor_type != "USER" or "communications:write" not in context.scopes:
        raise HTTPException(403, "A user with communication permission must connect Microsoft 365")
    browser_nonce_hash = _browser_nonce_hash(browser_nonce)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await redis.setex(
            f"iaerp:microsoft-oauth:{state}",
            600,
            json.dumps(
                {
                    "tenant_id": str(context.tenant_id),
                    "user_id": context.actor_id,
                    "roles": sorted(context.roles),
                    "scopes": sorted(context.scopes),
                    "verifier": verifier,
                    "browser_nonce_hash": browser_nonce_hash,
                }
            ),
        )
    finally:
        await redis.aclose()
    return (
        authority
        + "/authorize?"
        + urlencode(
            {
                "client_id": settings.MICROSOFT_CLIENT_ID,
                "redirect_uri": settings.MICROSOFT_OAUTH_REDIRECT_URI,
                "response_type": "code",
                "response_mode": "query",
                "scope": SCOPES,
                "prompt": "select_account",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
    )


async def _callback_context(session: AsyncSession, payload: dict[str, Any]) -> AuthContext:
    try:
        tenant_id, user_id = uuid.UUID(payload["tenant_id"]), uuid.UUID(payload["user_id"])
        scopes = frozenset(payload["scopes"])
        roles = frozenset(payload["roles"])
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(400, "Microsoft OAuth state is invalid") from exc
    # Match current local identity and roles. Old consent cannot restore revoked membership.
    tenant = await session.scalar(
        select(Tenant).where(Tenant.id == tenant_id, Tenant.active.is_(True)).with_for_update()
    )
    member = await session.scalar(
        select(Membership)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.tenant_id == tenant_id,
            Membership.user_id == user_id,
            Membership.active.is_(True),
            User.active.is_(True),
        )
    )
    if (
        tenant is None
        or member is None
        or frozenset(member.roles) != roles
        or "communications:write" not in scopes
    ):
        raise HTTPException(403, "Microsoft 365 connection permission is no longer valid")
    return AuthContext(
        actor_id=str(user_id),
        actor_type="USER",
        tenant_id=tenant_id,
        roles=roles,
        scopes=scopes,
        token_id="microsoft-oauth",
    )


async def complete_microsoft_oauth(
    session: AsyncSession,
    *,
    state: str,
    code: str,
    browser_nonce: str | None,
) -> None:
    # State and PKCE bind the response to the authorization request, but do not
    # prove it returned to the browser that began that request. Check a separate
    # secret before consuming state or contacting Microsoft so a shared URL cannot
    # attach another person's mailbox to the initiating IAERP actor.
    if browser_nonce is None:
        raise HTTPException(400, "Microsoft OAuth must return to the browser that started it")
    browser_nonce_hash = _browser_nonce_hash(browser_nonce)
    authority = _authority()
    redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        key = f"iaerp:microsoft-oauth:{state}"
        raw = await redis.get(key)
        if raw is None:
            raise HTTPException(400, "Microsoft OAuth state is invalid or expired")
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict) or not isinstance(payload.get("verifier"), str):
                raise ValueError
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, "Microsoft OAuth state is invalid") from exc
        expected_hash = payload.get("browser_nonce_hash")
        if not isinstance(expected_hash, str) or not hmac.compare_digest(
            expected_hash,
            browser_nonce_hash,
        ):
            raise HTTPException(400, "Microsoft OAuth must return to the browser that started it")
        # Missing or wrong browser proofs never consume a legitimate pending flow.
        # A matching flow remains single-use even under concurrent callbacks.
        consumed = await redis.getdel(key)
        if consumed is None or consumed != raw:
            raise HTTPException(400, "Microsoft OAuth state is invalid or expired")
    finally:
        await redis.aclose()
    context = await _callback_context(session, payload)
    secret = settings.MICROSOFT_CLIENT_SECRET
    if secret is None:
        raise HTTPException(503, "Microsoft 365 OAuth is not configured")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                authority + "/token",
                data={
                    "client_id": settings.MICROSOFT_CLIENT_ID,
                    "client_secret": secret.get_secret_value(),
                    "code": code,
                    "code_verifier": payload["verifier"],
                    "redirect_uri": settings.MICROSOFT_OAUTH_REDIRECT_URI,
                    "grant_type": "authorization_code",
                    "scope": SCOPES,
                },
            )
            if response.is_error:
                raise HTTPException(400, "Microsoft 365 authorization failed")
            tokens = _json(response)
            _required_scopes(tokens.get("scope"))
            token = tokens.get("access_token")
            refresh = tokens.get("refresh_token")
            if (
                not isinstance(token, str)
                or not token
                or not isinstance(refresh, str)
                or not refresh
            ):
                raise HTTPException(422, "Microsoft 365 did not grant an offline mail connection")
            profile_response = await client.get(
                GRAPH + "/me",
                headers=_headers(token),
                params={"$select": "id,mail,userPrincipalName"},
            )
            if profile_response.is_error:
                raise HTTPException(400, "Microsoft 365 could not read the mailbox identity")
            profile = _json(profile_response)
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Microsoft 365 authorization is unavailable") from exc
    email = profile.get("mail") or profile.get("userPrincipalName")
    user_id = profile.get("id")
    if (
        not isinstance(email, str)
        or "@" not in email
        or len(email) > 320
        or not isinstance(user_id, str)
        or not user_id
        or len(user_id) > 200
    ):
        raise HTTPException(422, "Microsoft 365 did not return a usable mailbox")
    entity = await session.scalar(
        select(MicrosoftIntegration).where(
            MicrosoftIntegration.tenant_id == context.tenant_id,
            MicrosoftIntegration.user_id == uuid.UUID(context.actor_id),
        )
    )
    if entity is None:
        entity = MicrosoftIntegration(
            tenant_id=context.tenant_id,
            user_id=uuid.UUID(context.actor_id),
            email=email,
            microsoft_user_id=user_id,
            directory_tenant_id=str(settings.MICROSOFT_TENANT_ID),
            scopes_granted=[],
        )
        session.add(entity)
    same_mailbox = entity.microsoft_user_id == user_id and entity.directory_tenant_id == str(
        settings.MICROSOFT_TENANT_ID
    )
    entity.email, entity.microsoft_user_id = email, user_id
    entity.connection_id = uuid.uuid4()
    entity.directory_tenant_id = str(settings.MICROSOFT_TENANT_ID)
    entity.access_token_encrypted = encrypt_secret(token)
    entity.refresh_token_encrypted = encrypt_secret(refresh)
    entity.token_expires_at = _expiry(tokens)
    entity.scopes_granted = sorted(_scopes(tokens["scope"]))
    entity.active, entity.sync_enabled = True, True
    if not same_mailbox:
        entity.last_sync_at = None
        entity.sync_next_link = None
        entity.sync_window_end_at = None
    google = await session.scalar(
        select(GmailIntegration).where(
            GmailIntegration.tenant_id == context.tenant_id,
            GmailIntegration.user_id == uuid.UUID(context.actor_id),
        )
    )
    if google is not None:
        google.active = False
    await session.flush()
    from app.services.email_accounts import select_scheduler_account

    await select_scheduler_account(
        session,
        tenant_id=context.tenant_id,
        user_id=uuid.UUID(context.actor_id),
        provider="MICROSOFT",
    )
    await append_audit(
        session,
        context=context,
        action="communications.microsoft.connect",
        entity_type="MicrosoftIntegration",
        entity_id=str(entity.id),
        correlation_id=str(uuid.uuid4()),
        idempotency_key=hashlib.sha256(state.encode()).hexdigest(),
        details={"provider": "MICROSOFT", "scopes": entity.scopes_granted},
    )


async def integration_for_actor(
    session: AsyncSession,
    context: AuthContext,
) -> MicrosoftIntegration | None:
    return cast(
        MicrosoftIntegration | None,
        await session.scalar(
            select(MicrosoftIntegration).where(
                MicrosoftIntegration.tenant_id == context.tenant_id,
                MicrosoftIntegration.user_id == uuid.UUID(context.actor_id),
                MicrosoftIntegration.active.is_(True),
            )
        ),
    )


async def integration_for_tenant(
    session: AsyncSession,
    tenant_id: uuid.UUID,
) -> MicrosoftIntegration | None:
    return cast(
        MicrosoftIntegration | None,
        await session.scalar(
            select(MicrosoftIntegration)
            .where(
                MicrosoftIntegration.tenant_id == tenant_id,
                MicrosoftIntegration.active.is_(True),
            )
            .order_by(MicrosoftIntegration.updated_at.desc())
            .limit(1)
        ),
    )


async def disconnect_microsoft(session: AsyncSession, context: AuthContext) -> None:
    entity = await integration_for_actor(session, context)
    if entity:
        entity.active, entity.sync_enabled = False, False
        entity.sync_next_link = None
        entity.sync_window_end_at = None
        entity.access_token_encrypted = None
        entity.refresh_token_encrypted = None
        await session.flush()


async def _active_actor(session: AsyncSession, context: AuthContext) -> None:
    member = await session.scalar(
        select(Membership)
        .join(User, User.id == Membership.user_id)
        .join(Tenant, Tenant.id == Membership.tenant_id)
        .where(
            Membership.tenant_id == context.tenant_id,
            Membership.user_id == uuid.UUID(context.actor_id),
            Membership.active.is_(True),
            User.active.is_(True),
            Tenant.active.is_(True),
        )
        .execution_options(populate_existing=True)
    )
    if member is None:
        raise HTTPException(403, "Microsoft 365 mailbox owner no longer has access to this company")
    if context.actor_type == "SYSTEM" and IOS_COLLECTION_WRITER_ROLES.isdisjoint(member.roles):
        raise HTTPException(403, "Microsoft 365 mailbox owner cannot send collection reminders")


async def _access_token(
    session: AsyncSession,
    context: AuthContext,
) -> tuple[MicrosoftIntegration, str]:
    # Serialize refresh and both provider POSTs against reconnect/disconnect.
    # Populate cached ORM objects from the row after waiting for its lock.
    entity = await session.scalar(
        select(MicrosoftIntegration)
        .where(
            MicrosoftIntegration.tenant_id == context.tenant_id,
            MicrosoftIntegration.user_id == uuid.UUID(context.actor_id),
            MicrosoftIntegration.active.is_(True),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    await _active_actor(session, context)
    if entity is None or not entity.access_token_encrypted:
        raise HTTPException(422, "Microsoft 365 is not connected")
    _required_scopes(" ".join(entity.scopes_granted))
    if entity.directory_tenant_id != str(settings.MICROSOFT_TENANT_ID):
        raise HTTPException(422, "Reconnect Microsoft 365 for the configured directory")
    expiry = entity.token_expires_at
    if expiry is not None and expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    if expiry and expiry > datetime.now(UTC) + timedelta(seconds=30):
        return entity, decrypt_secret(entity.access_token_encrypted)
    secret = settings.MICROSOFT_CLIENT_SECRET
    if not entity.refresh_token_encrypted or secret is None:
        raise HTTPException(422, "Microsoft 365 must be reconnected")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                _authority() + "/token",
                data={
                    "client_id": settings.MICROSOFT_CLIENT_ID,
                    "client_secret": secret.get_secret_value(),
                    "refresh_token": decrypt_secret(entity.refresh_token_encrypted),
                    "grant_type": "refresh_token",
                    "scope": SCOPES,
                },
            )
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Microsoft 365 token renewal is unavailable") from exc
    if response.is_error:
        raise HTTPException(422, "Microsoft 365 must be reconnected")
    tokens = _json(response)
    _required_scopes(tokens.get("scope"))
    token = tokens.get("access_token")
    if not isinstance(token, str) or not token:
        raise HTTPException(422, "Microsoft 365 must be reconnected")
    # Keep refresh in this caller's UOW. A later business rollback can discard
    # the newer pair, but Microsoft does NOT revoke the old refresh token just
    # because it was used: https://learn.microsoft.com/en-us/entra/identity-platform/refresh-tokens
    # A retry can renew with that pair again and perform read-only reconciliation.
    entity.access_token_encrypted = encrypt_secret(token)
    refresh = tokens.get("refresh_token")
    if isinstance(refresh, str) and refresh:
        entity.refresh_token_encrypted = encrypt_secret(refresh)
    entity.token_expires_at = _expiry(tokens)
    entity.scopes_granted = sorted(_scopes(tokens["scope"]))
    await session.flush()
    return entity, token


async def mailbox_identity(session: AsyncSession, context: AuthContext) -> str:
    """Stable provider+mailbox namespace; distinct from the OAuth credential epoch."""
    entity = await integration_for_actor(session, context)
    if entity is None:
        raise HTTPException(422, "Microsoft 365 is not connected")
    return "MICROSOFT:" + str(_mailbox_id(entity))


async def configured_sender(
    session: AsyncSession,
    context: AuthContext,
    *,
    alias: str | None = None,
) -> MicrosoftInvoiceSender:
    await _active_actor(session, context)
    entity = await integration_for_actor(session, context)
    if entity is None or not entity.access_token_encrypted:
        raise HTTPException(422, "Microsoft 365 is not connected")
    _required_scopes(" ".join(entity.scopes_granted))
    fingerprint = "MICROSOFT:" + str(entity.connection_id)
    sender = MicrosoftInvoiceSender(entity.email, alias or entity.email, fingerprint)
    await verify_sender_alias(session, context, sender)
    return sender


async def verify_sender_alias(
    session: AsyncSession,
    context: AuthContext,
    sender: MicrosoftInvoiceSender,
) -> None:
    # Send-as shared mailboxes need a separately reviewed delegated permission.
    # Never silently use the connected personal mailbox for a configured alias.
    if sender.address.casefold() != sender.mailbox.casefold():
        raise HTTPException(422, "Microsoft 365 sender must match the connected mailbox")


async def prepare_sender(session: AsyncSession, context: AuthContext) -> str:
    entity, _ = await _access_token(session, context)
    return entity.email


async def send_email_with_thread(
    session: AsyncSession,
    context: AuthContext,
    *,
    recipient: str,
    subject: str,
    message: str,
    html_message: str | None = None,
    attachments: list[tuple[str, str, bytes]] | None = None,
    sender_address: str | None = None,
    sender_name: str | None = None,
    reply_to: str | None = None,
    provider_reference: str | None = None,
    expected_connection: str | None = None,
) -> MicrosoftSentMessage:
    try:
        entity, token = await _access_token(session, context)
        if expected_connection is not None and expected_connection != "MICROSOFT:" + str(
            entity.connection_id
        ):
            raise HTTPException(422, "La cuenta de correo cambió. Revisa el envío.")
        sender = await configured_sender(session, context, alias=sender_address)
        email = EmailMessage()
        email["From"] = formataddr((sender_name or "", sender.address))
        email["To"], email["Subject"] = recipient, subject
        if reply_to:
            email["Reply-To"] = reply_to
        if provider_reference:
            email["Message-ID"] = f"<{provider_reference}>"
        email.set_content(message)
        if html_message:
            email.add_alternative(html_message, subtype="html")
        for name, content_type, data in attachments or []:
            main, sub = content_type.split("/", 1)
            email.add_attachment(data, maintype=main, subtype=sub, filename=name)
        raw = base64.b64encode(email.as_bytes()).decode()
        if len(raw.encode()) > MAX_MAIL_BYTES:
            raise HTTPException(422, "Microsoft 365 email exceeds the 3 MiB attachment limit")
    except (HTTPException, httpx.HTTPError, ValueError, KeyError, RuntimeError) as exc:
        detail = (
            exc.detail
            if isinstance(exc, HTTPException)
            else "Microsoft 365 could not prepare email"
        )
        raise MicrosoftSendRejected(422, detail) from exc
    headers = _headers(token)
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            draft = await client.post(
                GRAPH + "/me/messages",
                headers={**headers, "Content-Type": "text/plain"},
                content=raw,
            )
    except httpx.HTTPError as exc:
        raise MicrosoftSendRejected(503, "Microsoft 365 could not prepare the draft") from exc
    if draft.status_code != 201:
        raise MicrosoftSendRejected(502, "Microsoft 365 rejected the draft")
    try:
        draft_data = _json(draft)
        message_id = _id(draft_data.get("id"), _mailbox_id(entity))
        thread_id = _id(draft_data.get("conversationId"), _mailbox_id(entity))
    except HTTPException as exc:
        raise MicrosoftSendRejected(502, "Microsoft 365 returned an invalid draft") from exc
    # Everything after this point is a potential accepted send. Caller keeps its
    # durable claim if the connection dies; never translate timeout/5xx to retryable.
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            GRAPH + "/me/messages/" + quote(_raw_id(message_id), safe="") + "/send",
            headers=headers,
        )
    if response.status_code in {400, 401, 403, 404, 413, 429}:
        raise MicrosoftSendRejected(502, "Microsoft 365 rejected the email")
    if response.status_code != 202:
        raise HTTPException(502, "Microsoft 365 send status is unknown; reconcile before retrying")
    return MicrosoftSentMessage(message_id, thread_id)


async def sent_for_reference(
    session: AsyncSession,
    context: AuthContext,
    reference: str,
) -> MicrosoftSentMessage | None:
    entity, token = await _access_token(session, context)
    literal = ("<" + reference + ">").replace("'", "''")
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get(
            GRAPH + "/me/mailFolders/sentitems/messages",
            headers=_headers(token),
            params={
                "$filter": f"internetMessageId eq '{literal}'",
                "$select": "id,conversationId",
                "$top": 2,
            },
        )
    if response.is_error:
        raise HTTPException(502, "Microsoft 365 could not reconcile the sent email")
    matches = _json(response).get("value", [])
    if isinstance(matches, list) and len(matches) == 1 and isinstance(matches[0], dict):
        return MicrosoftSentMessage(
            _id(matches[0].get("id"), _mailbox_id(entity)),
            _id(matches[0].get("conversationId"), _mailbox_id(entity)),
        )
    return None


async def find_sent_reference(
    session: AsyncSession,
    context: AuthContext,
    reference: str,
) -> str | None:
    sent = await sent_for_reference(session, context, reference)
    return sent.message_id if sent else None


async def _get_json(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    params: dict[str, Any] | None = None,
    *,
    max_bytes: int = 2 * 1024 * 1024,
) -> dict[str, Any]:
    async with client.stream("GET", _graph_url(url), headers=headers, params=params) as response:
        if response.is_error:
            raise HTTPException(502, "Microsoft 365 could not read mail")
        body = bytearray()
        async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
            if len(body) + len(chunk) > max_bytes:
                raise HTTPException(422, "Microsoft 365 mail response exceeds its size limit")
            body.extend(chunk)
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(502, "Microsoft 365 returned invalid mail data") from exc
    if not isinstance(payload, dict):
        raise HTTPException(502, "Microsoft 365 returned invalid mail data")
    return cast(dict[str, Any], payload)


async def _pages(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    params: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for _ in range(MAX_PAGES):
        payload = await _get_json(client, url, headers, params)
        values = payload.get("value")
        if not isinstance(values, list) or any(not isinstance(item, dict) for item in values):
            raise HTTPException(502, "Microsoft 365 returned invalid mail data")
        result.extend(values)
        if len(result) > MAX_MESSAGES:
            raise HTTPException(422, "Microsoft 365 mail batch is too large")
        next_url = payload.get("@odata.nextLink")
        if not next_url:
            return result
        if not isinstance(next_url, str):
            raise HTTPException(502, "Microsoft 365 returned an invalid continuation")
        url, params = _graph_url(next_url), None
    raise HTTPException(422, "Microsoft 365 mail batch exceeds the page limit")


def _sender(message: dict[str, Any]) -> str:
    origin = message.get("from")
    if not isinstance(origin, dict):
        return ""
    address = origin.get("emailAddress")
    value = address.get("address") if isinstance(address, dict) else None
    return value.strip().casefold() if isinstance(value, str) else ""


async def thread_pdfs(
    session: AsyncSession,
    context: AuthContext,
    *,
    thread_id: str,
    max_bytes: int = MAX_PDF_BYTES,
) -> tuple[int, list[tuple[str, str]], list[MicrosoftThreadPdf]]:
    entity, token = await _access_token(session, context)
    conversation = _raw_id(thread_id, _mailbox_id(entity)).replace("'", "''")
    headers = _headers(token)
    async with httpx.AsyncClient(timeout=30) as client:
        messages = await _pages(
            client,
            GRAPH + "/me/messages",
            headers,
            {
                "$filter": f"conversationId eq '{conversation}'",
                "$select": "id,conversationId,from,bodyPreview,hasAttachments",
                "$top": 50,
            },
        )
        senders: list[tuple[str, str]] = []
        pdfs: list[MicrosoftThreadPdf] = []
        total_bytes = 0
        for message in messages:
            if message.get("conversationId") != _raw_id(thread_id, _mailbox_id(entity)):
                raise HTTPException(502, "Microsoft 365 returned another conversation")
            message_id, sender = _id(message.get("id"), _mailbox_id(entity)), _sender(message)
            senders.append((message_id, sender))
            if not message.get("hasAttachments"):
                continue
            attachments = await _pages(
                client,
                GRAPH + "/me/messages/" + quote(_raw_id(message_id), safe="") + "/attachments",
                headers,
                {"$select": "id,name,contentType,size,isInline", "$top": 50},
            )
            for part in attachments:
                if part.get("@odata.type") != "#microsoft.graph.fileAttachment":
                    continue
                name = str(part.get("name") or "contrato-firmado.pdf")
                if part.get("contentType") != "application/pdf" and not name.lower().endswith(
                    ".pdf"
                ):
                    continue
                size = part.get("size")
                limit = min(MAX_PDF_BYTES, max_bytes - total_bytes)
                if not isinstance(size, int) or size < 0 or size > limit:
                    continue
                attachment_id = part.get("id")
                if not isinstance(attachment_id, str) or not attachment_id:
                    continue
                downloaded = await _get_json(
                    client,
                    GRAPH
                    + "/me/messages/"
                    + quote(_raw_id(message_id), safe="")
                    + "/attachments/"
                    + quote(attachment_id, safe=""),
                    headers,
                    max_bytes=4 * ((limit + 2) // 3) + 8192,
                )
                encoded = downloaded.get("contentBytes")
                if not isinstance(encoded, str) or len(encoded) > 4 * ((limit + 2) // 3):
                    continue
                try:
                    data = base64.b64decode(encoded, validate=True)
                except ValueError:
                    continue
                if len(data) > limit:
                    continue
                total_bytes += len(data)
                pdfs.append(
                    MicrosoftThreadPdf(
                        message_id,
                        sender,
                        str(message.get("bodyPreview") or "")[:500],
                        name,
                        data,
                    )
                )
        return len(messages), senders, pdfs


async def _inbox_batch(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    params: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], str | None]:
    """Bound one UI operation while retaining a validated continuation for the next."""
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _ in range(MAX_PAGES):
        if url in seen:
            raise HTTPException(422, "Microsoft 365 returned a repeated continuation")
        seen.add(url)
        payload = await _get_json(client, url, headers, params)
        values = payload.get("value")
        if not isinstance(values, list) or any(not isinstance(item, dict) for item in values):
            raise HTTPException(502, "Microsoft 365 returned invalid mail data")
        result.extend(values)
        if len(result) > MAX_MESSAGES:
            raise HTTPException(422, "Microsoft 365 mail batch is too large")
        next_url = payload.get("@odata.nextLink")
        if not next_url:
            return result, None
        if not isinstance(next_url, str):
            raise HTTPException(502, "Microsoft 365 returned an invalid continuation")
        url, params = _graph_url(next_url), None
        if url in seen:
            raise HTTPException(422, "Microsoft 365 returned a repeated continuation")
    return result, url


async def sync_inbox(session: AsyncSession, context: AuthContext) -> GmailSyncResult:
    # One tenant cursor writer also covers two actors connected to the same mailbox.
    await session.scalar(select(Tenant.id).where(Tenant.id == context.tenant_id).with_for_update())
    integration, token = await _access_token(session, context)
    started_at = datetime.now(UTC)
    window_end = integration.sync_window_end_at or started_at
    if window_end.tzinfo is None:
        window_end = window_end.replace(tzinfo=UTC)
    params: dict[str, Any] = {
        "$select": "id,conversationId,from,subject,bodyPreview,receivedDateTime",
        "$top": 50,
        "$orderby": "receivedDateTime asc",
        "$filter": "receivedDateTime lt " + window_end.isoformat(),
    }
    if integration.last_sync_at is not None:
        last_sync = integration.last_sync_at
        if last_sync.tzinfo is None:
            last_sync = last_sync.replace(tzinfo=UTC)
        # Inclusive cursor + stable IDs handles equal timestamps and retries.
        params["$filter"] = (
            "receivedDateTime ge " + last_sync.isoformat() + " and " + params["$filter"]
        )
    url = integration.sync_next_link or GRAPH + "/me/mailFolders/inbox/messages"
    async with httpx.AsyncClient(timeout=30) as client:
        messages, next_link = await _inbox_batch(
            client, _graph_url(url), _headers(token), None if integration.sync_next_link else params
        )
    created = 0
    matched: set[uuid.UUID] = set()
    seen: set[str] = set()
    for message in messages:
        source_id, sender = _id(message.get("id"), _mailbox_id(integration)), _sender(message)
        if not sender or source_id in seen:
            continue
        seen.add(source_id)
        existing = await session.scalar(
            select(LeadActivity.id).where(
                LeadActivity.tenant_id == context.tenant_id,
                LeadActivity.source_email_id == source_id,
            )
        )
        if existing is not None:
            continue
        party = await session.scalar(
            select(Party).where(
                Party.tenant_id == context.tenant_id,
                func.lower(Party.email) == sender,
                Party.active.is_(True),
            )
        )
        if party is None:
            continue
        lead = await session.scalar(
            select(Lead)
            .where(
                Lead.tenant_id == context.tenant_id,
                Lead.party_id == party.id,
            )
            .order_by(Lead.created_at.desc())
            .limit(1)
        )
        if lead is None:
            continue
        session.add(
            LeadActivity(
                tenant_id=context.tenant_id,
                lead_id=lead.id,
                actor_id=context.actor_id,
                activity_type="EMAIL",
                subject=str(message.get("subject") or "Correo recibido")[:200],
                description=str(message.get("bodyPreview") or "")[:2000],
                outcome="PENDING",
                source_email_id=source_id,
                source_email_thread_id=_id(message.get("conversationId"), _mailbox_id(integration)),
            )
        )
        created += 1
        matched.add(lead.id)
    integration.sync_next_link = next_link
    integration.sync_window_end_at = window_end if next_link else None
    if next_link is None:
        integration.last_sync_at = window_end
    await session.flush()
    return GmailSyncResult(
        has_more=next_link is not None,
        messages_processed=len(messages),
        activities_created=created,
        leads_matched=len(matched),
        errors=[],
        last_sync_at=started_at,
    )
