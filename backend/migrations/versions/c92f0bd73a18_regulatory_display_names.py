"""Nombres visibles de carpetas y archivos de expedientes."""

import sqlalchemy as sa
from alembic import op

revision = "c92f0bd73a18"  # pragma: allowlist secret -- Alembic revision ID
down_revision = "b231c38d44fa"  # pragma: allowlist secret -- Alembic revision ID
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("regulatory_cases", "regulatory_documents"):
        op.add_column(table, sa.Column("display_name", sa.String(160), nullable=True))
    op.create_table(
        "regulatory_folder_names",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("path", sa.String(2100), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "path", name="uq_reg_folder_name_path"),
    )
    op.create_index(
        "ix_regulatory_folder_names_tenant_id", "regulatory_folder_names", ["tenant_id"]
    )


def downgrade() -> None:
    op.drop_table("regulatory_folder_names")
    for table in ("regulatory_cases", "regulatory_documents"):
        op.drop_column(table, "display_name")
