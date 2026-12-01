"""Add delegated Microsoft 365 mailboxes and room for immutable Graph IDs."""

import sqlalchemy as sa
from alembic import op

revision = "f291b730c2de"  # pragma: allowlist secret -- Alembic revision ID
down_revision = "c92f0bd73a18"  # pragma: allowlist secret -- Alembic revision ID
branch_labels = None
depends_on = None

ID_COLUMNS = (
    ("crm_activities", "source_email_id", 100),
    ("crm_activities", "source_email_thread_id", 100),
    ("commercial_contract_versions", "gmail_message_id", 100),
    ("commercial_contract_versions", "gmail_thread_id", 100),
    ("commercial_contract_versions", "reply_message_id", 100),
    ("invoice_email_dispatches", "provider_message_id", 200),
    ("collection_reminders", "provider_message_id", 200),
)


def upgrade() -> None:
    op.create_table(
        "crm_microsoft_integrations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("microsoft_user_id", sa.String(200), nullable=False),
        sa.Column("directory_tenant_id", sa.String(36), nullable=False),
        sa.Column("access_token_encrypted", sa.Text(), nullable=True),
        sa.Column("refresh_token_encrypted", sa.Text(), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scopes_granted", sa.JSON(), nullable=False),
        sa.Column("sync_enabled", sa.Boolean(), nullable=False),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sync_next_link", sa.Text(), nullable=True),
        sa.Column("sync_window_end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_crm_microsoft_tenant_user"),
    )
    op.create_index(
        "ix_crm_microsoft_integrations_tenant_id", "crm_microsoft_integrations", ["tenant_id"]
    )
    op.create_index(
        "ix_crm_microsoft_integrations_user_id", "crm_microsoft_integrations", ["user_id"]
    )
    for table, column, old_length in ID_COLUMNS:
        op.alter_column(table, column, existing_type=sa.String(old_length), type_=sa.String(512))


def downgrade() -> None:
    # Preserve historical identifiers even when removing the connector: shortening
    # these columns would destroy the trace of already accepted Microsoft sends.
    op.drop_index("ix_crm_microsoft_integrations_user_id", "crm_microsoft_integrations")
    op.drop_index("ix_crm_microsoft_integrations_tenant_id", "crm_microsoft_integrations")
    op.drop_table("crm_microsoft_integrations")
