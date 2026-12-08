"""Archivo por empresa, organismo y período."""

import hashlib
import uuid
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_scopes
from app.db.session import get_session
from app.models.platform import Tenant
from app.models.regulatory import RegulatoryDocument
from app.schemas.regulatory import (
    Authority,
    CaseCreate,
    CaseDelete,
    CaseDetail,
    CaseRead,
    DocumentRead,
    DocumentRole,
    FilingCreate,
    FilingRead,
    FiscalMonthLink,
    FolderDelete,
    FolderDeleted,
    FolderRename,
    ItemRename,
    RegulatoryDocumentReading,
    RegulatoryName,
    RegulatoryNames,
)
from app.services import regulatory, regulatory_folders, regulatory_names
from app.services.tax import evidence
from app.services.unit_of_work import append_audit, execute_idempotent

router = APIRouter(prefix="/regulatory", tags=["regulatory"])
Session = Annotated[AsyncSession, Depends(get_session)]
Reader = Annotated[AuthContext, Depends(require_scopes("tax:read"))]
Writer = Annotated[AuthContext, Depends(require_scopes("tax:write"))]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=16, max_length=128)]


@router.delete("/folders", response_model=FolderDeleted)
async def delete_folder(
    data: FolderDelete | CaseDelete, session: Session, context: Writer, key: Key
) -> dict[str, object]:
    async def remove() -> tuple[str, dict[str, object]]:
        identity, result = await regulatory_folders.delete_empty_folder(session, context, data)
        return identity, result.model_dump(mode="json")

    return await execute_idempotent(
        session,
        context=context,
        operation="regulatory.folder.delete",
        idempotency_key=key,
        request_payload=data.model_dump(mode="json"),
        action="regulatory.folder.deleted",
        entity_type="regulatory_folder",
        audit_details={"target": data.model_dump(mode="json")},
        callback=remove,
    )


