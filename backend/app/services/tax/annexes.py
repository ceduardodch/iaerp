"""Generacion y custodia privada de anexos tributarios."""

from __future__ import annotations

import hashlib
import uuid

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.models.platform import Tenant
from app.models.tax import FiscalDocument, FiscalDocumentTax, FiscalRetention, TaxAnnex, TaxPeriod
from app.services import storage
from app.services.tax import ats_customers
from app.services.tax.ats import ats_filename, build_ats_xml, build_ats_zip
from app.services.tax.ats_builder import build_ats_input
from app.services.tax.ats_validation import validate_ats_xml
from app.services.tax.document_scope import eligible_fiscal_document
from app.services.tax.external_purchases import external_payment_details, external_review_reasons


def _object_key(*, tenant_id: uuid.UUID, period_id: uuid.UUID, version: int, filename: str) -> str:
    return f"{tenant_id}/tax/annexes/{period_id}/ATS/v{version}/{filename}"


async def generate_ats(
    session: AsyncSession,
    context: AuthContext,
    *,
    period: TaxPeriod,
    missing_sales_payment_method: str | None = None,
    foreign_customer_types: dict[str, str] | None = None,
) -> TaxAnnex:
    """Genera un ATS solo si cada dato exigido tiene evidencia."""
    tenant = await session.scalar(select(Tenant).where(Tenant.id == context.tenant_id))
    if tenant is None:
        raise HTTPException(status_code=404, detail="Tenant not found")
    documents = list(
        await session.scalars(
            select(FiscalDocument).where(
                FiscalDocument.cancelled_at.is_(None),
                FiscalDocument.tenant_id == context.tenant_id,
                eligible_fiscal_document(),
                FiscalDocument.tax_period_id == period.id,
            )
        )
    )
    payments = await external_payment_details(
        session, tenant_id=context.tenant_id, year=period.year, month=period.month
    )
    external_reasons = external_review_reasons(payments, documents)
    if external_reasons:
        raise HTTPException(status_code=422, detail=" ".join(external_reasons))
    document_ids = [document.id for document in documents]
    related_keys = {
        document.related_access_key
        for document in documents
        if document.doc_type in {"NOTA_CREDITO", "NOTA_DEBITO"} and document.related_access_key
    }
    related_documents: list[FiscalDocument] = []
    if related_keys:
        related_documents = list(
            await session.scalars(
                select(FiscalDocument).where(
                    FiscalDocument.cancelled_at.is_(None),
                    FiscalDocument.tenant_id == context.tenant_id,
                    eligible_fiscal_document(),
                    FiscalDocument.access_key.in_(related_keys),
                )
            )
        )
    taxes: list[FiscalDocumentTax] = []
    retentions: list[FiscalRetention] = []
    if document_ids:
        taxes = list(
            await session.scalars(
                select(FiscalDocumentTax).where(
                    FiscalDocumentTax.tenant_id == context.tenant_id,
                    FiscalDocumentTax.fiscal_document_id.in_(document_ids),
                )
            )
        )
        retentions = list(
            await session.scalars(
                select(FiscalRetention).where(
                    FiscalRetention.tenant_id == context.tenant_id,
                    FiscalRetention.fiscal_document_id.in_(document_ids),
                )
            )
        )
    customer_types = await ats_customers.remember_customer_types(
        session,
        context,
        period=period,
        documents=documents,
        declarations=foreign_customer_types or {},
    )
    result = build_ats_input(
        period=period,
        identification=tenant.ruc,
        legal_name=tenant.name,
        documents=documents,
        taxes=taxes,
        retentions=retentions,
        related_documents=related_documents,
        missing_sales_payment_method=missing_sales_payment_method,
        foreign_customer_types=customer_types,
    )
    if result.missing:
        raise HTTPException(
            status_code=422,
            detail="No se puede generar ATS con datos sin respaldo: " + " ".join(result.missing),
        )

    version = (
        await session.scalar(
            select(func.max(TaxAnnex.version)).where(
                TaxAnnex.tenant_id == context.tenant_id,
                TaxAnnex.tax_period_id == period.id,
                TaxAnnex.annex_type == "ATS",
            )
        )
        or 0
    ) + 1
    filename = ats_filename(result.data)
    xml_bytes = build_ats_xml(result.data)
    try:
        validate_ats_xml(xml_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    zip_bytes = build_ats_zip(xml_bytes, filename=filename)
    xml_key = _object_key(
        tenant_id=context.tenant_id,
        period_id=period.id,
        version=version,
        filename=filename,
    )
    zip_key = _object_key(
        tenant_id=context.tenant_id,
        period_id=period.id,
        version=version,
        filename=filename.replace(".xml", ".zip"),
    )
    await storage.upload_private_object(
        object_key=xml_key, data=xml_bytes, content_type="application/xml"
    )
    await storage.upload_private_object(
        object_key=zip_key, data=zip_bytes, content_type="application/zip"
    )
    annex = TaxAnnex(
        tenant_id=context.tenant_id,
        tax_period_id=period.id,
        annex_type="ATS",
        xml_object_key=xml_key,
        zip_object_key=zip_key,
        xml_sha256=hashlib.sha256(xml_bytes).hexdigest(),
        version=version,
    )
    session.add(annex)
    await session.flush()
    return annex


async def download_url(
    session: AsyncSession,
    context: AuthContext,
    *,
    annex_id: uuid.UUID,
) -> str:
    annex = await session.scalar(
        select(TaxAnnex).where(TaxAnnex.tenant_id == context.tenant_id, TaxAnnex.id == annex_id)
    )
    if annex is None or not annex.zip_object_key:
        raise HTTPException(status_code=404, detail="Tax annex not found")
    return await storage.generate_presigned_download_url(
        object_key=annex.zip_object_key,
        file_name=f"ATS-v{annex.version}.zip",
        content_type="application/zip",
    )


__all__ = ["download_url", "generate_ats"]
