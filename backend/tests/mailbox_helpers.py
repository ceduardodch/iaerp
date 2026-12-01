"""Explicit synthetic mailbox metadata for tests replacing only provider transport."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crm import GmailIntegration
from app.services.fiscal_settings import encrypt_secret


async def seed_google_mailbox(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    email: str = "sender@example.com",
) -> GmailIntegration:
    """The caller owns the transaction; no OAuth or external request is made."""
    mailbox = GmailIntegration(
        tenant_id=tenant_id,
        user_id=user_id,
        email=email,
        access_token_encrypted=encrypt_secret("synthetic-google-access"),
        refresh_token_encrypted=encrypt_secret("synthetic-google-refresh"),
        token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        scopes_granted=[
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.readonly",
        ],
        active=True,
    )
    session.add(mailbox)
    await session.flush()
    return mailbox
