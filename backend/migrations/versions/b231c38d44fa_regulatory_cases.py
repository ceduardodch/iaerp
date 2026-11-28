"""Expedientes regulatorios y presentaciones por empresa."""

import sqlalchemy as sa
from alembic import op

revision = "b231c38d44fa"  # pragma: allowlist secret -- Alembic revision ID
down_revision = "d219c2a57e41"  # pragma: allowlist secret -- Alembic revision ID
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "regulatory_cases",
        sa.Column("tax_period_id", sa.Uuid(), nullable=True),
        sa.Column("authority", sa.String(length=20), nullable=False),
        sa.Column("jurisdiction", sa.String(length=120), nullable=False),
        sa.Column("obligation", sa.String(length=160), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("period_label", sa.String(length=100), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "tax_period_id"],
            ["tax_periods.tenant_id", "tax_periods.id"],
            name="fk_reg_case_tax_period",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_regulatory_cases_tenant_id_tenants")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_regulatory_cases")),
        sa.UniqueConstraint(
            "tenant_id",
            "authority",
            "jurisdiction",
            "obligation",
            "year",
            "period_label",
            name="uq_reg_case_folder",
        ),
        sa.UniqueConstraint("tenant_id", "id", name="uq_reg_case_tenant_id"),
        sa.UniqueConstraint("tenant_id", "tax_period_id", name="uq_reg_case_tax_period"),
    )
    op.create_index(
        op.f("ix_regulatory_cases_tenant_id"), "regulatory_cases", ["tenant_id"], unique=False
    )
    op.create_table(
        "regulatory_documents",
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=24), nullable=False),
        sa.Column("source_ruc", sa.String(length=13), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["regulatory_cases.tenant_id", "regulatory_cases.id"],
            name="fk_reg_doc_case",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "evidence_id"],
            ["tax_evidence.tenant_id", "tax_evidence.id"],
            name="fk_reg_doc_evidence",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_regulatory_documents_tenant_id_tenants")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_regulatory_documents")),
        sa.UniqueConstraint("case_id", "role", "evidence_id", name="uq_reg_doc_role_file"),
        sa.UniqueConstraint("tenant_id", "case_id", "id", name="uq_reg_doc_case_id"),
    )
    op.create_index(
        op.f("ix_regulatory_documents_tenant_id"),
        "regulatory_documents",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "regulatory_filings",
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("reference", sa.String(length=150), nullable=False),
        sa.Column("filed_on", sa.Date(), nullable=False),
        sa.Column("confirmed_by", sa.String(length=160), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("supersedes_id", sa.Uuid(), nullable=True),
        sa.Column("declaration_document_id", sa.Uuid(), nullable=False),
        sa.Column("receipt_document_id", sa.Uuid(), nullable=False),
        sa.Column("amounts", sa.JSON(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "declaration_document_id"],
            [
                "regulatory_documents.tenant_id",
                "regulatory_documents.case_id",
                "regulatory_documents.id",
            ],
            name="fk_reg_filing_declaration",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "receipt_document_id"],
            [
                "regulatory_documents.tenant_id",
                "regulatory_documents.case_id",
                "regulatory_documents.id",
            ],
            name="fk_reg_filing_receipt",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id", "supersedes_id"],
            ["regulatory_filings.tenant_id", "regulatory_filings.case_id", "regulatory_filings.id"],
            name="fk_reg_filing_prior",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "case_id"],
            ["regulatory_cases.tenant_id", "regulatory_cases.id"],
            name="fk_reg_filing_case",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_regulatory_filings_tenant_id_tenants")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_regulatory_filings")),
        sa.UniqueConstraint("case_id", "reference", name="uq_reg_filing_reference"),
        sa.UniqueConstraint("case_id", "version", name="uq_reg_filing_version"),
        sa.UniqueConstraint("tenant_id", "case_id", "id", name="uq_reg_filing_case_id"),
    )
    op.create_index(
        op.f("ix_regulatory_filings_tenant_id"), "regulatory_filings", ["tenant_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_regulatory_filings_tenant_id"), table_name="regulatory_filings")
    op.drop_table("regulatory_filings")
    op.drop_index(op.f("ix_regulatory_documents_tenant_id"), table_name="regulatory_documents")
    op.drop_table("regulatory_documents")
    op.drop_index(op.f("ix_regulatory_cases_tenant_id"), table_name="regulatory_cases")
    op.drop_table("regulatory_cases")
