"""Reserve Microsoft sends before entering a caller's idempotent business UOW.

A retry may reconcile a reservation, but never repeat its provider POST. The
reservation survives rollback of a CRM activity or a contract update. No body,
attachment, token or external address is stored here.
"""

import hashlib
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.db.session import SessionFactory
from app.models.email import EmailSendClaim
from app.models.platform import Tenant
from app.services import crm_integrations, microsoft_mail
from app.services.unit_of_work import append_audit, canonical_hash


@dataclass(frozen=True)
class ReservedEmail:
    id: uuid.UUID
    owns_send: bool


async def reserve(
    session: AsyncSession,
    context: AuthContext,
    *,
    operation: str,
    idempotency_key: str,
    request_payload: dict[str, Any],
) -> ReservedEmail | None:
    request_hash = canonical_hash(request_payload)
    resource_id = (
        request_payload.get("version_id")
        or request_payload.get("reminder_id")
        or request_payload.get("receivable_id")
    )
    pending_query = select(EmailSendClaim).where(
        EmailSendClaim.tenant_id == context.tenant_id,
        EmailSendClaim.operation == operation,
        EmailSendClaim.business_completed.is_(False),
    )
    if (
        operation
        in {
            "commercial.contract_versions.email",
            "collections.scheduled_email",
            "receivables.reminder.send",
        }
        and resource_id
    ):
        pending_query = pending_query.where(EmailSendClaim.resource_id == str(resource_id))
    else:
        pending_query = pending_query.where(
            EmailSendClaim.actor_id == context.actor_id,
            EmailSendClaim.request_hash == request_hash,
        )
    previous = await session.scalar(
        select(EmailSendClaim).where(
            EmailSendClaim.tenant_id == context.tenant_id,
            EmailSendClaim.actor_id == context.actor_id,
            EmailSendClaim.operation == operation,
            EmailSendClaim.idempotency_key == idempotency_key,
        )
    )
    previous = previous or await session.scalar(pending_query.limit(1))
    if previous is None and await microsoft_mail.integration_for_actor(session, context) is None:
        return None
    # No external operation occurs in this transaction. Serialize account changes
    # and reservations in the same order as the common unit of work.
    await session.scalar(
        select(Tenant.id)
        .where(
            Tenant.id == context.tenant_id,
        )
        .with_for_update()
    )
    identity = await crm_integrations.email_connection_identity(session, context)
    if not identity.startswith("MICROSOFT:"):
        raise HTTPException(409, "La cuenta de correo cambió. Revisa el envío.")
    mailbox = await crm_integrations.email_mailbox_identity(session, context)
    request_hash = canonical_hash(request_payload)
    existing = await session.scalar(
        select(EmailSendClaim).where(
            EmailSendClaim.tenant_id == context.tenant_id,
            EmailSendClaim.actor_id == context.actor_id,
            EmailSendClaim.operation == operation,
            EmailSendClaim.idempotency_key == idempotency_key,
        )
    )
    existing = existing or await session.scalar(pending_query.limit(1))
    if existing:
        if existing.actor_id != context.actor_id:
            raise HTTPException(409, "El envío pendiente pertenece a la cuenta que lo reservó.")
        if existing.request_hash != request_hash:
            raise HTTPException(409, "Idempotency key was used with a different request")
        if existing.mailbox_identity != mailbox:
            raise HTTPException(409, "El envío pendiente pertenece a otra conexión de correo.")
        unstarted = existing.message_hash is None
        if unstarted:
            existing.connection_identity = identity
        result = ReservedEmail(existing.id, unstarted)
    else:
        claim = EmailSendClaim(
            tenant_id=context.tenant_id,
            actor_id=context.actor_id,
            operation=operation,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            resource_id=str(resource_id) if resource_id else None,
            mailbox_identity=mailbox,
            connection_identity=identity,
            provider_reference=f"{uuid.uuid4()}@iaerp.invalid",
        )
        session.add(claim)
        await session.flush()
        result = ReservedEmail(claim.id, True)
        await append_audit(
            session,
            context=context,
            action="email.send_reserved",
            entity_type="email_send_claim",
            entity_id=str(claim.id),
            correlation_id=str(claim.id),
            idempotency_key=idempotency_key,
            details={"operation": operation, "request_hash": request_hash},
        )
    await session.commit()
    return result


