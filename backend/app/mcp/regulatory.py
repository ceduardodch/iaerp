"""Proyecciones de solo lectura. Los adjuntos y los datos de los actores son privados."""

import uuid
from datetime import date
from typing import Literal

from fastapi import HTTPException

from app.schemas.regulatory import (
    Authority,
    CaseDetail,
    DeclaredAmount,
    DocumentRole,
    FilingRead,
    RegulatoryModel,
)


class RegulatoryCaseSummary(RegulatoryModel):
    id: uuid.UUID
    authority: Authority
    obligation: str
    year: int
    period_label: str
    jurisdiction: str | None
    status: Literal["PENDING", "FILED"]


class RegulatoryCasePage(RegulatoryModel):
    cases: list[RegulatoryCaseSummary]
    next_offset: int | None


class RegulatorySource(RegulatoryModel):
    id: uuid.UUID
    role: DocumentRole
    identity_status: Literal["MATCHED", "UNREADABLE"]


class RegulatoryPresentation(RegulatoryModel):
    id: uuid.UUID
    version: int
    filed_on: date
    declaration_document_id: uuid.UUID
    receipt_document_id: uuid.UUID
    supersedes_id: uuid.UUID | None
    amounts: list[DeclaredAmount]


class RegulatoryCaseReport(RegulatoryModel):
    case: RegulatoryCaseSummary
    documents: list[RegulatorySource]
    current_version: int | None
    presentation: RegulatoryPresentation | None
    missing: list[Literal["DECLARATION", "RECEIPT", "CONFIRMED_FILING", "CONFIRMED_AMOUNTS"]]


def project_case(case: CaseDetail, version: int | None) -> RegulatoryCaseReport:
    latest = max(case.filings, key=lambda f: f.version, default=None)
    selected: FilingRead | None = latest
    if version is not None:
        selected = next((f for f in case.filings if f.version == version), None)
        if selected is None:
            raise HTTPException(status_code=404, detail="Versión no disponible.")

    available = {doc.role for doc in case.documents if doc.identity_status == "MATCHED"}
    missing: list[Literal["DECLARATION", "RECEIPT", "CONFIRMED_FILING", "CONFIRMED_AMOUNTS"]] = []
    if "DECLARATION" not in available:
        missing.append("DECLARATION")
    if "RECEIPT" not in available:
        missing.append("RECEIPT")
    if selected is None:
        missing.append("CONFIRMED_FILING")
    if selected is None or not selected.amounts:
        missing.append("CONFIRMED_AMOUNTS")
    return RegulatoryCaseReport(
        case=RegulatoryCaseSummary.model_validate(case),
        documents=[
            RegulatorySource(id=doc.id, role=doc.role, identity_status=doc.identity_status)
            for doc in case.documents if doc.identity_status != "MISMATCH"
        ],
        current_version=latest.version if latest else None,
        presentation=RegulatoryPresentation.model_validate(selected) if selected else None,
        missing=missing,
    )
