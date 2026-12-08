"""Integración de TXT confirmados, outbox y recuperación de XML en Tributario."""

import pytest
from sqlalchemy import func, select

from app.db.session import SessionFactory
from app.models.platform import OutboxEvent
from app.models.tax import FiscalDocument, TaxPeriod, TaxXmlRecoveryItem, TaxXmlRecoveryJob
from app.services.tax.xml_recovery import RECOVERY_REQUESTED_EVENT
from app.workers.tax_xml_recovery import run_recovery_job
from tests.test_tax_bulk import auth, post_bulk, token_for
from tests.test_tax_bulk import stored_objects as stored_objects  # noqa: F401
from tests.test_tax_received_reports import _upload
from tests.test_tax_xml_recovery import (
    ISSUER_RUC,
    FakeSRIClient,
    _authorized_xml,
    _seed_preliminary,
    _valid_key,
    _valid_key_for_sequence,
)

RUC = "1799999999001"


def _listing(key: str, *, date: str = "11/11/2025") -> bytes:
    return (
        "RUC_EMISOR\tRAZON_SOCIAL_EMISOR\tTIPO_COMPROBANTE\tSERIE_COMPROBANTE\t"
        "CLAVE_ACCESO\tFECHA_EMISION\tIDENTIFICACION_RECEPTOR\tVALOR_SIN_IMPUESTOS\t"
        "IVA\tIMPORTE_TOTAL\n"
        f"{ISSUER_RUC}\tPROVEEDOR DEMO\tFactura\t001-002-{key[30:39]}\t{key}\t"
        f"{date}\t{RUC}\t10.00\t1.50\t11.50\n"
    ).encode()


@pytest.mark.parametrize("bulk", [True, False])
async def test_confirmed_listing_queues_its_rows_once_and_worker_completes_xml(
    client, stored_objects, bulk
):
    # Un pendiente previo en el mismo mes no pertenece a la nueva importación.
    period_id, prior_document_id, _ = await _seed_preliminary(tenant_ruc=RUC)
    key = _valid_key_for_sequence(9877)
    listing = _listing(key)
    # El segundo comprobante tiene una clave válida, pero de una fecha distinta a su fila.
    inconsistent_key = _valid_key_for_sequence(9878)
    listing += _listing(inconsistent_key, date="12/11/2025").splitlines(keepends=True)[1]
    token = await token_for(client)

    if bulk:
        files = [("files", ("recibidos.txt", listing, "text/plain"))]
        url = "/api/v1/tax/evidence/bulk"
        await client.post(url, headers=auth(token), files=files)
        kwargs = {"files": files, "data": {"apply": "true"}}
    else:
        evidence = await _upload(client, token, "recibidos.txt", listing)
        url = f"/api/v1/tax/evidence/{evidence}/ingest"
        kwargs = {}
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count(TaxXmlRecoveryJob.id))) == 0

    for _ in range(2):
        response = await client.post(url, headers=auth(token, "listing-xml-idempotent"), **kwargs)
        assert response.status_code == 200, response.text
        assert any("solicitó al SRI" in note for note in response.json()["notes"])

    async with SessionFactory() as session:
        [job] = (await session.scalars(select(TaxXmlRecoveryJob))).all()
        assert (job.tax_period_id, job.total_count, job.status) == (period_id, 1, "QUEUED")
        [event] = (
            await session.scalars(
                select(OutboxEvent).where(OutboxEvent.event_type == RECOVERY_REQUESTED_EVENT)
            )
        ).all()
        assert event.aggregate_id == str(job.id)
        queued_id = await session.scalar(select(TaxXmlRecoveryItem.fiscal_document_id))
        assert queued_id != prior_document_id
        queued = await session.get(FiscalDocument, queued_id)
        assert queued.access_key == key
    sri = FakeSRIClient(_authorized_xml(key, receiver_ruc=RUC))
    await run_recovery_job(job.id, sri_client=sri)
    async with SessionFactory() as session:
        job = await session.get(TaxXmlRecoveryJob, job.id)
        assert (job.status, job.recovered_count, sri.calls) == ("COMPLETED", 1, 1)
        assert not (await session.get(FiscalDocument, queued_id)).is_preliminary
        assert (await session.get(FiscalDocument, prior_document_id)).is_preliminary


async def test_xml_in_same_batch_supplies_detail_without_enqueuing(client, stored_objects):
    token = await token_for(client)
    key = _valid_key()
    result = await post_bulk(
        client,
        token,
        [],
        apply=True,
        extra_files=[
            ("listado.txt", _listing(key), "text/plain"),
            ("detalle.xml", _authorized_xml(key, receiver_ruc=RUC), "application/xml"),
        ],
    )
    assert result["errors"] == 0
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count(TaxXmlRecoveryJob.id))) == 0
        [doc] = (await session.scalars(select(FiscalDocument))).all()
        assert doc.access_key == key and not doc.is_preliminary


async def test_declared_month_listing_never_triggers_xml_recovery(client, stored_objects):
    period_id, _, _ = await _seed_preliminary(tenant_ruc=RUC)
    async with SessionFactory() as session, session.begin():
        period = await session.get(TaxPeriod, period_id)
        period.status = "DECLARADO"
    token = await token_for(client)
    await post_bulk(
        client,
        token,
        [],
        apply=True,
        extra_files=[
            ("listado.txt", _listing(_valid_key_for_sequence(1111)), "text/plain"),
        ],
    )
    async with SessionFactory() as session:
        assert await session.scalar(select(func.count(TaxXmlRecoveryJob.id))) == 0
        assert (await session.get(TaxPeriod, period_id)).status == "DECLARADO"
