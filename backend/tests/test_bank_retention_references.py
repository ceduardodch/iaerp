"""Synthetic legacy number/auth identity and bank replacement regressions."""

import hashlib
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.db.session import SessionFactory
from app.models.billing import SalesDocument
from app.models.payables import BankStatementImport, BankTransactionAllocation
from app.models.platform import AuditEvent, OutboxEvent
from app.models.receivables import Movement, Receivable
from app.models.tax import FiscalDocument, TaxEvidence
from app.schemas.receivables import PaymentInput
from app.services import receivables, storage
from app.services.tax.receivable_retentions import REFERENCE_RECOGNIZED, sync_tenant_retentions
from app.services.tax.sri_xml import parse_authorized_document
from tests.conftest import TENANT_A, TENANT_B
from tests.test_bank_statement_import import _row, _statement
from tests.test_billing_api import auth, token_for
from tests.test_receivables_payment_service import _context
from tests.test_tax_receivable_retention_sync import setup_invoice, xml_for

AUTH = "7" * 49
NUMBER = "001-001-000000099"


@pytest.fixture
def xml_store(monkeypatch):
    payloads = {}

    async def download(*, object_key, **kwargs):
        return payloads[object_key]

    monkeypatch.setattr(storage, "download_artifact", download)
    return payloads


def retention_xml(issuer, support, *, authorization=AUTH, sequential="000000099"):
    payload = xml_for(issuer, support, authorization=authorization).decode()
    begin, _ = payload.split("<impuestos>", 1)
    _, end = payload.split("</impuestos>", 1)
    taxes = "".join(
        f"<impuesto><codigo>{kind}</codigo><codigoRetencion>{code}</codigoRetencion>"
        "<baseImponible>1836.00</baseImponible><porcentajeRetener>3</porcentajeRetener>"
        f"<valorRetenido>{amount}</valorRetenido><codDocSustento>01</codDocSustento>"
        f"<numDocSustento>{support}</numDocSustento></impuesto>"
        for kind, code, amount in [("1", "3440", "55.08"), ("2", "3", "275.40")]
    )
    return (
        (begin + "<impuestos>" + taxes + "</impuestos>" + end)
        .replace("<secuencial>000000099</secuencial>", f"<secuencial>{sequential}</secuencial>")
        .encode()
    )


async def stored_xml(session, xml_store, payload, tenant=TENANT_A):
    parsed = parse_authorized_document(payload)
    key = f"synthetic/{uuid.uuid4()}.xml"
    xml_store[key] = payload
    evidence = TaxEvidence(
        tenant_id=tenant,
        filename="synthetic-retention.xml",
        file_type="XML",
        object_key=key,
        sha256=hashlib.sha256(payload).hexdigest(),
        size_bytes=len(payload),
        origin="MANUAL",
        uploaded_at=datetime.now(UTC),
    )
    session.add(evidence)
    await session.flush()
    document = FiscalDocument(
        tenant_id=tenant,
        direction="RECIBIDO",
        doc_type="RETENCION",
        access_key=parsed.access_key,
        authorization_number=parsed.authorization_number,
        issue_date=parsed.issue_date,
        counterparty_identification=parsed.issuer_identification,
        establishment_code=parsed.establishment_code,
        emission_point_code=parsed.emission_point_code,
        sequential=parsed.sequential,
        is_preliminary=False,
        evidence_id=evidence.id,
    )
    session.add(document)
    await session.flush()
    return document


async def legacy_debt(
    session, *, reference=NUMBER, total="2111.40", cash="1780.92", tenant=TENANT_A
):
    debt, party, support = await setup_invoice(session, tenant=tenant, total=total)
    invoice = await session.get(SalesDocument, debt.sales_document_id)
    invoice.issue_date = date(2026, 11, 1)
    context = _context(tenant_id=tenant)
    if Decimal(cash):
        await receivables.record_payment(
            session,
            context,
            debt.id,
            PaymentInput(cash_amount=Decimal(cash), payment_date=date(2026, 11, 30)),
            correlation_id="synthetic-manual",
            idempotency_key="synthetic-manual-cash",
        )
    await receivables.record_payment(
        session,
        context,
        debt.id,
        PaymentInput(
            cash_amount=Decimal("0"),
            payment_date=date(2026, 11, 5),
            retentions=[
                {
                    "kind": "RETENTION_RENTA",
                    "amount": "55.08",
                    "reason": "Retención renta manual",
                    "document_reference": reference,
                },
                {
                    "kind": "RETENTION_IVA",
                    "amount": "275.40",
                    "reason": "Retención IVA manual",
                    "document_reference": reference,
                },
            ],
        ),
        correlation_id="synthetic-manual",
        idempotency_key="synthetic-manual-retention",
    )
    return debt, party, support


