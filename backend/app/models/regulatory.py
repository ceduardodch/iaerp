"""Expedientes por empresa y presentaciones oficiales inmutables."""

import uuid
from datetime import date

from sqlalchemy import JSON, Date, ForeignKeyConstraint, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.masters import TenantEntityMixin


class RegulatoryCase(UUIDPrimaryKeyMixin, TimestampMixin, TenantEntityMixin, Base):
    __tablename__ = "regulatory_cases"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "tax_period_id"],
            ["tax_periods.tenant_id", "tax_periods.id"],
            name="fk_reg_case_tax_period",
        ),
        UniqueConstraint("tenant_id", "tax_period_id", name="uq_reg_case_tax_period"),
        UniqueConstraint("tenant_id", "id", name="uq_reg_case_tenant_id"),
        UniqueConstraint(
            "tenant_id",
            "authority",
            "jurisdiction",
            "obligation",
            "year",
            "period_label",
            name="uq_reg_case_folder",
        ),
    )
    display_name: Mapped[str | None] = mapped_column(String(160))
    tax_period_id: Mapped[uuid.UUID | None]
    authority: Mapped[str] = mapped_column(String(20))
    jurisdiction: Mapped[str] = mapped_column(String(120), default="")
    obligation: Mapped[str] = mapped_column(String(160))
    year: Mapped[int] = mapped_column(Integer)
    period_label: Mapped[str] = mapped_column(String(100))


class RegulatoryDocument(UUIDPrimaryKeyMixin, TenantEntityMixin, Base):
    __tablename__ = "regulatory_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["regulatory_cases.tenant_id", "regulatory_cases.id"],
            name="fk_reg_doc_case",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "evidence_id"],
            ["tax_evidence.tenant_id", "tax_evidence.id"],
            name="fk_reg_doc_evidence",
        ),
        UniqueConstraint("tenant_id", "case_id", "id", name="uq_reg_doc_case_id"),
        UniqueConstraint("case_id", "role", "evidence_id", name="uq_reg_doc_role_file"),
    )
    case_id: Mapped[uuid.UUID]
    display_name: Mapped[str | None] = mapped_column(String(160))
    evidence_id: Mapped[uuid.UUID]
    role: Mapped[str] = mapped_column(String(24))
    source_ruc: Mapped[str | None] = mapped_column(String(13))
    page_count: Mapped[int | None]


class RegulatoryFiling(UUIDPrimaryKeyMixin, TimestampMixin, TenantEntityMixin, Base):
    __tablename__ = "regulatory_filings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["regulatory_cases.tenant_id", "regulatory_cases.id"],
            name="fk_reg_filing_case",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "case_id", "supersedes_id"],
            ["regulatory_filings.tenant_id", "regulatory_filings.case_id", "regulatory_filings.id"],
            name="fk_reg_filing_prior",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "case_id", "declaration_document_id"],
            [
                "regulatory_documents.tenant_id",
                "regulatory_documents.case_id",
                "regulatory_documents.id",
            ],
            name="fk_reg_filing_declaration",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "case_id", "receipt_document_id"],
            [
                "regulatory_documents.tenant_id",
                "regulatory_documents.case_id",
                "regulatory_documents.id",
            ],
            name="fk_reg_filing_receipt",
        ),
        UniqueConstraint("tenant_id", "case_id", "id", name="uq_reg_filing_case_id"),
        UniqueConstraint("case_id", "version", name="uq_reg_filing_version"),
        UniqueConstraint("case_id", "reference", name="uq_reg_filing_reference"),
    )
    case_id: Mapped[uuid.UUID]
    version: Mapped[int]
    reference: Mapped[str] = mapped_column(String(150))
    filed_on: Mapped[date] = mapped_column(Date)
    confirmed_by: Mapped[str] = mapped_column(String(160))
    reason: Mapped[str | None] = mapped_column(String(500))
    supersedes_id: Mapped[uuid.UUID | None]
    declaration_document_id: Mapped[uuid.UUID]
    receipt_document_id: Mapped[uuid.UUID]
    amounts: Mapped[list[dict[str, object]]] = mapped_column(JSON)


class RegulatoryFolderName(UUIDPrimaryKeyMixin, TenantEntityMixin, Base):
    __tablename__ = "regulatory_folder_names"
    __table_args__ = (
        UniqueConstraint("tenant_id", "path", name="uq_reg_folder_name_path"),
    )
    path: Mapped[str] = mapped_column(String(2100))
    name: Mapped[str] = mapped_column(String(160))
