"""Diagnóstico fiscal: causas seguras, sin conservar contenido del archivo."""

import uuid

from sqlalchemy import ForeignKeyConstraint, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.masters import TenantEntityMixin


class TaxLoadError(UUIDPrimaryKeyMixin, TimestampMixin, TenantEntityMixin, Base):
    __tablename__ = "tax_load_errors"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "evidence_id"],
            ["tax_evidence.tenant_id", "tax_evidence.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["fiscal_documents.tenant_id", "fiscal_documents.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "period_id"],
            ["tax_periods.tenant_id", "tax_periods.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "job_id"],
            ["tax_xml_recovery_jobs.tenant_id", "tax_xml_recovery_jobs.id"],
        ),
        Index("ix_tax_load_errors_tenant_created", "tenant_id", "created_at", "id"),
    )

    source: Mapped[str] = mapped_column(String(30))
    stage: Mapped[str] = mapped_column(String(30))
    error_code: Mapped[str] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(String(240))
    error_type: Mapped[str] = mapped_column(String(40))
    correlation_id: Mapped[uuid.UUID]
    http_status: Mapped[int | None] = mapped_column(Integer)
    attempt: Mapped[int | None] = mapped_column(Integer)
    evidence_id: Mapped[uuid.UUID | None]
    document_id: Mapped[uuid.UUID | None]
    period_id: Mapped[uuid.UUID | None]
    job_id: Mapped[uuid.UUID | None]
