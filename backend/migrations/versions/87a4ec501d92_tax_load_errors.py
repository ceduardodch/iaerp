"""Conservar causas seguras de errores de carga tributaria."""

import sqlalchemy as sa
from alembic import op

revision = "87a4ec501d92"  # pragma: allowlist secret -- Alembic revision ID
down_revision = "74b1d8c90ea2"  # pragma: allowlist secret -- Alembic revision ID
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tax_load_errors",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("source", sa.String(30), nullable=False),
        sa.Column("stage", sa.String(30), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=False),
        sa.Column("message", sa.String(240), nullable=False),
        sa.Column("error_type", sa.String(40), nullable=False),
        sa.Column("correlation_id", sa.Uuid(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("attempt", sa.Integer(), nullable=True),
        sa.Column("evidence_id", sa.Uuid(), nullable=True),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column("period_id", sa.Uuid(), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "evidence_id"], ["tax_evidence.tenant_id", "tax_evidence.id"]
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "document_id"], ["fiscal_documents.tenant_id", "fiscal_documents.id"]
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "period_id"], ["tax_periods.tenant_id", "tax_periods.id"]
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "job_id"], ["tax_xml_recovery_jobs.tenant_id", "tax_xml_recovery_jobs.id"]
        ),
    )
    op.create_index("ix_tax_load_errors_tenant_id", "tax_load_errors", ["tenant_id"])
    op.create_index(
        "ix_tax_load_errors_tenant_created", "tax_load_errors", ["tenant_id", "created_at", "id"]
    )


def downgrade() -> None:
    op.drop_table("tax_load_errors")