async def send(
    session: AsyncSession,
    context: AuthContext,
    claim: ReservedEmail | None,
    *,
    recipient: str,
    subject: str,
    message: str,
    html_message: str | None = None,
    attachments: list[tuple[str, str, bytes]] | None = None,
) -> crm_integrations.GoogleSentMessage:
    if claim is None:
        if (await crm_integrations.email_connection_identity(session, context)).startswith(
            "MICROSOFT:"
        ):
            raise HTTPException(409, "La conexión cambió. Vuelve a revisar el envío.")
        return await crm_integrations.send_email_with_thread(
            session,
            context,
            recipient=recipient,
            subject=subject,
            message=message,
            html_message=html_message,
            attachments=attachments,
        )
    identity = await crm_integrations.email_connection_identity(session, context)
    mailbox = await crm_integrations.email_mailbox_identity(session, context)
    message_hash = canonical_hash(
        {
            "recipient": recipient,
            "subject": subject,
            "message": message,
            "html": html_message,
            "attachments": [
                (name, mime, hashlib.sha256(data).hexdigest())
                for name, mime, data in attachments or []
            ],
        }
    )
    # The row was committed before the caller acquired its tenant UOW lock.
    # Updating only non-FK columns here does not acquire a conflicting parent lock.
    cached = None
    owns_post = False
    async with SessionFactory() as durable, durable.begin():
        row = await durable.scalar(
            select(EmailSendClaim)
            .where(
                EmailSendClaim.id == claim.id,
                EmailSendClaim.tenant_id == context.tenant_id,
                EmailSendClaim.actor_id == context.actor_id,
            )
            .with_for_update()
        )
        if row is None or row.mailbox_identity != mailbox:
            raise HTTPException(409, "El envío pendiente pertenece a otra conexión de correo.")
        if row.message_hash is not None and row.message_hash != message_hash:
            raise HTTPException(409, "El correo cambió después de reservar el envío.")
        if row.message_hash is None:
            if not claim.owns_send:
                raise HTTPException(409, "email_send_pending")
            if row.connection_identity != identity:
                raise HTTPException(409, "La cuenta de correo cambió. Revisa el envío.")
            row.message_hash = message_hash
            owns_post = True
        reference = row.provider_reference
        if row.message_id and row.thread_id:
            cached = crm_integrations.GoogleSentMessage(row.message_id, row.thread_id)
    if cached is not None:
        await _complete_business(session, context, claim.id)
        return cached
    try:
        if owns_post:
            result = await crm_integrations.send_email_with_thread(
                session,
                context,
                recipient=recipient,
                subject=subject,
                message=message,
                html_message=html_message,
                attachments=attachments,
                provider_reference=reference,
            )
        else:
            found = await microsoft_mail.sent_for_reference(session, context, reference)
            if found is None:
                raise HTTPException(409, "email_send_pending")
            result = crm_integrations.GoogleSentMessage(found.message_id, found.thread_id)
    except crm_integrations.GoogleSendRejected:
        # Only an explicit rejection before acceptance permits another attempt.
        async with SessionFactory() as durable, durable.begin():
            row = await durable.get(EmailSendClaim, claim.id)
            if row is not None and row.tenant_id == context.tenant_id and row.message_id is None:
                await durable.delete(row)
        raise
    except (httpx.HTTPError, HTTPException, ValueError, KeyError) as exc:
        raise HTTPException(409, "email_send_pending") from exc
    async with SessionFactory() as durable, durable.begin():
        row = await durable.get(EmailSendClaim, claim.id, with_for_update=True)
        if row is None or row.tenant_id != context.tenant_id or row.actor_id != context.actor_id:
            raise HTTPException(409, "email_send_pending")
        row.message_id, row.thread_id = result.message_id, result.thread_id
    await _complete_business(session, context, claim.id)
    return result


async def _complete_business(
    session: AsyncSession,
    context: AuthContext,
    claim_id: uuid.UUID,
) -> None:
    row = await session.scalar(
        select(EmailSendClaim).where(
            EmailSendClaim.id == claim_id,
            EmailSendClaim.tenant_id == context.tenant_id,
            EmailSendClaim.actor_id == context.actor_id,
        )
    )
    if row is None:
        raise HTTPException(409, "email_send_pending")
    row.business_completed = True
    await session.flush()
