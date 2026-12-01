from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.db.session import SessionFactory
from app.models.billing import SalesDocument
from app.models.masters import Party
from app.models.platform import OutboxEvent, Tenant
from app.models.receivables import (
    CollectionPolicy,
    CollectionReminder,
    Receivable,
    ReceivableInstallment,
)
from app.services import crm_integrations, email_claims
from app.services.collection_email import render_collection_email
from app.services.receivables import (
    compute_installment_balance,
    compute_receivable_balance,
    has_native_contact,
)
from app.workers.outbox import OutboxMessage

FISCAL_TZ = ZoneInfo("America/Guayaquil")
COLLECTION_REMINDER_DUE_EVENT = "collection.reminder.due"
CONSUMER_NAME = "iaerp.collection-reminders"


async def schedule_receivable_reminders(
    session: AsyncSession,
    *,
    receivable: Receivable,
    installments: list[ReceivableInstallment],
) -> int:
    if not receivable.collection_enabled:
        return 0
    policy = await session.get(CollectionPolicy, receivable.tenant_id)
    if policy is None or not policy.enabled:
        return 0
    party = await session.scalar(
        select(Party).where(
            Party.tenant_id == receivable.tenant_id,
            Party.id == receivable.party_id,
        )
    )
    if party is None or party.consent_opt_out:
        return 0
    created = 0
    offsets = [int(value) for value in policy.offsets_days.split(",") if value]
    channels = [value for value in policy.channels.split(",") if value]
    for installment in installments:
        for offset in offsets:
            local_datetime = datetime.combine(
                installment.due_date + timedelta(days=offset),
                time(hour=policy.send_hour),
                tzinfo=FISCAL_TZ,
            )
            scheduled_at = local_datetime.astimezone(UTC)
            for channel in channels:
                recipient = party.email if channel == "EMAIL" else party.phone
                status = "PENDING" if recipient else "SKIPPED"
                session.add(
                    CollectionReminder(
                        tenant_id=receivable.tenant_id,
                        party_id=party.id,
                        receivable_id=receivable.id,
                        installment_id=installment.id,
                        channel=channel,
                        template_id=(
                            policy.email_template_id
                            if channel == "EMAIL"
                            else policy.whatsapp_template_id
                        ),
                        recipient=recipient or "missing-contact",
                        status=status,
                        scheduled_at=scheduled_at,
                        error_message=None if recipient else f"Party has no contact for {channel}",
                    )
                )
                created += 1
    await session.flush()
    return created


async def dispatch_due_reminders_once() -> int:
    async with SessionFactory() as session:
        now = datetime.now(UTC)
        reminders = list(
            await session.scalars(
                select(CollectionReminder)
                .where(
                    CollectionReminder.native_confirmation.is_(None),
                    CollectionReminder.scheduled_at <= now,
                    or_(
                        CollectionReminder.status == "PENDING",
                        (
                            (CollectionReminder.status == "FAILED")
                            & (CollectionReminder.attempts < 3)
                        ),
                        (
                            (CollectionReminder.status == "PROCESSING")
                            & (CollectionReminder.updated_at < now - timedelta(minutes=10))
                        ),
                    ),
                )
                .order_by(CollectionReminder.scheduled_at)
                .limit(25)
                .with_for_update(skip_locked=True)
            )
        )
        for reminder in reminders:
            reminder.status = "PROCESSING"
            reminder.attempts += 1
            session.add(
                OutboxEvent(
                    tenant_id=reminder.tenant_id,
                    event_type=COLLECTION_REMINDER_DUE_EVENT,
                    aggregate_type="collection_reminder",
                    aggregate_id=str(reminder.id),
                    payload={"reminder_id": str(reminder.id)},
                    correlation_id=f"collection-reminder:{reminder.id}:{reminder.attempts}",
                    available_at=now,
                )
            )
        await session.commit()
        return len(reminders)