async def sync(session, tenant=TENANT_A):
    return await sync_tenant_retentions(
        session,
        _context(tenant_id=tenant),
        correlation_id="synthetic-sync",
        idempotency_key="synthetic-sync-stable",
    )


async def snapshots(session, debt_id):
    movements = list(
        await session.scalars(select(Movement).where(Movement.receivable_id == debt_id))
    )
    audits = list(
        await session.scalars(select(AuditEvent).where(AuditEvent.action == REFERENCE_RECOGNIZED))
    )
    return movements, audits


async def post_statement(client, token, content, *, apply=False, key="bank-alias-application-0001"):
    return await client.post(
        "/api/v1/finance/bank-statements",
        headers=auth(token, key if apply else None),
        data={"period": "2026-11", "apply": str(apply).lower()},
        files={"file": ("synthetic.txt", content, "text/plain")},
    )


@pytest.mark.parametrize("reference", [NUMBER, NUMBER.replace("-", "")])
async def test_real_amount_bank_replacement_recognizes_exact_xml_alias_and_preserves_history(
    client, xml_store, reference
):
    async with SessionFactory() as session, session.begin():
        debt, party, support = await legacy_debt(session, reference=reference)
        document = await stored_xml(
            session, xml_store, retention_xml(party.identification_number, support)
        )
        originals = {
            row.id: row.support_reference for row in (await snapshots(session, debt.id))[0]
        }
    token = await token_for(
        client, "a@iaerp.local", TENANT_A, ["receivables:write", "payables:write"]
    )
    content = _statement(
        _row(
            occurred_at="11/14/2026 13:32:00.000",
            reference="SYNTHETIC-NOV",
            description="TRANSFERENCIA",
            sign="+",
            amount="1780.92",
        )
    )
    preview = await post_statement(client, token, content)
    assert preview.status_code == 200, preview.text
    assert preview.json()["matchedCount"] == 1
    assert preview.json()["matches"][0]["retentionTotal"] == "330.48"
    async with SessionFactory() as session:
        rows, proofs = await snapshots(session, debt.id)
        assert {row.id: row.support_reference for row in rows} == originals
        assert proofs == []
        assert list(await session.scalars(select(BankStatementImport))) == []
    applied = await post_statement(client, token, content, apply=True)
    assert applied.status_code == 200, applied.text
    assert applied.json()["matchedCount"] == 1
    replay = await post_statement(client, token, content, apply=True)
    assert replay.json() == applied.json()
    repeated = await post_statement(
        client, token, content, apply=True, key="bank-alias-application-newkey"
    )
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["alreadyImportedCount"] == 1
    async with SessionFactory() as session:
        rows, proofs = await snapshots(session, debt.id)
        assert len(rows) == 5  # original cash+2retentions, reversal and bank cash
        assert len([row for row in rows if row.movement_type == "RETENTION"]) == 2
        assert all(
            row.support_reference == originals[row.id] for row in rows if row.id in originals
        )
        assert len(proofs) == 1 and proofs[0].details["fiscal_document_id"] == str(document.id)
        assert set(proofs[0].details["movement_ids"]) == {
            str(row.id) for row in rows if row.movement_type == "RETENTION"
        }
        entity = await session.get(Receivable, debt.id)
        assert (
            await receivables.compute_receivable_balance(
                session, tenant_id=TENANT_A, receivable=entity
            )
            == 0
        )


