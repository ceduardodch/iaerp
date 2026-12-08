"""Record confirmed recipient mismatches without classifying earlier failures."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "ca82147b0f92"  # pragma: allowlist secret -- Alembic revision ID
down_revision: str | None = "87a4ec501d92"  # pragma: allowlist secret -- Alembic revision ID
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tax_xml_recovery_items", sa.Column("failure_reason", sa.String(32)))
    op.create_index(
        "ix_tax_xml_recovery_items_receiver",
        "tax_xml_recovery_items",
        ["tenant_id", "fiscal_document_id", "failure_reason"],
    )


def downgrade() -> None:
    op.drop_index("ix_tax_xml_recovery_items_receiver", table_name="tax_xml_recovery_items")
    op.drop_column("tax_xml_recovery_items", "failure_reason")
