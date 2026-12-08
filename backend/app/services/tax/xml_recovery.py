"""Crea y consulta trabajos para completar XML recibidos desde el SRI."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import UTC, datetime
from itertools import batched

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.models.platform import OutboxEvent
from app.models.tax import FiscalDocument, TaxPeriod, TaxXmlRecoveryItem, TaxXmlRecoveryJob
from app.services import access_key as access_key_service
from app.services.tax.document_scope import eligible_fiscal_document

RECOVERY_REQUESTED_EVENT = "tax.xml_recovery.requested"


async def job_read_payload(
    session: AsyncSession,
    context: AuthContext,
    job: TaxXmlRecoveryJob,
    *,
    items: Sequence[TaxXmlRecoveryItem],
) -> dict[str, object]:
    """Expone solo los campos públicos del trabajo y descarta metadatos ORM."""
    excluded_count = await session.scalar(
        select(func.count(FiscalDocument.id)).where(
            FiscalDocument.tenant_id == context.tenant_id,
            FiscalDocument.tax_period_id == job.tax_period_id,
            FiscalDocument.cancelled_at.is_(None),
            ~eligible_fiscal_document(),
        )
    )
    return {
        "id": job.id,
        "tax_period_id": job.tax_period_id,
        "status": job.status,
        "total_count": job.total_count,
        "processed_count": job.processed_count,
        "recovered_count": job.recovered_count,
        "unavailable_count": job.unavailable_count,
        "failed_count": job.failed_count,
        "items": list(items),
        "blocked_receiver_count": excluded_count or 0,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
    }


async def create_job(
    session: AsyncSession,
    context: AuthContext,
    *,
    period_id: uuid.UUID,
    reuse_active: bool = False,
    document_ids: Collection[uuid.UUID] | None = None,
) -> TaxXmlRecoveryJob:
    job = await _schedule_job(
        session,
        context,
        period_id=period_id,
        reuse_active=reuse_active,
        document_ids=document_ids,
        automatic=False,
    )
    assert job is not None
    return job


async def enqueue_documents(
    session: AsyncSession,
    context: AuthContext,
    *,
    period_id: uuid.UUID,
    document_ids: Collection[uuid.UUID],
) -> TaxXmlRecoveryJob | None:
    """Programa únicamente los preliminares nuevos de esta carga, en la misma transacción."""
    if not document_ids:
        return None
    return await _schedule_job(
        session,
        context,
        period_id=period_id,
        reuse_active=True,
        document_ids=document_ids,
        automatic=True,
    )


async def _schedule_job(
    session: AsyncSession,
    context: AuthContext,
    *,
    period_id: uuid.UUID,
    reuse_active: bool,
    document_ids: Collection[uuid.UUID] | None,
    automatic: bool,
) -> TaxXmlRecoveryJob | None:
    period = await session.scalar(
        select(TaxPeriod)
        .where(
            TaxPeriod.tenant_id == context.tenant_id,
            TaxPeriod.id == period_id,
            TaxPeriod.obligation_type == "IVA",
        )
        .with_for_update()
    )
    if period is None:
        raise HTTPException(status_code=404, detail="Tax period not found")
    if period.status == "DECLARADO":
        if automatic:
            return None
        raise HTTPException(status_code=409, detail="Declared periods cannot recover XML")

    active = await session.scalar(
        select(TaxXmlRecoveryJob)
        .where(
            TaxXmlRecoveryJob.tenant_id == context.tenant_id,
            TaxXmlRecoveryJob.tax_period_id == period_id,
            TaxXmlRecoveryJob.status.in_(("QUEUED", "RUNNING")),
        )
        .with_for_update()
    )
    if active is not None and not reuse_active:
        raise HTTPException(status_code=409, detail="XML recovery is already running")

    candidates = select(FiscalDocument.id, FiscalDocument.access_key).where(
        eligible_fiscal_document(),
        FiscalDocument.cancelled_at.is_(None),
        FiscalDocument.tenant_id == context.tenant_id,
        FiscalDocument.tax_period_id == period_id,
        FiscalDocument.direction == "RECIBIDO",
        FiscalDocument.is_preliminary.is_(True),
        FiscalDocument.access_key.is_not(None),
    )
    if active is not None:
        candidates = candidates.where(
            ~select(TaxXmlRecoveryItem.id)
            .where(
                TaxXmlRecoveryItem.tenant_id == context.tenant_id,
                TaxXmlRecoveryItem.job_id == active.id,
                TaxXmlRecoveryItem.fiscal_document_id == FiscalDocument.id,
            )
            .exists()
        )

    # Several monthly reports can exceed the PostgreSQL driver's bind limit.
    groups = batched(set(document_ids), 10000) if document_ids is not None else (None,)
    eligible: list[uuid.UUID] = []
    for ids in groups:
        query = candidates if ids is None else candidates.where(FiscalDocument.id.in_(ids))
        eligible.extend(
            doc_id
            for doc_id, key in await session.execute(
                query.order_by(FiscalDocument.issue_date, FiscalDocument.id)
            )
            if key and access_key_service.verify_access_key(key)
        )
    if automatic and not eligible:
        return None
    job = active
    if job is None:
        job = TaxXmlRecoveryJob(
            tenant_id=context.tenant_id,
            tax_period_id=period_id,
            status="QUEUED" if eligible else "COMPLETED",
            total_count=0,
            requested_by_actor_id=context.actor_id,
            requested_by_actor_type=context.actor_type,
        )
        session.add(job)
        await session.flush()
        if automatic:
            session.add(
                OutboxEvent(
                    tenant_id=context.tenant_id,
                    event_type=RECOVERY_REQUESTED_EVENT,
                    aggregate_type="tax_xml_recovery_job",
                    aggregate_id=str(job.id),
                    payload={"entity_id": str(job.id)},
                    correlation_id=str(job.id),
                    available_at=datetime.now(UTC),
                )
            )
    job.total_count += len(eligible)
    session.add_all(
        [
            TaxXmlRecoveryItem(
                tenant_id=context.tenant_id,
                job_id=job.id,
                fiscal_document_id=doc_id,
                status="PENDING",
            )
            for doc_id in eligible
        ]
    )
    await session.flush()
    return job


async def latest_job(
    session: AsyncSession,
    context: AuthContext,
    *,
    period_id: uuid.UUID,
) -> TaxXmlRecoveryJob | None:
    job: TaxXmlRecoveryJob | None = await session.scalar(
        select(TaxXmlRecoveryJob)
        .where(
            TaxXmlRecoveryJob.tenant_id == context.tenant_id,
            TaxXmlRecoveryJob.tax_period_id == period_id,
        )
        .order_by(TaxXmlRecoveryJob.created_at.desc(), TaxXmlRecoveryJob.id.desc())
        .limit(1)
    )
    return job


async def unresolved_items(
    session: AsyncSession,
    context: AuthContext,
    *,
    job_id: uuid.UUID,
) -> list[TaxXmlRecoveryItem]:
    """Ítems que requieren acción humana; no expone claves ni XML."""
    return list(
        await session.scalars(
            select(TaxXmlRecoveryItem)
            .where(
                TaxXmlRecoveryItem.tenant_id == context.tenant_id,
                TaxXmlRecoveryItem.job_id == job_id,
                TaxXmlRecoveryItem.status.in_(("UNAVAILABLE", "FAILED")),
            )
            .order_by(TaxXmlRecoveryItem.created_at, TaxXmlRecoveryItem.id)
        )
    )


__all__ = [
    "RECOVERY_REQUESTED_EVENT",
    "create_job",
    "latest_job",
    "unresolved_items",
]