async def test_unresolved_retention_preflight_preserves_conflict_and_registers_other_match(
    client, xml_store
):
    async with SessionFactory() as session, session.begin():
        debt, party, support = await legacy_debt(session, reference="1" * 49)
        await stored_xml(session, xml_store, retention_xml(party.identification_number, support))
        healthy, _, _ = await setup_invoice(session, total="25.00", suffix="healthy")
        (await session.get(SalesDocument, healthy.sales_document_id)).issue_date = date(2026, 11, 1)
        before_audits = len(list(await session.scalars(select(AuditEvent))))
        before_outbox = len(list(await session.scalars(select(OutboxEvent))))
    token = await token_for(
        client, "a@iaerp.local", TENANT_A, ["receivables:write", "payables:write"]
    )
    content = _statement(
        *[
            _row(
                occurred_at="11/14/2026 13:32:00.000",
                reference=reference,
                description="TRANSFERENCIA",
                sign="+",
                amount=amount,
            )
            for reference, amount in [
                ("SYNTHETIC-CONFLICT", "1780.92"),
                ("SYNTHETIC-HEALTHY", "25.00"),
            ]
        ]
    )
    preview = await post_statement(client, token, content)
    assert preview.status_code == 200, preview.text
    assert preview.json()["matchedCount"] == 1
    assert "retenciones" in preview.json()["creditReviews"][0]["detail"]
    async with SessionFactory() as session:
        assert len(list(await session.scalars(select(AuditEvent)))) == before_audits
        assert len(list(await session.scalars(select(OutboxEvent)))) == before_outbox
    applied = await post_statement(client, token, content, apply=True)
    assert applied.status_code == 200, applied.text
    assert applied.json()["matchedCount"] == 1
    assert applied.json()["matches"][0]["receivableId"] == str(healthy.id)
    assert applied.json()["creditReviews"][0]["status"] == "NO_EXACT_MATCH"
    assert applied.json()["manualCorrections"] == []
    async with SessionFactory() as session:
        rows, proofs = await snapshots(session, debt.id)
        assert len(rows) == 3 and proofs == []
        assert not any(row.movement_type == "REVERSAL" for row in rows)
        allocations = list(await session.scalars(select(BankTransactionAllocation)))
        assert len(allocations) == 1
        assert allocations[0].receivable_id == healthy.id


@pytest.mark.parametrize(
    "fault",
    ["amount", "subset", "duplicate", "code", "reversed", "two_authorizations", "canonical"],
)
async def test_alias_requires_complete_exact_unique_unreversed_group(xml_store, fault):
    async with SessionFactory() as session, session.begin():
        debt, party, support = await legacy_debt(session, total="4000", cash="0")
        await stored_xml(session, xml_store, retention_xml(party.identification_number, support))
        rows, _ = await snapshots(session, debt.id)
        first, second = rows
        if fault == "amount":
            first.amount += Decimal("0.01")
        elif fault == "subset":
            await session.delete(first)
        elif fault == "duplicate":
            session.add(
                Movement(
                    tenant_id=TENANT_A,
                    receivable_id=debt.id,
                    installment_id=first.installment_id,
                    movement_type="RETENTION",
                    amount=first.amount,
                    support_reference=first.support_reference + " duplicate",
                    actor_id="synthetic",
                )
            )
        elif fault == "code":
            first.support_reference = f"{NUMBER} | RETENTION_RENTA: Código SRI 999"
        elif fault == "reversed":
            await receivables.reverse_movement(
                session,
                _context(tenant_id=TENANT_A),
                receivable_id=debt.id,
                movement_id=first.id,
                reason="synthetic reversal",
                correlation_id="reverse",
                idempotency_key="synthetic-reversal",
            )
        elif fault == "two_authorizations":
            await stored_xml(
                session,
                xml_store,
                retention_xml(party.identification_number, support, authorization="8" * 49),
            )
        else:
            first.support_reference = f"{AUTH} | RETENTION_RENTA: Código SRI 3440"
        await session.flush()
        before = len((await snapshots(session, debt.id))[0])
        result = await sync(session)
        assert result.applied == 0 and result.pending >= 1
        assert "RETENTION_EXISTING_CONFLICT" in result.notes
        assert len((await snapshots(session, debt.id))[0]) == before
        assert (await snapshots(session, debt.id))[1] == []