async def handle_collection_reminder_due(
    session: AsyncSession,
    message: OutboxMessage,
    *,
    now: datetime | None = None,
    mail_claim: email_claims.ReservedEmail | None = None,
) -> None:
    now = now or datetime.now(UTC)
    try:
        reminder_id = uuid.UUID(message.aggregate_id)
    except ValueError:
        return
    rid = await session.scalar(
        select(CollectionReminder.receivable_id).where(
            CollectionReminder.id == reminder_id,
            CollectionReminder.tenant_id == message.tenant_id,
            CollectionReminder.native_confirmation.is_(None),
        )
    )
    receivable = await session.scalar(
        select(Receivable)
        .where(Receivable.id == rid, Receivable.tenant_id == message.tenant_id)
        .with_for_update()
    )
    reminder = await session.scalar(
        select(CollectionReminder)
        .where(
            CollectionReminder.id == reminder_id,
            CollectionReminder.tenant_id == message.tenant_id,
            CollectionReminder.native_confirmation.is_(None),
        )
        .with_for_update()
    )
    if reminder is None or reminder.status not in {"PENDING", "PROCESSING", "FAILED"}:
        return
    if reminder.scheduled_at and reminder.scheduled_at.replace(tzinfo=UTC) > now:
        return
    policy = await session.get(CollectionPolicy, reminder.tenant_id)
    party = await session.scalar(
        select(Party).where(
            Party.tenant_id == reminder.tenant_id,
            Party.id == reminder.party_id,
        )
    )
    if (
        policy is None
        or not policy.enabled
        or receivable is None
        or not receivable.collection_enabled
        or party is None
        or party.consent_opt_out
    ):
        reminder.status = "SKIPPED"
        reminder.error_message = "Collection messages are disabled"
        return

    doc = await session.get(SalesDocument, receivable.sales_document_id)
    if (
        receivable.status not in {"OPEN", "PARTIALLY_PAID"}
        or doc is None
        or doc.status == "VOIDED"
        or (
            receivable.promised_date
            and receivable.promised_date >= now.astimezone(FISCAL_TZ).date()
        )
    ):
        reminder.status = "SKIPPED"
        reminder.error_message = (
            "La cuenta o el destinatario cambió, o hay una promesa de pago vigente."
        )
        return
    if reminder.channel == "EMAIL" and await has_native_contact(session, receivable):
        reminder.status = "SKIPPED"
        reminder.error_message = (
            "Ya existe un correo de cobranza confirmado o pendiente para esta cuenta."
        )
        return

    integration = await crm_integrations.email_integration_for_tenant(session, reminder.tenant_id)
    context = AuthContext(
        actor_id=str(integration.user_id) if integration else str(uuid.UUID(int=0)),
        actor_type="SYSTEM",
        tenant_id=reminder.tenant_id,
        roles=frozenset({"scheduler"}),
        scopes=frozenset({"communications:write"}),
        token_id="collection-scheduler",
    )
    try:
        installment = (
            await session.get(ReceivableInstallment, reminder.installment_id)
            if reminder.installment_id
            else None
        )
        open_amount = (
            await compute_installment_balance(
                session, tenant_id=reminder.tenant_id, installment=installment
            )
            if installment is not None
            else await compute_receivable_balance(
                session, tenant_id=reminder.tenant_id, receivable=receivable
            )
        )
        if open_amount <= 0:
            reminder.status = "SKIPPED"
            reminder.error_message = "Receivable has no open balance"
            return
        current_recipient = party.email if reminder.channel == "EMAIL" else party.phone
        if current_recipient != reminder.recipient:
            reminder.status = "SKIPPED"
            reminder.error_message = "El contacto de cobranza del cliente cambió."
            return
        if reminder.channel == "EMAIL":
            if integration is None:
                raise RuntimeError("No hay una cuenta de correo conectada")
            if installment is not None:
                due_date = installment.due_date
            else:
                # Un envío manual programado pertenece a la cuenta completa,
                # no a una cuota concreta. Conserva installment_id=None y al
                # vencer usa el saldo total y el primer vencimiento, igual que
                # la vista previa que vio la persona al programarlo.
                installments = list(
                    await session.scalars(
                        select(ReceivableInstallment)
                        .where(
                            ReceivableInstallment.tenant_id == reminder.tenant_id,
                            ReceivableInstallment.receivable_id == receivable.id,
                        )
                        .order_by(ReceivableInstallment.due_date)
                    )
                )
                open_installments = [
                    item
                    for item in installments
                    if await compute_installment_balance(
                        session, tenant_id=reminder.tenant_id, installment=item
                    )
                    > 0
                ]
                reference = (
                    open_installments[0]
                    if open_installments
                    else (installments[-1] if installments else None)
                )
                if reference is None:
                    raise RuntimeError("Collection reminder context is incomplete")
                due_date = reference.due_date
            tenant = await session.get(Tenant, reminder.tenant_id)
            if tenant is None:
                raise RuntimeError("Collection reminder tenant is missing")
            subject, email_text, html_message = render_collection_email(
                policy=policy,
                company_name=tenant.name,
                party_name=party.name,
                open_amount=open_amount,
                due_date=due_date,
                as_of=now.astimezone(FISCAL_TZ).date(),
            )
            if mail_claim is not None:
                sent = await email_claims.send(
                    session,
                    context,
                    mail_claim,
                    recipient=reminder.recipient,
                    subject=subject,
                    message=email_text,
                    html_message=html_message,
                )
                reminder.provider_message_id = sent.message_id
            else:
                if (await crm_integrations.email_connection_identity(session, context)).startswith(
                    "MICROSOFT:"
                ):
                    raise RuntimeError("La conexión cambió. Vuelve a revisar el envío.")
                reminder.provider_message_id = await crm_integrations.send_email(
                    session,
                    context,
                    recipient=reminder.recipient,
                    subject=subject,
                    message=email_text,
                    html_message=html_message,
                )
        else:
            reminder.provider_message_id = await crm_integrations.send_whatsapp_message(
                session,
                context,
                recipient=reminder.recipient,
                message="Recordatorio de pago pendiente",
                template_id=reminder.template_id,
                purpose="COLLECTIONS",
            )
    except Exception as exc:
        detail = getattr(exc, "detail", str(exc))
        if detail == "email_send_pending":
            reminder.status = "PROCESSING"
            reminder.delivery_status = "UNCERTAIN"
        else:
            reminder.status = "FAILED"
            reminder.delivery_status = "FAILED"
        reminder.error_message = str(detail)[:1000]
    else:
        reminder.status = "SENT"
        reminder.delivery_status = "SENT"
        reminder.sent_at = now
        reminder.error_message = None


