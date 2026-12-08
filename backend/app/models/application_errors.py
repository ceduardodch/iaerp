"""Technical metadata only; no document, payload, exception text or user identity."""

import uuid

from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ApplicationError(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "application_errors"
    __table_args__ = (
        Index("ix_application_errors_tenant_created", "tenant_id", "created_at", "id"),
        UniqueConstraint("tenant_id", "client_event_id"),
    )

    # Null is reserved for technical failures before authentication/system tasks.
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tenants.id"))
    client_event_id: Mapped[uuid.UUID | None]
    source: Mapped[str] = mapped_column(String(16))
    level: Mapped[str] = mapped_column(String(8))
    code: Mapped[str] = mapped_column(String(64))
    error_type: Mapped[str] = mapped_column(String(40))
    correlation_id: Mapped[uuid.UUID]
    request_method: Mapped[str | None] = mapped_column(String(8))
    route: Mapped[str | None] = mapped_column(String(240))
    status_code: Mapped[int | None] = mapped_column(Integer)
    attempts: Mapped[int | None] = mapped_column(Integer)
