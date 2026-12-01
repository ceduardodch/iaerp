"""Provider selection shared by REST, MCP and background mail delivery.

Microsoft errors never cause a fallback to a different mailbox. Historical IDs
keep their provider and connection so they cannot be read using another account.
"""

import uuid
from typing import NotRequired, TypedDict, cast

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.models.crm import GmailIntegration, MicrosoftIntegration
from app.models.email import EmailRoutingPolicy
from app.schemas.crm import GmailSyncResult
from app.services import crm_integrations as google
from app.services import microsoft_mail


async def connection_identity(session: AsyncSession, context: AuthContext) -> str:
    account = await microsoft_mail.integration_for_actor(session, context)
    if account is not None:
        return f"MICROSOFT:{account.connection_id}"
    gmail = await session.scalar(
        select(GmailIntegration).where(
            GmailIntegration.tenant_id == context.tenant_id,
            GmailIntegration.user_id == uuid.UUID(context.actor_id),
            GmailIntegration.active.is_(True),
        )
    )
    return f"GOOGLE:{gmail.id}:{gmail.email}" if gmail else "GOOGLE:unconnected"


async def mailbox_identity(session: AsyncSession, context: AuthContext) -> str:
    if await microsoft_mail.integration_for_actor(session, context) is not None:
        return await microsoft_mail.mailbox_identity(session, context)
    return await connection_identity(session, context)


async def integration_for_tenant(
    session: AsyncSession,
    tenant_id: uuid.UUID,
) -> GmailIntegration | MicrosoftIntegration | None:
    routing = await session.get(EmailRoutingPolicy, tenant_id)
    if routing is not None:
        if routing.provider not in {"MICROSOFT", "GOOGLE"}:
            raise HTTPException(503, "La selección de correo requiere revisión.")
        model = MicrosoftIntegration if routing.provider == "MICROSOFT" else GmailIntegration
        return cast(
            GmailIntegration | MicrosoftIntegration | None,
            await session.scalar(
                select(model).where(
                    model.tenant_id == tenant_id,
                    model.user_id == routing.user_id,
                    model.active.is_(True),
                )
            ),
        )
    # Legacy accounts keep their old behavior until an operator connects a provider.
    # Microsoft has fixed precedence; token refresh never changes the provider.
    microsoft = await microsoft_mail.integration_for_tenant(session, tenant_id)
    return microsoft or await google.google_integration_for_tenant(session, tenant_id)


async def configured_sender(
    session: AsyncSession,
    context: AuthContext,
    *,
    alias: str | None = None,
) -> google.GoogleInvoiceSender:
    if await microsoft_mail.integration_for_actor(session, context) is not None:
        sender = await microsoft_mail.configured_sender(session, context, alias=alias)
        return google.GoogleInvoiceSender(
            sender.mailbox,
            sender.address,
            sender.connection_fingerprint,
        )
    return await google.configured_google_sender(session, context, alias=alias)


async def verify_sender_alias(
    session: AsyncSession,
    context: AuthContext,
    sender: google.GoogleInvoiceSender,
) -> None:
    if await microsoft_mail.integration_for_actor(session, context) is not None:
        current = await configured_sender(session, context, alias=sender.address)
        if current != sender:
            raise HTTPException(409, "La cuenta de correo cambió. Revisa el envío.")
        await microsoft_mail.verify_sender_alias(
            session,
            context,
            microsoft_mail.MicrosoftInvoiceSender(
                sender.mailbox,
                sender.address,
                sender.connection_fingerprint,
            ),
        )
    else:
        if sender.connection_fingerprint.startswith("MICROSOFT"):
            raise HTTPException(409, "La cuenta de correo cambió. Revisa el envío.")
        await google.verify_google_sender_alias(session, context, sender)


async def prepare_sender(session: AsyncSession, context: AuthContext) -> str | None:
    if await microsoft_mail.integration_for_actor(session, context) is not None:
        return await microsoft_mail.prepare_sender(session, context)
    return await google.prepare_google_sender(session, context)


class _MailArguments(TypedDict):
    recipient: str
    subject: str
    message: str
    html_message: NotRequired[str | None]
    attachments: NotRequired[list[tuple[str, str, bytes]] | None]
    sender_address: NotRequired[str | None]
    sender_name: NotRequired[str | None]
    reply_to: NotRequired[str | None]
    provider_reference: NotRequired[str | None]