@router.get("/cases", response_model=list[CaseRead])
async def list_cases(
    session: Session,
    context: Reader,
    authority: Authority | None = None,
    year: Annotated[int | None, Query(ge=1900, le=2100)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[CaseRead]:
    return await regulatory.list_cases(
        session, context, authority=authority, year=year, q=q, limit=limit, offset=offset
    )


@router.get("/cases/{case_id}", response_model=CaseDetail)
async def get_case(case_id: uuid.UUID, session: Session, context: Reader) -> CaseDetail:
    return await regulatory.get_case(session, context, case_id)


@router.post("/cases", response_model=CaseRead, status_code=201)
async def post_case(
    data: CaseCreate, session: Session, context: Writer, key: Key
) -> dict[str, object]:
    async def create() -> tuple[str, dict[str, object]]:
        row = await regulatory.create_case(session, context, data)
        return str(row.id), row.model_dump(mode="json")

    return await execute_idempotent(
        session,
        context=context,
        operation="regulatory.case.create",
        idempotency_key=key,
        request_payload=data.model_dump(mode="json"),
        action="regulatory.case.created",
        entity_type="regulatory_case",
        callback=create,
    )


@router.post("/cases/{case_id}/documents", response_model=DocumentRead, status_code=201)
async def post_document(
    case_id: uuid.UUID,
    session: Session,
    context: Writer,
    key: Key,
    role: Annotated[DocumentRole, Form()],
    file: Annotated[UploadFile | None, File()] = None,
    evidence_id: Annotated[uuid.UUID | None, Form(alias="evidenceId")] = None,
) -> dict[str, object]:
    if (file is None) == (evidence_id is None):
        raise HTTPException(422, "Selecciona un archivo o una evidencia existente.")
    content = await file.read(regulatory.MAX_DOCUMENT_SIZE + 1) if file else None
    filename = file.filename if file else None
    digest = hashlib.sha256(content).hexdigest() if content is not None else None

    async def attach() -> tuple[str, dict[str, object]]:
        doc = await regulatory.add_document(
            session,
            context,
            case_id,
            role,
            evidence_id=evidence_id,
            filename=filename,
            data=content,
        )
        return str(doc.id), doc.model_dump(mode="json")

    return await execute_idempotent(
        session,
        context=context,
        operation="regulatory.document.attach",
        idempotency_key=key,
        request_payload={
            "case": str(case_id),
            "role": role,
            "sha256": digest,
            "name": filename,
            "evidence": str(evidence_id),
        },
        action="regulatory.document.attached",
        entity_type="regulatory_document",
        callback=attach,
    )


@router.get(
    "/cases/{case_id}/documents/{document_id}/reading", response_model=RegulatoryDocumentReading
)
async def read_document(
    case_id: uuid.UUID,
    document_id: uuid.UUID,
    session: Session,
    context: Reader,
    response: Response,
) -> RegulatoryDocumentReading:
    response.headers["Cache-Control"] = "private, no-store"
    return await regulatory.read_case_document(session, context, case_id, document_id)


@router.get("/cases/{case_id}/documents/{document_id}/download")
async def download(
    case_id: uuid.UUID,
    document_id: uuid.UUID,
    session: Session,
    context: Reader,
    response: Response,
    page: Annotated[int | None, Query(ge=1, le=1000)] = None,
) -> dict[str, str]:
    if session.in_transaction():
        await session.rollback()
    async with session.begin():
        await session.scalar(
            select(Tenant.id).where(Tenant.id == context.tenant_id).with_for_update()
        )
        result = await session.execute(
            select(
                RegulatoryDocument.evidence_id,
                RegulatoryDocument.display_name,
                RegulatoryDocument.page_count,
            ).where(
                RegulatoryDocument.tenant_id == context.tenant_id,
                RegulatoryDocument.case_id == case_id,
                RegulatoryDocument.id == document_id,
            )
        )
        document = result.one_or_none()
        if document is None:
            raise HTTPException(404, "Documento no encontrado.")
        if page is not None and page > (document.page_count or 0):
            raise HTTPException(422, "La página solicitada no existe en el documento.")
        filename = (
            regulatory_names.pdf_filename(document.display_name) if document.display_name else None
        )
        url = await evidence.download_url(
            session,
            context,
            evidence_id=document.evidence_id,
            download_filename=filename,
            inline_pdf=page is not None,
        )
        request_id = str(uuid.uuid4())
        await append_audit(
            session,
            context=context,
            action="regulatory.document.download_requested",
            entity_type="regulatory_document",
            entity_id=str(document_id),
            correlation_id=request_id,
            idempotency_key=request_id,
            details={"case_id": str(case_id)},
        )
    response.headers["Cache-Control"] = "no-store"
    return {"url": f"{url}#page={page}" if page is not None else url}


@router.post("/cases/{case_id}/fiscal-period", response_model=CaseRead)
async def link_fiscal_period(
    case_id: uuid.UUID, data: FiscalMonthLink, session: Session, context: Writer, key: Key
) -> dict[str, object]:
    async def link() -> tuple[str, dict[str, object]]:
        case = await regulatory.link_fiscal_period(session, context, case_id, data)
        return str(case.id), case.model_dump(mode="json")

    return await execute_idempotent(
        session, context=context, operation="regulatory.fiscal_period.link",
        idempotency_key=key, request_payload={"case": str(case_id), **data.model_dump(mode="json")},
        action="regulatory.fiscal_period.linked", entity_type="regulatory_case", callback=link,
        audit_details=data.model_dump(mode="json", exclude_none=True),
    )


@router.post("/cases/{case_id}/filings", response_model=FilingRead, status_code=201)
async def post_filing(
    case_id: uuid.UUID, data: FilingCreate, session: Session, context: Writer, key: Key
) -> dict[str, object]:
    async def register() -> tuple[str, dict[str, object]]:
        row = await regulatory.register_filing(session, context, case_id, data)
        return str(row.id), row.model_dump(mode="json")

    return await execute_idempotent(
        session,
        context=context,
        operation="regulatory.filing.register",
        idempotency_key=key,
        request_payload={"case": str(case_id), **data.model_dump(mode="json")},
        action="regulatory.filing.registered",
        entity_type="regulatory_filing",
        callback=register,
    )


@router.get("/names", response_model=RegulatoryNames)
async def list_names(session: Session, context: Reader) -> RegulatoryNames:
    return await regulatory_names.list_names(session, context.tenant_id)


@router.put("/names", response_model=RegulatoryName)
async def rename(
    data: FolderRename | ItemRename, session: Session, context: Writer, key: Key
) -> dict[str, object]:
    async def apply() -> tuple[str, dict[str, object]]:
        if isinstance(data, FolderRename):
            entity = await regulatory_names.rename_folder(session, context.tenant_id, data)
        else:
            entity = await regulatory_names.rename_item(session, context.tenant_id, data)
        return entity, {"name": data.name}

    return await execute_idempotent(
        session,
        context=context,
        operation="regulatory.rename",
        idempotency_key=key,
        request_payload=data.model_dump(mode="json"),
        action="regulatory.renamed",
        entity_type="regulatory_" + data.kind,
        callback=apply,
    )
