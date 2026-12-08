"""Recupera XML recibidos sin mantener una transacción durante la llamada SRI."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import InvalidOperation

import httpx
from fastapi import HTTPException
from sqlalchemy import or_, select

from app.core.auth import AuthContext
from app.core.config import get_settings
from app.db.session import SessionFactory
from app.integrations.sri.protocol import SRIClient
from app.integrations.sri.soap import SoapSRIClient, SriAuthorizationResponseError
from app.models.platform import OutboxEvent, Tenant
from app.models.tax import FiscalDocument, TaxPeriod, TaxXmlRecoveryItem, TaxXmlRecoveryJob
from app.services import purchase_tax_rules
from app.services.tax import evidence, ingest, load_errors, periods
from app.services.tax.document_scope import RECEIVER_MISMATCH
from app.services.tax.identification import receiver_matches_tenant
from app.services.tax.sri_xml import parse_authorized_document
from app.services.tax.xml_recovery import RECOVERY_REQUESTED_EVENT
from app.services.unit_of_work import append_audit
from app.workers.outbox import OutboxMessage

settings = get_settings()
CONSUMER_NAME = "iaerp.tax_xml_recovery"
LEASE_DURATION = timedelta(minutes=3)
REQUEST_DELAY_SECONDS = 0.25
DEFERRED_RETRY_DELAY = timedelta(minutes=5)


class RecoveryAlreadyRunningError(RuntimeError):
    pass


class RecoveryEvidenceRejectedError(ValueError):
    """El SRI respondió, pero la evidencia no corresponde al ítem solicitado."""


def _reject_unless(condition: bool, message: str) -> None:
    if not condition:
        raise RecoveryEvidenceRejectedError(message)


def _default_client() -> SRIClient:
    return SoapSRIClient(
        environment=settings.SRI_ENVIRONMENT,
        authorization_url=settings.SRI_AUTHORIZATION_URL,
        timeout=settings.SRI_HTTP_TIMEOUT,
    )


def _context(job: TaxXmlRecoveryJob) -> AuthContext:
    return AuthContext(
        actor_id=job.requested_by_actor_id,
        actor_type=job.requested_by_actor_type,
        tenant_id=job.tenant_id,
        roles=frozenset(),
        scopes=frozenset({"tax:write"}),
        token_id=f"tax-xml-recovery:{job.id}",
    )


def _apply_item_status(
    job: TaxXmlRecoveryJob,
    *,
    item: TaxXmlRecoveryItem,
    status: str,
) -> None:
    if item.status != "PENDING":
        return
    item.status = status
    if status == "RECOVERED":
        item.failure_reason = None
    job.processed_count += 1
    if status == "RECOVERED":
        job.recovered_count += 1
    elif status == "UNAVAILABLE":
        job.unavailable_count += 1
    elif status == "FAILED":
        job.failed_count += 1
    job.lease_until = datetime.now(UTC) + LEASE_DURATION


async def _mark_item(
    job_id: uuid.UUID,
    *,
    document_id: str,
    status: str,
    cause: load_errors.Cause | None = None,
    stage: str = "validation",
    attempt: int | None = None,
    defer_if_first: bool = False,
) -> None:
    async with SessionFactory() as session, session.begin():
        job = await session.get(TaxXmlRecoveryJob, job_id, with_for_update=True)
        if job is None:
            return
        item = await session.scalar(
            select(TaxXmlRecoveryItem)
            .where(
                TaxXmlRecoveryItem.tenant_id == job.tenant_id,
                TaxXmlRecoveryItem.job_id == job_id,
                TaxXmlRecoveryItem.fiscal_document_id == uuid.UUID(document_id),
            )
            .with_for_update()
        )
        if item is not None and item.status == "PENDING":
            defer = defer_if_first and item.failure_reason is None
            item.failure_reason = cause.code if cause else None
            if cause is not None:
                await load_errors.record_best_effort(
                    session,
                    _context(job),
                    source="XML_RECOVERY",
                    stage=stage,
                    attempt=attempt,
                    cause=cause,
                    correlation_id=job.id,
                    document_id=item.fiscal_document_id,
                    job_id=job.id,
                    period_id=job.tax_period_id,
                )
            if defer:
                # PENDING + cause records that the first batch of requests was used.
                item.updated_at = datetime.now(UTC)
                job.lease_until = item.updated_at + LEASE_DURATION
            else:
                _apply_item_status(job, item=item, status=status)


async def _record_recovery_error(
    job_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    context: AuthContext,
    period_id: uuid.UUID,
    cause: load_errors.Cause,
    stage: str,
    attempt: int | None = None,
) -> None:
    await load_errors.persist(
        context,
        source="XML_RECOVERY",
        stage=stage,
        cause=cause,
        correlation_id=job_id,
        document_id=document_id,
        job_id=job_id,
        period_id=period_id,
        attempt=attempt,
    )


async def _fetch_xml(
    client: SRIClient,
    access_key: str,
    job_id: uuid.UUID,
    document_id: uuid.UUID,
    context: AuthContext,
    period_id: uuid.UUID,
    *,
    deferred: bool,
) -> bytes | None:
    """Una clave agotada deja avanzar el lote; fallos internos sí se delegan al worker."""
    for request_number in range(1, 4):
        attempt = request_number + (3 if deferred else 0)
        retryable = True
        terminal_status = "FAILED"
        try:
            result = await client.check_authorization(access_key)
            if result.status == "AUTHORIZED" and result.authorized_xml:
                return result.authorized_xml
            cause = load_errors.Cause(
                {
                    "PENDING_AUTHORIZATION": "SRI_PENDING",
                    "NOT_AUTHORIZED": "SRI_NOT_AUTHORIZED",
                    "TIMEOUT": "SRI_TIMEOUT",
                }.get(result.status, "SRI_XML_UNAVAILABLE")
            )
            terminal_status = "UNAVAILABLE" if result.status != "TIMEOUT" else "FAILED"
            retryable = result.status != "NOT_AUTHORIZED"
        except SriAuthorizationResponseError:
            cause = load_errors.Cause("SRI_RESPONSE_INVALID")
        except httpx.HTTPStatusError as exc:
            cause = load_errors.classify(exc, stage="authorization")
            code = exc.response.status_code
            retryable = code >= 500 or code in (408, 425, 429) or exc.response.is_redirect
        except httpx.RequestError as exc:
            cause = load_errors.classify(exc, stage="authorization")
        except Exception as exc:
            # A programming or adapter failure must stay observable to Celery.
            await _record_recovery_error(
                job_id,
                document_id,
                context=context,
                period_id=period_id,
                cause=load_errors.classify(exc, stage="authorization"),
                stage="authorization",
                attempt=attempt,
            )
            if request_number == 3:
                raise
            await asyncio.sleep(2 ** (request_number - 1))
            continue

        if not retryable or request_number == 3:
            await _mark_item(
                job_id,
                document_id=str(document_id),
                status=terminal_status,
                defer_if_first=retryable,
                cause=cause,
                stage="authorization",
                attempt=attempt,
            )
            return None
        # Empty/pending SOAP responses are normal during processing. Persist the
        # final outcome; technical transport failures keep a diagnostic per attempt.
        if terminal_status == "FAILED":
            await _record_recovery_error(
                job_id,
                document_id,
                context=context,
                period_id=period_id,
                cause=cause,
                stage="authorization",
                attempt=attempt,
            )
        await asyncio.sleep(2 ** (request_number - 1))
    raise AssertionError("Unreachable retry state")


async def _complete(job_id: uuid.UUID) -> None:
    async with SessionFactory() as session, session.begin():
        job = await session.get(TaxXmlRecoveryJob, job_id, with_for_update=True)
        if job is None:
            return
        pending_item = (
            await session.execute(
                select(TaxXmlRecoveryItem.failure_reason, TaxXmlRecoveryItem.updated_at)
                .where(
                    TaxXmlRecoveryItem.tenant_id == job.tenant_id,
                    TaxXmlRecoveryItem.job_id == job.id,
                    TaxXmlRecoveryItem.status == "PENDING",
                )
                .order_by(
                    TaxXmlRecoveryItem.failure_reason.is_not(None), TaxXmlRecoveryItem.updated_at
                )
                .limit(1)
            )
        ).first()
        if pending_item is not None:
            # New arrivals run immediately; a failed key gets exactly one later cycle.
            now = datetime.now(UTC)
            cause, last_try = pending_item
            available_at = now
            if cause:
                last_try = last_try.replace(tzinfo=UTC) if last_try.tzinfo is None else last_try
                available_at = max(now, last_try + DEFERRED_RETRY_DELAY)
            job.status = "QUEUED"
            # Also marks that a future delivery is already present in the outbox.
            job.lease_until = available_at if available_at > now else None
            job.completed_at = None
            session.add(
                OutboxEvent(
                    tenant_id=job.tenant_id,
                    event_type=RECOVERY_REQUESTED_EVENT,
                    aggregate_type="tax_xml_recovery_job",
                    aggregate_id=str(job.id),
                    payload={"entity_id": str(job.id)},
                    correlation_id=str(job.id),
                    available_at=available_at,
                )
            )
            return
        job.status = "COMPLETED"
        job.lease_until = None
        job.completed_at = datetime.now(UTC)


async def run_recovery_job(
    job_id: uuid.UUID,
    *,
    sri_client: SRIClient | None = None,
) -> None:
    client = sri_client or _default_client()
    async with SessionFactory() as session, session.begin():
        job = await session.get(TaxXmlRecoveryJob, job_id, with_for_update=True)
        if job is None or job.status == "COMPLETED":
            return
        now = datetime.now(UTC)
        lease_until = job.lease_until
        if lease_until is not None and lease_until.tzinfo is None:
            lease_until = lease_until.replace(tzinfo=UTC)
        if job.status == "RUNNING" and lease_until is not None and lease_until > now:
            raise RecoveryAlreadyRunningError("XML recovery job has an active lease")
        items = (
            await session.execute(
                select(TaxXmlRecoveryItem.fiscal_document_id, TaxXmlRecoveryItem.failure_reason)
                .where(
                    TaxXmlRecoveryItem.tenant_id == job.tenant_id,
                    TaxXmlRecoveryItem.job_id == job.id,
                    TaxXmlRecoveryItem.status == "PENDING",
                    or_(
                        TaxXmlRecoveryItem.failure_reason.is_(None),
                        TaxXmlRecoveryItem.updated_at <= now - DEFERRED_RETRY_DELAY,
                    ),
                )
                .order_by(TaxXmlRecoveryItem.created_at, TaxXmlRecoveryItem.id)
            )
        ).all()
        if not items and job.status == "QUEUED" and lease_until is not None and lease_until > now:
            return
        job.status = "RUNNING"
        job.lease_until = now + LEASE_DURATION
        job.started_at = job.started_at or now
        tenant_id = job.tenant_id
        period_id = job.tax_period_id
        job_context = _context(job)

    for item_index, (document_id, previous_cause) in enumerate(items):
        if item_index > 0:
            # Consulta secuencial y pausada: evita ráfagas contra el servicio SRI.
            await asyncio.sleep(REQUEST_DELAY_SECONDS)
        async with SessionFactory() as session:
            document = await session.scalar(
                select(FiscalDocument).where(
                    FiscalDocument.tenant_id == tenant_id,
                    FiscalDocument.id == document_id,
                    FiscalDocument.tax_period_id == period_id,
                )
            )
            access_key = document.access_key if document is not None else None
            already_complete = document is not None and not document.is_preliminary
            cancelled = document is not None and document.cancelled_at is not None
        if document is None or access_key is None:
            await _mark_item(
                job_id,
                document_id=str(document_id),
                status="FAILED",
                cause=load_errors.Cause("DOCUMENT_UNAVAILABLE"),
            )
            continue
        if cancelled:
            await _mark_item(job_id, document_id=str(document_id), status="UNAVAILABLE")
            continue
        if already_complete:
            await _mark_item(job_id, document_id=str(document_id), status="RECOVERED")
            continue

        xml = await _fetch_xml(
            client,
            access_key,
            job_id,
            document_id,
            job_context,
            period_id,
            deferred=previous_cause is not None,
        )
        if xml is None:
            continue

        try:
            parsed = parse_authorized_document(xml)
        except (HTTPException, InvalidOperation) as exc:
            if isinstance(exc, HTTPException) and exc.status_code >= 500:
                await _record_recovery_error(
                    job_id,
                    document_id,
                    context=job_context,
                    period_id=period_id,
                    cause=load_errors.classify(exc, stage="parse"),
                    stage="parse",
                )
                raise
            await _mark_item(
                job_id,
                document_id=str(document_id),
                status="FAILED",
                cause=load_errors.classify(exc, stage="parse"),
                stage="parse",
            )
            continue
        except Exception as exc:
            await _record_recovery_error(
                job_id,
                document_id,
                context=job_context,
                period_id=period_id,
                cause=load_errors.classify(exc, stage="parse"),
                stage="parse",
            )
            raise

        stage = "validation"
        try:
            _reject_unless(
                parsed.access_key == access_key,
                "SRI response access key does not match request",
            )

            async with SessionFactory() as session, session.begin():
                await session.scalar(
                    select(Tenant.id).where(Tenant.id == tenant_id).with_for_update()
                )
                job = await session.get(TaxXmlRecoveryJob, job_id, with_for_update=True)
                item = await session.scalar(
                    select(TaxXmlRecoveryItem)
                    .where(
                        TaxXmlRecoveryItem.tenant_id == tenant_id,
                        TaxXmlRecoveryItem.job_id == job_id,
                        TaxXmlRecoveryItem.fiscal_document_id == document_id,
                    )
                    .with_for_update()
                )
                tenant = await session.get(Tenant, tenant_id)
                period = await session.scalar(
                    select(TaxPeriod).where(
                        TaxPeriod.tenant_id == tenant_id,
                        TaxPeriod.id == period_id,
                    )
                )
                current = await session.scalar(
                    select(FiscalDocument).where(
                        FiscalDocument.tenant_id == tenant_id,
                        FiscalDocument.id == document_id,
                    )
                )
                _reject_unless(
                    job is not None
                    and item is not None
                    and tenant is not None
                    and period is not None
                    and current is not None,
                    "Recovery context no longer exists",
                )
                assert job is not None
                assert item is not None
                assert tenant is not None
                assert period is not None
                assert current is not None
                if current.cancelled_at is not None:
                    # La confirmación pudo llegar mientras el SRI respondía.
                    item.failure_reason = None
                    _apply_item_status(job, item=item, status="UNAVAILABLE")
                    continue
                _reject_unless(
                    parsed.authorization_number == access_key,
                    "SRI authorization number does not match access key",
                )
                _reject_unless(
                    parsed.issuer_identification == access_key[10:23],
                    "SRI issuer does not match access key",
                )
                _reject_unless(
                    current.doc_type == parsed.doc_type,
                    "SRI response document type does not match queued document",
                )
                _reject_unless(
                    not current.counterparty_identification
                    or current.counterparty_identification == parsed.issuer_identification,
                    "SRI response issuer does not match queued document",
                )
                _reject_unless(
                    (parsed.issue_date.year, parsed.issue_date.month)
                    == (period.year, period.month),
                    "SRI response belongs to a different tax period",
                )
                _reject_unless(
                    current.access_key == access_key
                    and current.tax_period_id == period.id
                    and current.direction == "RECIBIDO",
                    "Queued fiscal document changed during recovery",
                )
                if not current.is_preliminary:
                    _apply_item_status(job, item=item, status="RECOVERED")
                    continue
                receiver = parsed.receiver_identification
                if not receiver_matches_tenant(receiver, tenant.ruc):
                    if item.status != "PENDING":
                        continue
                    item.failure_reason = None
                    # An absent or anonymous identifier is insufficient to exclude a record.
                    if (
                        receiver
                        and receiver.isascii()
                        and receiver.isdigit()
                        and len(receiver) in (10, 13)
                        and receiver != "9999999999999"
                        and parsed.issuer_identification != tenant.ruc
                    ):
                        item.failure_reason = RECEIVER_MISMATCH
                    await load_errors.record_best_effort(
                        session,
                        _context(job),
                        source="XML_RECOVERY",
                        stage="validation",
                        cause=load_errors.Cause(item.failure_reason or "RECEIVER_UNVERIFIED"),
                        correlation_id=job.id,
                        document_id=current.id,
                        job_id=job.id,
                        period_id=job.tax_period_id,
                    )
                    _apply_item_status(job, item=item, status="FAILED")
                    if item.failure_reason == RECEIVER_MISMATCH:
                        await session.flush()
                        await periods.refresh_period_statuses(
                            session, _context(job), period_id=job.tax_period_id
                        )
                    continue
                context = _context(job)
                stage = "storage"
                record, _duplicate = await evidence.upload_evidence(
                    session,
                    context,
                    filename=f"sri-recovered-{document_id}.xml",
                    data=xml,
                    origin="SRI_AUTHORIZATION_WS",
                    tax_period_id=job.tax_period_id,
                )
                stage = "ingest"
                was_preliminary = current.is_preliminary
                recovered, _created = await ingest.upsert_parsed_document(
                    session,
                    context,
                    parsed=parsed,
                    tenant_ruc=tenant.ruc,
                    evidence_id=record.id,
                )
                _reject_unless(
                    recovered.id == current.id and recovered.tax_period_id == job.tax_period_id,
                    "Recovered XML does not match queued fiscal document",
                )
                if was_preliminary:
                    await purchase_tax_rules.apply_recovered_invoice_rule(
                        session, context, document=recovered, period=period, job_id=job.id
                    )
                await periods.refresh_period_statuses(
                    session,
                    context,
                    period_id=job.tax_period_id,
                )
                await append_audit(
                    session,
                    context=context,
                    action="tax.evidence.sri_recovered",
                    entity_type="fiscal_document",
                    entity_id=str(recovered.id),
                    correlation_id=str(job.id),
                    idempotency_key=f"{job.id}:{recovered.id}",
                    details={"source": "SRI_AUTHORIZATION_WS"},
                )
                session.add(
                    OutboxEvent(
                        tenant_id=tenant_id,
                        event_type="tax.evidence.sri_recovered",
                        aggregate_type="fiscal_document",
                        aggregate_id=str(recovered.id),
                        payload={"entity_id": str(recovered.id), "job_id": str(job.id)},
                        correlation_id=str(job.id),
                        available_at=datetime.now(UTC),
                    )
                )
                # El avance del trabajo comparte el commit con evidencia,
                # ingesta, auditoría y outbox: un crash no duplica el cierre.
                _apply_item_status(
                    job,
                    item=item,
                    status="RECOVERED",
                )
        except RecoveryEvidenceRejectedError as exc:
            await _mark_item(
                job_id,
                document_id=str(document_id),
                status="FAILED",
                cause=load_errors.classify(exc, stage="validation"),
                stage="validation",
            )
        except Exception as exc:
            # El rollback de la operación termina antes de escribir el diagnóstico.
            await _record_recovery_error(
                job_id,
                document_id,
                context=job_context,
                period_id=period_id,
                cause=load_errors.classify(exc, stage=stage),
                stage=stage,
            )
            raise

    await _complete(job_id)


async def handle_recovery_requested(message: OutboxMessage) -> None:
    job_id = uuid.UUID(message.aggregate_id)
    try:
        await run_recovery_job(job_id)
    except RecoveryAlreadyRunningError:
        raise
    except BaseException:
        # Un fallo técnico reabre el trabajo para que el autoretry de Celery
        # continúe desde los ítems que aún estén PENDING.
        async with SessionFactory() as session, session.begin():
            job = await session.get(TaxXmlRecoveryJob, job_id, with_for_update=True)
            if job is not None and job.status != "COMPLETED":
                job.status = "QUEUED"
                job.lease_until = None
        raise


__all__ = [
    "CONSUMER_NAME",
    "RecoveryAlreadyRunningError",
    "handle_recovery_requested",
    "run_recovery_job",
]