async def send_email(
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
) -> str:
    kwargs: _MailArguments = dict(recipient=recipient, subject=subject, message=message)
    if html_message is not None:
        kwargs["html_message"] = html_message
    if attachments is not None:
        kwargs["attachments"] = attachments
    if sender_address is not None:
        kwargs["sender_address"] = sender_address
    if sender_name is not None:
        kwargs["sender_name"] = sender_name
    if reply_to is not None:
        kwargs["reply_to"] = reply_to
    if provider_reference:
        kwargs["provider_reference"] = provider_reference
    if await microsoft_mail.integration_for_actor(session, context) is None:
        return await google.send_google_email(session, context, **kwargs)
    try:
        result = await microsoft_mail.send_email_with_thread(
            session,
            context,
            **kwargs,
        )
    except microsoft_mail.MicrosoftSendRejected as exc:
        raise google.GoogleSendRejected(exc.status_code, exc.detail) from exc
    return result.message_id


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
) -> google.GoogleSentMessage:
    if await microsoft_mail.integration_for_actor(session, context) is None:
        return await google.send_google_email_with_thread(
            session,
            context,
            recipient=recipient,
            subject=subject,
            message=message,
            html_message=html_message,
            attachments=attachments,
            sender_address=sender_address,
            sender_name=sender_name,
            reply_to=reply_to,
            **({"provider_reference": provider_reference} if provider_reference else {}),
        )
    try:
        result = await microsoft_mail.send_email_with_thread(
            session,
            context,
            recipient=recipient,
            subject=subject,
            message=message,
            html_message=html_message,
            attachments=attachments,
            sender_address=sender_address,
            sender_name=sender_name,
            reply_to=reply_to,
            provider_reference=provider_reference,
        )
    except microsoft_mail.MicrosoftSendRejected as exc:
        raise google.GoogleSendRejected(exc.status_code, exc.detail) from exc
    return google.GoogleSentMessage(result.message_id, result.thread_id)


async def thread_pdfs(
    session: AsyncSession,
    context: AuthContext,
    *,
    thread_id: str,
    max_bytes: int,
) -> tuple[int, list[tuple[str, str]], list[google.GoogleThreadPdf]]:
    microsoft = await microsoft_mail.integration_for_actor(session, context)
    if thread_id.startswith("ms:"):
        if microsoft is None:
            raise HTTPException(422, "Conecta la cuenta de Microsoft 365 que envió este correo.")
        count, senders, pdfs = await microsoft_mail.thread_pdfs(
            session,
            context,
            thread_id=thread_id,
            max_bytes=max_bytes,
        )
        return (
            count,
            senders,
            [
                google.GoogleThreadPdf(
                    p.message_id,
                    p.sender,
                    p.snippet,
                    p.file_name,
                    p.data,
                )
                for p in pdfs
            ],
        )
    if microsoft is not None:
        raise HTTPException(
            422, "Este hilo pertenece a Gmail. Adjunta la respuesta del contrato manualmente."
        )
    return await google.google_thread_pdfs(
        session,
        context,
        thread_id=thread_id,
        max_bytes=max_bytes,
    )


async def find_sent_reference(
    session: AsyncSession,
    context: AuthContext,
    reference: str,
) -> str | None:
    if await microsoft_mail.integration_for_actor(session, context) is not None:
        return await microsoft_mail.find_sent_reference(session, context, reference)
    return await google.find_google_sent_reference(session, context, reference)


async def sync_inbox(session: AsyncSession, context: AuthContext) -> GmailSyncResult:
    if await microsoft_mail.integration_for_actor(session, context) is not None:
        return await microsoft_mail.sync_inbox(session, context)
    return await google.sync_google_inbox(session, context)


async def select_scheduler_account(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    provider: str,
) -> None:
    routing = await session.get(EmailRoutingPolicy, tenant_id)
    if routing is None:
        session.add(EmailRoutingPolicy(tenant_id=tenant_id, user_id=user_id, provider=provider))
    else:
        routing.user_id, routing.provider = user_id, provider
    await session.flush()