async def run_collection_scheduler() -> None:
    while True:
        await dispatch_due_reminders_once()
        await asyncio.sleep(60)


async def consume_scheduled_reminder(message: OutboxMessage) -> bool:
    """Reserve a Microsoft email before the inbox handler's business transaction."""
    from app.workers.outbox import consume_once

    claim = None
    async with SessionFactory() as session:
        reminder = await session.scalar(
            select(CollectionReminder).where(
                CollectionReminder.tenant_id == message.tenant_id,
                CollectionReminder.id == uuid.UUID(message.aggregate_id),
                CollectionReminder.native_confirmation.is_(None),
            )
        )
        if reminder is not None and reminder.channel == "EMAIL":
            integration = await crm_integrations.email_integration_for_tenant(
                session,
                message.tenant_id,
            )
            if integration is not None:
                context = AuthContext(
                    actor_id=str(integration.user_id),
                    actor_type="SYSTEM",
                    tenant_id=message.tenant_id,
                    roles=frozenset({"scheduler"}),
                    scopes=frozenset({"communications:write"}),
                    token_id="collection-scheduler",
                )
                claim = await email_claims.reserve(
                    session,
                    context,
                    operation="collections.scheduled_email",
                    idempotency_key=str(reminder.id),
                    request_payload={"reminder_id": str(reminder.id)},
                )

    async def handle(session: AsyncSession, event: OutboxMessage) -> None:
        await handle_collection_reminder_due(session, event, mail_claim=claim)

    return await consume_once(
        consumer_name=CONSUMER_NAME,
        message=message,
        handler=handle,
        serialize_tenant=True,
    )
