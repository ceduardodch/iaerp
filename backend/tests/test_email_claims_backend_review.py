"""Independent platform review: reclaim before POST and one atomic provider owner."""

import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.db.session import SessionFactory
from app.models.email import EmailSendClaim
from app.services import crm_integrations, email_claims, microsoft_mail
from tests.test_microsoft_mail import context, seed_mailbox


async def test_two_reserved_owners_share_one_atomic_provider_post(monkeypatch):
    async with SessionFactory() as session:
        await seed_mailbox(session)
        await session.commit()
        first = await email_claims.reserve(
            session,
            context(),
            operation="qa.backend.atomic_send",
            idempotency_key="backend-review-atomic-post-0001",
            request_payload={"synthetic": True},
        )
    # A second request can reclaim before the first reaches its atomic POST claim.
    async with SessionFactory() as session:
        second = await email_claims.reserve(
            session,
            context(),
            operation="qa.backend.atomic_send",
            idempotency_key="backend-review-atomic-post-0001",
            request_payload={"synthetic": True},
        )
    assert first.id == second.id and first.owns_send and second.owns_send
    started, release = asyncio.Event(), asyncio.Event()
    posts = []
    lookups = []

    async def provider_send(*args, **kwargs):
        posts.append(kwargs["provider_reference"])
        started.set()
        await release.wait()
        return crm_integrations.GoogleSentMessage("ms:review:immutable", "ms:review:conversation")

    async def lookup(*args, **kwargs):
        lookups.append(args[-1])
        return None

    monkeypatch.setattr(crm_integrations, "send_email_with_thread", provider_send)
    monkeypatch.setattr(microsoft_mail, "sent_for_reference", lookup)

    async def owner_send():
        async with SessionFactory() as session:
            receipt = await email_claims.send(
                session,
                context(),
                first,
                recipient="recipient@example.test",
                subject="Synthetic",
                message="Concurrent send",
            )
            await session.commit()
            return receipt

    first_task = asyncio.create_task(owner_send())
    try:
        await asyncio.wait_for(started.wait(), timeout=3)
        async with SessionFactory() as session:
            with pytest.raises(HTTPException) as exc:
                await asyncio.wait_for(
                    email_claims.send(
                        session,
                        context(),
                        second,
                        recipient="recipient@example.test",
                        subject="Synthetic",
                        message="Concurrent send",
                    ),
                    timeout=3,
                )
            assert exc.value.status_code == 409 and exc.value.detail == "email_send_pending"
        assert len(posts) == len(lookups) == 1
    finally:
        release.set()
        receipt = await asyncio.wait_for(first_task, timeout=3)
    assert receipt.message_id == "ms:review:immutable"
    async with SessionFactory() as session:
        row = await session.scalar(select(EmailSendClaim))
        assert row.message_id == receipt.message_id and row.business_completed


async def test_pre_send_business_failure_can_reclaim_without_permanent_pending(monkeypatch):
    async with SessionFactory() as session:
        await seed_mailbox(session)
        await session.commit()
        first = await email_claims.reserve(
            session,
            context(),
            operation="qa.backend.pre_send_failure",
            idempotency_key="backend-review-reclaim-before-send-0001",
            request_payload={"version_id": "synthetic-version"},
        )
        # Simulate MinIO download failing before email_claims.send enters.
        await session.rollback()
    async with SessionFactory() as session:
        reclaimed = await email_claims.reserve(
            session,
            context(),
            operation="qa.backend.pre_send_failure",
            idempotency_key="backend-review-reclaim-before-send-0001",
            request_payload={"version_id": "synthetic-version"},
        )
    assert first.id == reclaimed.id and reclaimed.owns_send
    calls = []

    async def provider_send(*args, **kwargs):
        calls.append(kwargs)
        return crm_integrations.GoogleSentMessage("ms:review:sent", "ms:review:thread")

    monkeypatch.setattr(crm_integrations, "send_email_with_thread", provider_send)
    async with SessionFactory() as session:
        result = await email_claims.send(
            session,
            context(),
            reclaimed,
            recipient="recipient@example.test",
            subject="Synthetic contract",
            message="Retry after MinIO recovers",
            attachments=[("contract.pdf", "application/pdf", b"%PDF-synthetic")],
        )
        await session.commit()
        assert result.message_id == "ms:review:sent"
    assert len(calls) == 1
