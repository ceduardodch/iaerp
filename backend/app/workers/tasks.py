import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Coroutine

from celery.signals import task_failure, task_retry, worker_process_shutdown
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import engine
from app.services import application_errors
from app.services.mobile_collections import NATIVE_REMINDER_EVENT
from app.services.social_campaigns import (
    CAMPAIGN_ACTIVATION_EVENT,
    CAMPAIGN_PAUSE_EVENT,
    CAMPAIGN_POLICY_EVENT,
    CAMPAIGN_PREPARATION_EVENT,
)
from app.services.tax.xml_recovery import RECOVERY_REQUESTED_EVENT
from app.workers.campaigns import CONSUMER_NAME as CAMPAIGNS_CONSUMER
from app.workers.campaigns import (
    handle_campaign_activation,
    handle_campaign_pause,
    handle_campaign_policy,
    handle_campaign_preparation,
)
from app.workers.celery_app import celery_app
from app.workers.collections import (
    COLLECTION_REMINDER_DUE_EVENT,
    consume_scheduled_reminder,
    handle_collection_reminder_due,
)
from app.workers.collections import (
    CONSUMER_NAME as COLLECTIONS_CONSUMER,
)
from app.workers.mobile_collections import deliver as deliver_collection_email
from app.workers.notifications import (
    CONSUMER_NAME as NOTIFICATIONS_CONSUMER,
)
from app.workers.notifications import (
    NOTIFICATION_DUE_EVENT,
    handle_notification_due,
)
from app.workers.outbox import OutboxMessage, consume_once
from app.workers.receivables import CONSUMER_NAME as RECEIVABLES_CONSUMER
from app.workers.receivables import handle_credit_note_authorized, handle_invoice_authorized
from app.workers.sri_transmission import CONSUMER_NAME as SRI_TRANSMISSION_CONSUMER
from app.workers.sri_transmission import CREDIT_NOTE_AUTHORIZED_EVENT, handle_invoice_signed
from app.workers.tax_xml_recovery import handle_recovery_requested

# Un event loop por proceso del worker: asyncio.run crearia un loop nuevo por
# task y las conexiones del pool asyncpg quedarian atadas a un loop cerrado
# ("attached to a different loop" intermitente en prefork).
_loop: asyncio.AbstractEventLoop | None = None


@task_failure.connect  # type: ignore[untyped-decorator]
@task_retry.connect  # type: ignore[untyped-decorator]
def _record_task_error(
    exception: BaseException | None = None,
    reason: BaseException | None = None,
    kwargs: dict[str, object] | None = None,
    request: object = None,
    **_kwargs: object,
) -> None:
    """Observe retries/failures without touching Celery's acknowledgement policy."""
    error = exception or getattr(reason, "exc", None) or reason
    if not isinstance(error, BaseException):
        return
    arguments = kwargs or getattr(request, "kwargs", None) or {}
    try:
        event_id = uuid.UUID(str(arguments.get("event_id")))
    except (ValueError, AttributeError):
        event_id = None
    try:
        _run(application_errors.capture_worker(event_id, error))
    except Exception:
        try:
            logging.getLogger(__name__).warning("worker_error_diagnostic_unavailable")
        except Exception:
            pass


def _run[T](coroutine: Coroutine[object, object, T]) -> T:
    global _loop
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()
    return _loop.run_until_complete(coroutine)


@worker_process_shutdown.connect  # type: ignore[untyped-decorator]
def _dispose_engine_and_loop(**_kwargs: object) -> None:
    global _loop
    if _loop is not None and not _loop.is_closed():
        _loop.run_until_complete(engine.dispose())
        _loop.close()
    _loop = None


async def _acknowledge_event(
    _session: AsyncSession,
    _message: OutboxMessage,
) -> None:
    return None


Handler = Callable[[AsyncSession, OutboxMessage], Awaitable[None]]

# Ruteo por event_type: cada entrada declara el consumer_name (para el
# aislamiento at-least-once de InboxEvent, ver workers/outbox.consume_once) y
# el handler a invocar. Eventos sin entrada aqui caen al no-op historico
# (_acknowledge_event bajo "iaerp.default"), preservando compatibilidad con
# los eventos ya emitidos por otros modulos (parties.created, etc.) que no
# tienen un consumidor dedicado todavia.
_HANDLERS_BY_EVENT_TYPE: dict[str, tuple[str, Handler]] = {
    CAMPAIGN_ACTIVATION_EVENT: (CAMPAIGNS_CONSUMER, handle_campaign_activation),
    CAMPAIGN_PAUSE_EVENT: (CAMPAIGNS_CONSUMER, handle_campaign_pause),
    CAMPAIGN_POLICY_EVENT: (CAMPAIGNS_CONSUMER, handle_campaign_policy),
    CAMPAIGN_PREPARATION_EVENT: (CAMPAIGNS_CONSUMER, handle_campaign_preparation),
    "invoice.signed": (SRI_TRANSMISSION_CONSUMER, handle_invoice_signed),
    "invoice.authorized": (RECEIVABLES_CONSUMER, handle_invoice_authorized),
    CREDIT_NOTE_AUTHORIZED_EVENT: (RECEIVABLES_CONSUMER, handle_credit_note_authorized),
    COLLECTION_REMINDER_DUE_EVENT: (COLLECTIONS_CONSUMER, handle_collection_reminder_due),
    NOTIFICATION_DUE_EVENT: (NOTIFICATIONS_CONSUMER, handle_notification_due),
}

_DEFAULT_CONSUMER_NAME = "iaerp.default"


def _resolve_consumer(event_type: str) -> tuple[str, Handler]:
    return _HANDLERS_BY_EVENT_TYPE.get(event_type, (_DEFAULT_CONSUMER_NAME, _acknowledge_event))


@celery_app.task(  # type: ignore[untyped-decorator]
    name="iaerp.consume_event",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=8,
)
def consume_event(
    *,
    event_id: str,
    tenant_id: str,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    payload: dict[str, object],
    correlation_id: str,
    attempts: int,
) -> bool:
    message = OutboxMessage(
        event_id=uuid.UUID(event_id),
        tenant_id=uuid.UUID(tenant_id),
        event_type=event_type,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        payload=payload,
        correlation_id=correlation_id,
        attempts=attempts,
    )
    if event_type == COLLECTION_REMINDER_DUE_EVENT:
        return _run(consume_scheduled_reminder(message))
    if event_type == NATIVE_REMINDER_EVENT:
        return _run(deliver_collection_email(message.tenant_id, uuid.UUID(message.aggregate_id)))
    if event_type == RECOVERY_REQUESTED_EVENT:
        _run(handle_recovery_requested(message))
        return True
    consumer_name, handler = _resolve_consumer(event_type)
    return _run(
        consume_once(
            consumer_name=consumer_name,
            message=message,
            handler=handler,
        )
    )
