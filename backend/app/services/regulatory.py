"""Lectura compartida entre REST/MCP y registro de presentaciones respaldadas."""

import asyncio
import re
import uuid
from io import BytesIO
from typing import Literal

from fastapi import HTTPException
from pypdf import PdfReader
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.models.platform import Tenant
from app.models.regulatory import RegulatoryCase, RegulatoryDocument, RegulatoryFiling
from app.models.tax import TaxEvidence, TaxPeriod
from app.schemas.regulatory import (
    Authority,
    CaseCreate,
    CaseDetail,
    CaseRead,
    DocumentRead,
    DocumentRole,
    FilingCreate,
    FilingRead,
)
from app.services import storage
from app.services.tax import evidence

_RUC = re.compile(
    r"(?:\bR\.?U\.?C\.?|identificaci[oó]n\s+del\s+contribuyente)"
    r"\s*[:#-]?\s*([0-9]{13})(?!\d)",
    re.IGNORECASE,
)
MAX_DOCUMENT_SIZE = 10 * 1024 * 1024


def pdf_identity(data: bytes) -> tuple[str | None, int]:
    if len(data) > MAX_DOCUMENT_SIZE:
        raise HTTPException(413, "El tamaño máximo es de 10 MB.")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(422, "Se requiere un documento PDF.")
    try:
        reader = PdfReader(BytesIO(data))
        count = len(reader.pages)
        if not 1 <= count <= 1000:
            raise HTTPException(422, "El PDF debe tener entre 1 y 1000 páginas.")
        # En la cabecera de los formularios consta el contribuyente. Una
        # identificación ausente o ambigua conserva el expediente en revisión.
        header = reader.pages[0].extract_text() or ""
        candidates = set(_RUC.findall(header))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "PDF dañado, cifrado o ilegible.") from exc
    return (candidates.pop() if len(candidates) == 1 else None), count


async def _case(
    session: AsyncSession, context: AuthContext, case_id: uuid.UUID, *, lock: bool = False
) -> RegulatoryCase:
    stmt = select(RegulatoryCase).where(
        RegulatoryCase.tenant_id == context.tenant_id, RegulatoryCase.id == case_id
    )
    row = await session.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise HTTPException(404, "Expediente no encontrado.")
    return row


def _summary(case: RegulatoryCase, filed: bool) -> CaseRead:
    return CaseRead.model_validate(
        {
            "id": case.id,
            "tax_period_id": case.tax_period_id,
            "authority": case.authority,
            "jurisdiction": case.jurisdiction or None,
            "obligation": case.obligation,
            "year": case.year,
            "period_label": case.period_label,
            "status": "FILED" if filed else "PENDING",
        }
    )


async def list_cases(
    session: AsyncSession,
    context: AuthContext,
    *,
    limit: int = 50,
    offset: int = 0,
    authority: Authority | None = None,
    year: int | None = None,
    q: str | None = None,
) -> list[CaseRead]:
    filed = exists().where(
        RegulatoryFiling.tenant_id == RegulatoryCase.tenant_id,
        RegulatoryFiling.case_id == RegulatoryCase.id,
    )
    stmt = select(RegulatoryCase, filed).where(RegulatoryCase.tenant_id == context.tenant_id)
    if authority:
        stmt = stmt.where(RegulatoryCase.authority == authority)
    if year:
        stmt = stmt.where(RegulatoryCase.year == year)
    if q:
        stmt = stmt.where(
            or_(
                *[
                    column.icontains(q, autoescape=True)
                    for column in [
                        RegulatoryCase.obligation,
                        RegulatoryCase.period_label,
                        RegulatoryCase.jurisdiction,
                        RegulatoryCase.authority,
                    ]
                ]
            )
        )
    results = await session.execute(
        stmt.order_by(
            RegulatoryCase.year.desc(), RegulatoryCase.created_at.desc(), RegulatoryCase.id
        )
        .offset(offset)
        .limit(limit)
    )
    return [_summary(row, present) for row, present in results]


def _document_view(doc: RegulatoryDocument, source: TaxEvidence, tenant_ruc: str) -> DocumentRead:
    status: Literal["MATCHED", "MISMATCH", "UNREADABLE"] = "UNREADABLE"
    if doc.source_ruc:
        status = "MATCHED" if doc.source_ruc == tenant_ruc else "MISMATCH"
    return DocumentRead.model_validate(
        {
            "id": doc.id,
            "evidence_id": source.id,
            "filename": source.filename,
            "role": doc.role,
            "sha256": source.sha256,
            "identity_status": status,
        }
    )