async def test_alias_proof_prevents_canonical_manual_double_application_with_open_balance(
    xml_store,
):
    async with SessionFactory() as session, session.begin():
        debt, party, support = await legacy_debt(session, total="4000", cash="0")
        await stored_xml(session, xml_store, retention_xml(party.identification_number, support))
        result = await sync(session)
        assert result.omitted == 1 and result.applied == 0
        with pytest.raises(HTTPException) as error:
            await receivables.record_payment(
                session,
                _context(tenant_id=TENANT_A),
                debt.id,
                PaymentInput(
                    cash_amount=0,
                    payment_date=date(2026, 11, 5),
                    retentions=[
                        {
                            "kind": "RETENTION_RENTA",
                            "amount": "55.08",
                            "reason": "Código SRI 3440",
                            "document_reference": AUTH,
                        }
                    ],
                ),
                correlation_id="manual",
                idempotency_key="canonical-duplicate",
            )
        assert error.value.status_code == 422
        assert "ya está aplicada" in error.value.detail
        assert len((await snapshots(session, debt.id))[0]) == 2
        again = await sync(session)
        assert again.omitted == 1
        assert len((await snapshots(session, debt.id))[1]) == 1


async def test_distinct_documents_with_same_amount_are_not_deduplicated(xml_store):
    async with SessionFactory() as session, session.begin():
        debt, party, support = await legacy_debt(session, total="1000", cash="0")
        await stored_xml(session, xml_store, retention_xml(party.identification_number, support))
        await stored_xml(
            session,
            xml_store,
            retention_xml(
                party.identification_number, support, authorization="8" * 49, sequential="000000100"
            ),
        )
        result = await sync(session)
        assert result.omitted == 1 and result.applied == 1 and result.pending == 0
        assert await receivables.compute_receivable_balance(
            session, tenant_id=TENANT_A, receivable=debt
        ) == Decimal("339.04")
        assert len((await snapshots(session, debt.id))[0]) == 4


async def test_another_tenant_alias_and_audit_cannot_suppress_a_retention(xml_store):
    async with SessionFactory() as session, session.begin():
        other, _, _ = await legacy_debt(session, total="4000", cash="0", tenant=TENANT_B)
        debt, party, support = await setup_invoice(session, total="1000")
        await stored_xml(session, xml_store, retention_xml(party.identification_number, support))
        result = await sync(session)
        assert result.applied == 1 and result.omitted == 0
        assert len((await snapshots(session, other.id))[0]) == 2
        assert len((await snapshots(session, debt.id))[0]) == 2


async def test_audit_binding_is_account_scoped_and_does_not_resurrect_reversed_alias(xml_store):
    async with SessionFactory() as session, session.begin():
        debt, party, support = await legacy_debt(session, total="4000", cash="0")
        await stored_xml(session, xml_store, retention_xml(party.identification_number, support))
        assert (await sync(session)).omitted == 1
        original_rows, _ = await snapshots(session, debt.id)
        other, _, _ = await setup_invoice(session, total="1000", suffix="other-account")
        assert (
            await receivables._active_retention_movements(
                session, tenant_id=TENANT_A, receivable_id=other.id, authorization_number=AUTH
            )
            == []
        )
        assert (
            await receivables._active_retention_movements(
                session, tenant_id=TENANT_B, receivable_id=debt.id, authorization_number=AUTH
            )
            == []
        )
        await receivables.reverse_movement(
            session,
            _context(tenant_id=TENANT_A),
            receivable_id=debt.id,
            movement_id=original_rows[0].id,
            reason="synthetic original correction",
            correlation_id="synthetic-reversed-alias",
            idempotency_key="reverse-recognized-alias",
        )
        result = await sync(session)
        assert result.pending == 1 and result.applied == 0
        active = await receivables._active_retention_movements(
            session, tenant_id=TENANT_A, receivable_id=debt.id, authorization_number=AUTH
        )
        assert len(active) == 1 and active[0].id == original_rows[1].id
        assert len((await snapshots(session, debt.id))[0]) == 3
