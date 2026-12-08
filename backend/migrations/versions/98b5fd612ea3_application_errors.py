"""General technical error registry, separated from business/audit payloads."""

import sqlalchemy as sa
from alembic import op

revision = "98b5fd612ea3"  # pragma: allowlist secret -- Alembic revision ID
down_revision = "ca82147b0f92"  # pragma: allowlist secret -- Alembic revision ID
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "application_errors",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("client_event_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("level", sa.String(8), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("error_type", sa.String(40), nullable=False),
        sa.Column("correlation_id", sa.Uuid(), nullable=False),
        sa.Column("request_method", sa.String(8), nullable=True),
        sa.Column("route", sa.String(240), nullable=True),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "client_event_id"),
    )
    op.create_index(
        "ix_application_errors_tenant_created",
        "application_errors",
        ["tenant_id", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_table("application_errors")