async def get_case(session: AsyncSession, context: AuthContext, case_id: uuid.UUID) -> CaseDetail:
    case = await _case(session, context, case_id)
    tenant_ruc = await session.scalar(select(Tenant.ruc).where(Tenant.id == context.tenant_id))
    documents = await session.execute(
        select(RegulatoryDocument, TaxEvidence)
        .join(TaxEvidence, TaxEvidence.id == RegulatoryDocument.evidence_id)
        .where(
            RegulatoryDocument.tenant_id == context.tenant_id,
            TaxEvidence.tenant_id == context.tenant_id,
            RegulatoryDocument.case_id == case_id,
        )
        .order_by(TaxEvidence.uploaded_at, RegulatoryDocument.id)
    )
    filings = (
        await session.scalars(
            select(RegulatoryFiling)
            .where(
                RegulatoryFiling.tenant_id == context.tenant_id, RegulatoryFiling.case_id == case_id
            )
            .order_by(RegulatoryFiling.version.desc())
        )
    ).all()
    return CaseDetail(
        **_summary(case, bool(filings)).model_dump(),
        documents=[_document_view(doc, source, tenant_ruc or "") for doc, source in documents],
        filings=[FilingRead.model_validate(row) for row in filings],
    )


async def create_case(session: AsyncSession, context: AuthContext, data: CaseCreate) -> CaseRead:
    values = data.model_dump(by_alias=False)
    values["jurisdiction"] = data.jurisdiction or ""
    if data.tax_period_id:
        period = await session.scalar(
            select(TaxPeriod).where(
                TaxPeriod.id == data.tax_period_id, TaxPeriod.tenant_id == context.tenant_id
            )
        )
        if period is None:
            raise HTTPException(404, "Período tributario no encontrado.")
        if (
            data.authority != "SRI"
            or data.obligation.upper() != "IVA"
            or period.obligation_type != "IVA"
            or period.year != data.year
        ):
            raise HTTPException(422, "Selecciona un período de IVA correspondiente al ejercicio.")
        values["period_label"] = f"{period.year:04d}-{period.month:02d}"
        linked = await session.scalar(
            select(RegulatoryCase.id).where(
                RegulatoryCase.tenant_id == context.tenant_id,
                RegulatoryCase.tax_period_id == data.tax_period_id,
            )
        )
        if linked:
            raise HTTPException(409, "Ya existe un expediente para ese período tributario.")
    existing = await session.scalar(
        select(RegulatoryCase.id).filter_by(
            tenant_id=context.tenant_id, **{k: v for k, v in values.items() if k != "tax_period_id"}
        )
    )
    if existing:
        raise HTTPException(409, "Ya existe un expediente con esa carpeta y período.")
    row = RegulatoryCase(tenant_id=context.tenant_id, **values)
    session.add(row)
    await session.flush()
    return _summary(row, False)


async def add_document(
    session: AsyncSession,
    context: AuthContext,
    case_id: uuid.UUID,
    role: DocumentRole,
    *,
    evidence_id: uuid.UUID | None,
    filename: str | None,
    data: bytes | None,
) -> DocumentRead:
    case = await _case(session, context, case_id)
    if evidence_id is not None:
        found = await session.scalar(
            select(TaxEvidence).where(
                TaxEvidence.id == evidence_id, TaxEvidence.tenant_id == context.tenant_id
            )
        )
        if found is None:
            raise HTTPException(404, "Evidencia no encontrada.")
        if found.file_type != "PDF" or found.size_bytes > MAX_DOCUMENT_SIZE:
            raise HTTPException(422, "Selecciona evidencia PDF de hasta 10 MB.")
        source = found
        data = await storage.download_artifact(object_key=source.object_key)
    if data is None:
        raise HTTPException(422, "Selecciona un documento.")
    source_ruc, pages = await asyncio.to_thread(pdf_identity, data)
    if evidence_id is None:
        if not filename or not filename.lower().endswith(".pdf"):
            raise HTTPException(422, "El archivo debe tener extensión PDF.")
        source, _ = await evidence.upload_evidence(session, context, filename=filename, data=data)
    if (
        role in ("DECLARATION", "RECEIPT")
        and case.tax_period_id is not None
        and source.tax_period_id is not None
        and case.tax_period_id != source.tax_period_id
    ):
        raise HTTPException(422, "La evidencia vinculada corresponde a otro período tributario.")
    existing = await session.scalar(
        select(RegulatoryDocument).filter_by(
            tenant_id=context.tenant_id, case_id=case_id, role=role, evidence_id=source.id
        )
    )
    if existing is None:
        existing = RegulatoryDocument(
            tenant_id=context.tenant_id,
            case_id=case_id,
            role=role,
            evidence_id=source.id,
            source_ruc=source_ruc,
            page_count=pages,
        )
        session.add(existing)
        await session.flush()
    tenant_ruc = await session.scalar(select(Tenant.ruc).where(Tenant.id == context.tenant_id))
    return _document_view(existing, source, tenant_ruc or "")


