"""Reserve Microsoft CRM and contract sends before the business unit of work.

Revision ID: 74b1d8c90ea2
Revises: f291b730c2de
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "74b1d8c90ea2"  # pragma: allowlist secret -- Alembic revision ID
down_revision: str | None = "f291b730c2de"  # pragma: allowlist secret -- Alembic revision ID
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "email_send_claims",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.String(200), nullable=False),
        sa.Column("operation", sa.String(100), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("resource_id", sa.String(200), nullable=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("mailbox_identity", sa.String(200), nullable=False),
        sa.Column("connection_identity", sa.String(200), nullable=False),
        sa.Column("provider_reference", sa.String(100), nullable=False),
        sa.Column("business_completed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("message_hash", sa.String(64), nullable=True),
        sa.Column("message_id", sa.String(512), nullable=True),
        sa.Column("thread_id", sa.String(512), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "actor_id", "operation", "idempotency_key"),
        sa.UniqueConstraint("provider_reference"),
    )
    op.create_table(
        "tenant_email_routing",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("tenant_id"),
    )
    op.create_index("ix_email_send_claims_tenant_id", "email_send_claims", ["tenant_id"])
    op.create_index("ix_email_send_claims_resource_id", "email_send_claims", ["resource_id"])


def downgrade() -> None:
    op.drop_table("tenant_email_routing")
    op.drop_index("ix_email_send_claims_resource_id", table_name="email_send_claims")
    op.drop_index("ix_email_send_claims_tenant_id", table_name="email_send_claims")
    op.drop_table("email_send_claims")
