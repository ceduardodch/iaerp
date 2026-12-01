"""Durable reservations for provider writes preceding a legacy CRM unit of work."""

import uuid

from sqlalchemy import ForeignKey, String, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.masters import TenantEntityMixin


class EmailSendClaim(UUIDPrimaryKeyMixin, TimestampMixin, TenantEntityMixin, Base):
    __tablename__ = "email_send_claims"
    __table_args__ = (UniqueConstraint("tenant_id", "actor_id", "operation", "idempotency_key"),)

    actor_id: Mapped[str] = mapped_column(String(200))
    operation: Mapped[str] = mapped_column(String(100))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    resource_id: Mapped[str | None] = mapped_column(String(200), index=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    mailbox_identity: Mapped[str] = mapped_column(String(200))
    connection_identity: Mapped[str] = mapped_column(String(200))
    provider_reference: Mapped[str] = mapped_column(String(100), unique=True)
    business_completed: Mapped[bool] = mapped_column(default=False, server_default=false())
    message_hash: Mapped[str | None] = mapped_column(String(64))
    message_id: Mapped[str | None] = mapped_column(String(512))
    thread_id: Mapped[str | None] = mapped_column(String(512))


class EmailRoutingPolicy(TimestampMixin, Base):
    """The scheduler's explicit mailbox; disconnect never silently selects another."""

    __tablename__ = "tenant_email_routing"

    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    provider: Mapped[str] = mapped_column(String(20))