async def register_filing(
    session: AsyncSession, context: AuthContext, case_id: uuid.UUID, data: FilingCreate
) -> FilingRead:
    if context.actor_type != "USER" or context.roles.isdisjoint({"admin", "owner", "accountant"}):
        raise HTTPException(403, "La confirmación requiere un responsable autorizado.")
    await _case(session, context, case_id, lock=True)
    tenant_ruc = await session.scalar(select(Tenant.ruc).where(Tenant.id == context.tenant_id))
    if data.subject_ruc != tenant_ruc:
        raise HTTPException(422, "El contribuyente del formulario no coincide con la empresa.")
    latest = await session.scalar(
        select(RegulatoryFiling)
        .where(RegulatoryFiling.tenant_id == context.tenant_id, RegulatoryFiling.case_id == case_id)
        .order_by(RegulatoryFiling.version.desc())
        .limit(1)
    )
    if data.supersedes_id != (latest.id if latest else None):
        raise HTTPException(409, "La presentación vigente cambió. Revisa su versión.")
    if await session.scalar(
        select(RegulatoryFiling.id).where(
            RegulatoryFiling.tenant_id == context.tenant_id,
            RegulatoryFiling.case_id == case_id,
            RegulatoryFiling.reference == data.reference,
        )
    ):
        raise HTTPException(409, "La referencia oficial ya existe en este expediente.")
    if latest and data.filed_on < latest.filed_on:
        raise HTTPException(422, "Una sustitutiva no puede preceder al original.")
    document_ids = (data.declaration_document_id, data.receipt_document_id)
    docs = {
        d.id: d
        for d in await session.scalars(
            select(RegulatoryDocument).where(
                RegulatoryDocument.tenant_id == context.tenant_id,
                RegulatoryDocument.case_id == case_id,
                RegulatoryDocument.id.in_(document_ids),
            )
        )
    }
    for did, role in zip(document_ids, ("DECLARATION", "RECEIPT"), strict=True):
        if did not in docs or docs[did].role != role:
            raise HTTPException(422, "Selecciona la declaración y el acuse del expediente.")
        if docs[did].source_ruc != tenant_ruc:
            raise HTTPException(422, "Verifica el RUC en el documento fuente antes de confirmar.")
    if docs[data.declaration_document_id].evidence_id == docs[data.receipt_document_id].evidence_id:
        raise HTTPException(422, "Se requieren dos archivos distintos para declaración y acuse.")
    # Cada evidencia identifica una huella SHA-256 por empresa, incluso al cambiar de rol.
    if latest and await session.scalar(
        select(RegulatoryFiling.id)
        .join(
            RegulatoryDocument,
            or_(
                RegulatoryDocument.id == RegulatoryFiling.declaration_document_id,
                RegulatoryDocument.id == RegulatoryFiling.receipt_document_id,
            ),
        )
        .where(
            RegulatoryFiling.tenant_id == context.tenant_id,
            RegulatoryFiling.case_id == case_id,
            RegulatoryDocument.tenant_id == context.tenant_id,
            RegulatoryDocument.case_id == case_id,
            RegulatoryDocument.evidence_id.in_([doc.evidence_id for doc in docs.values()]),
        )
        .limit(1)
    ):
        raise HTTPException(409, "La declaración y el acuse deben ser nuevos para esta versión.")
    if any(v.page > (docs[data.declaration_document_id].page_count or 0) for v in data.amounts):
        raise HTTPException(422, "La página del casillero no existe en la declaración.")
    row = RegulatoryFiling(
        tenant_id=context.tenant_id,
        case_id=case_id,
        confirmed_by=context.actor_id,
        version=(latest.version + 1 if latest else 1),
        **data.model_dump(by_alias=False, exclude={"subject_ruc", "amounts"}),
        amounts=[v.model_dump(mode="json") for v in data.amounts],
    )
    session.add(row)
    await session.flush()
    return FilingRead.model_validate(row)
