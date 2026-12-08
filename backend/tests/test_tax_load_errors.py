"""Diagnóstico de cargas: causa, rollback, reintentos, privacidad y aislamiento."""

import io
import json
import uuid
import zipfile
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.core.auth import AuthContext
from app.db.session import SessionFactory
from app.integrations.sri.protocol import AuthorizationResult
from app.models.platform import IdempotencyRecord
from app.models.tax import FiscalDocument, TaxXmlRecoveryItem, TaxXmlRecoveryJob
from app.services.tax import load_errors
from app.workers import tax_xml_recovery as worker
from tests.test_billing_api import TENANT_A, TENANT_B
from tests.test_billing_api import token_for as scoped_token
from tests.test_tax_bulk import auth, fixture_file, token_for
from tests.test_tax_bulk import stored_objects as stored_objects  # noqa: F401
from tests.test_tax_xml_recovery import (
    FakeSRIClient,
    _authorized_xml,
    _seed_preliminary,
    advance_past_deferred_retry,
)

CANARY = "PRIVATE_XML_TOKEN_" + "8" * 49


def context(tenant_id=TENANT_A):
    return AuthContext(
        actor_id="test",
        actor_type="USER",
        tenant_id=tenant_id,
        roles=frozenset(),
        scopes=frozenset({"tax:read", "tax:write"}),
        token_id="test",
    )


@pytest.mark.parametrize(
    ("exc", "stage", "code", "error_type"),
    [
        (HTTPException(422, "Invalid SRI XML"), "parse", "INVALID_XML", "HTTPException"),
        (
            HTTPException(422, "Invalid embedded SRI receipt"),
            "parse",
            "INVALID_EMBEDDED_XML",
            "HTTPException",
        ),
        (
            HTTPException(422, "XML must use the SRI authorization envelope"),
            "parse",
            "AUTHORIZATION_ENVELOPE_REQUIRED",
            "HTTPException",
        ),
        (
            HTTPException(422, "El comprobante no contiene rubros de retención"),
            "parse",
            "RETENTION_WITHOUT_LINES",
            "HTTPException",
        ),
        (
            HTTPException(422, "Unsupported SRI document: " + CANARY),
            "parse",
            "UNSUPPORTED_DOCUMENT",
            "HTTPException",
        ),
        (HTTPException(422, {"message": CANARY}), "ingest", "LOAD_REJECTED", "HTTPException"),
        (httpx.ReadTimeout(CANARY), "authorization", "SRI_TIMEOUT", "TimeoutError"),
        (httpx.ConnectError(CANARY), "authorization", "CONNECTION_ERROR", "ConnectionError"),
        (
            ValueError("SRI response receiver does not match tenant"),
            "validation",
            "RECEIVER_MISMATCH",
            "ValidationError",
        ),
        (RuntimeError(CANARY), "storage", "STORAGE_ERROR", "RuntimeError"),
    ],
)
def test_cause_catalog_never_copies_external_text(exc, stage, code, error_type, caplog):
    cause = load_errors.classify(exc, stage=stage)
    assert (cause.code, cause.error_type) == (code, error_type)
    load_errors.emit(
        cause=cause,
        source="XML_RECOVERY",
        stage=stage,
        correlation_id=load_errors.correlation_uuid(CANARY),
        tenant_id=TENANT_A,
    )
    assert CANARY not in caplog.text
    payload = json.loads(caplog.records[-1].message)
    uuid.UUID(payload["correlation_id"])
    assert payload["error_code"] == code
    assert str(TENANT_A) not in caplog.text


async def test_manual_ingest_error_survives_rollback_and_can_be_downloaded(
    client, stored_objects, caplog
):
    token = await token_for(client)
    uploaded = await client.post(
        "/api/v1/tax/evidence",
        headers=auth(token, "upload-invalid-xml-0001"),
        files={"file": (CANARY + ".xml", CANARY.encode(), "application/xml")},
    )
    assert uploaded.status_code == 201, uploaded.text
    evidence_id = uploaded.json()["id"]
    correlation = str(uuid.uuid4())
    result = await client.post(
        f"/api/v1/tax/evidence/{evidence_id}/ingest",
        headers={**auth(token, "ingest-invalid-xml-0001"), "X-Correlation-Id": correlation},
    )
    assert result.status_code == 422
    errors = await client.get(
        "/api/v1/tax/load-errors",
        headers=auth(token),
        params={"evidenceId": evidence_id, "download": "true"},
    )
    assert errors.status_code == 200, errors.text
    [item] = errors.json()
    assert item["errorCode"] == "INVALID_XML"
    assert item["evidenceId"] == evidence_id
    assert item["correlationId"] == correlation
    assert item["source"] == "EVIDENCE_INGEST"
    assert errors.headers["Cache-Control"] == "no-store"
    assert 'attachment; filename="iaerp-load-errors.json"' == errors.headers["Content-Disposition"]
    assert CANARY not in errors.text + caplog.text
    async with SessionFactory() as session:
        assert list(await session.scalars(select(FiscalDocument))) == []
        assert (
            list(
                await session.scalars(
                    select(IdempotencyRecord).where(
                        IdempotencyRecord.operation == "tax.evidence.ingest"
                    )
                )
            )
            == []
        )


async def test_errors_require_read_permission_and_never_cross_tenants(client):
    async with SessionFactory() as session, session.begin():
        first = await load_errors.record(
            session,
            context(),
            source="EVIDENCE_INGEST",
            stage="parse",
            cause=load_errors.Cause("INVALID_XML"),
        )
        first_id = first.id
        await load_errors.record(
            session,
            context(TENANT_B),
            source="EVIDENCE_INGEST",
            stage="parse",
            cause=load_errors.Cause("RETENTION_WITHOUT_LINES"),
        )
    writer = await scoped_token(client, "a@iaerp.local", TENANT_A, ["tax:write"])
    assert (await client.get("/api/v1/tax/load-errors", headers=auth(writer))).status_code == 403
    reader = await scoped_token(client, "a@iaerp.local", TENANT_A, ["tax:read"])
    response = await client.get("/api/v1/tax/load-errors", headers=auth(reader))
    assert [r["id"] for r in response.json()] == [str(first_id)]
    assert (
        await client.get("/api/v1/tax/load-errors", headers=auth(reader), params={"limit": 201})
    ).status_code == 422
    assert (
        await client.get("/api/v1/tax/load-errors", headers=auth(reader), params={"offset": -1})
    ).status_code == 422
    naive = await client.get(
        "/api/v1/tax/load-errors", headers=auth(reader), params={"since": "2026-12-08T00:00:00"}
    )
    assert naive.status_code == 422
    future = datetime.now(UTC) + timedelta(days=1)
    assert (
        await client.get(
            "/api/v1/tax/load-errors", headers=auth(reader), params={"since": future.isoformat()}
        )
    ).json() == []
    assert (
        await client.get("/api/v1/tax/load-errors", headers=auth(reader), params={"offset": 1})
    ).json() == []


async def test_foreign_evidence_reference_is_discarded_after_failed_request(client, stored_objects):
    owner = await token_for(client)
    uploaded = await client.post(
        "/api/v1/tax/evidence",
        headers=auth(owner, "upload-reference-0001"),
        files={"file": ("invalid.xml", b"not xml", "application/xml")},
    )
    evidence_id = uploaded.json()["id"]
    other = await scoped_token(client, "b@iaerp.local", TENANT_B, ["tax:read", "tax:write"])
    result = await client.post(
        f"/api/v1/tax/evidence/{evidence_id}/ingest", headers=auth(other, "foreign-reference-0001")
    )
    assert result.status_code == 404
    [error] = (await client.get("/api/v1/tax/load-errors", headers=auth(other))).json()
    assert error["evidenceId"] is None
    assert evidence_id not in json.dumps(error)
    assert (await client.get("/api/v1/tax/load-errors", headers=auth(owner))).json() == []


async def test_bulk_errors_are_per_file_and_replay_does_not_duplicate_them(client, stored_objects):
    token = await token_for(client)
    files = [
        ("files", fixture_file("factura_recibida_iva15.xml")),
        ("files", ("invalid.xml", CANARY.encode(), "application/xml")),
    ]
    for _ in range(2):
        result = await client.post(
            "/api/v1/tax/evidence/bulk",
            headers=auth(token, "bulk-with-error-0001"),
            data={"apply": "true"},
            files=files,
        )
        assert result.status_code == 200, result.text
        assert (result.json()["created"], result.json()["errors"]) == (1, 1)
    [error] = (await client.get("/api/v1/tax/load-errors", headers=auth(token))).json()
    assert error["source"] == "BULK_APPLY"
    assert error["errorCode"] == "INVALID_XML"
    assert error["evidenceId"] is None
    assert list(stored_objects.values()) == [fixture_file("factura_recibida_iva15.xml")[1]]


@pytest.mark.parametrize("empty", [False, True])
async def test_zip_preview_has_precise_cause_without_writing(client, caplog, empty):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w"):
        pass
    payload = buffer.getvalue() if empty else b"invalid zip"
    token = await token_for(client)
    result = await client.post(
        "/api/v1/tax/evidence/bulk",
        headers=auth(token),
        files=[("files", ("empty.zip", payload, "application/zip"))],
    )
    assert result.status_code == 200, result.text
    assert result.json()["errors"] == 1
    assert ("ZIP_WITHOUT_XML" if empty else "INVALID_ZIP") in caplog.text
    assert (await client.get("/api/v1/tax/load-errors", headers=auth(token))).json() == []


async def start_recovery(client):
    period, document, key = await _seed_preliminary()
    token = await token_for(client)
    response = await client.post(
        f"/api/v1/tax/periods/{period}/xml-recovery",
        headers=auth(token, "recovery-diagnostics-0001"),
    )
    assert response.status_code == 201, response.text
    return token, period, document, key, uuid.UUID(response.json()["id"])


@pytest.mark.parametrize(
    "scenario", ["wrong_receiver", "invalid_xml", "unavailable", "not_authorized"]
)
async def test_recovery_keeps_specific_cause_and_filters_by_job(client, caplog, scenario):
    token, period, document, key, job = await start_recovery(client)

    class Client(FakeSRIClient):
        async def check_authorization(self, access_key):
            if scenario in ("unavailable", "not_authorized"):
                return AuthorizationResult(
                    status="NOT_AUTHORIZED" if scenario == "not_authorized" else "AUTHORIZED",
                    messages=[{"message": CANARY}],
                    authorized_xml=None,
                )
            return await super().check_authorization(access_key)

    xml = (
        CANARY.encode()
        if scenario == "invalid_xml"
        else _authorized_xml(key, receiver_ruc="0999999999001")
    )
    await worker.run_recovery_job(job, sri_client=Client(xml))
    errors = await client.get(
        "/api/v1/tax/load-errors",
        headers=auth(token),
        params={"jobId": str(job), "periodId": str(period)},
    )
    [error] = errors.json()
    expected = {
        "wrong_receiver": "RECEIVER_MISMATCH",
        "invalid_xml": "INVALID_XML",
        "unavailable": "SRI_XML_UNAVAILABLE",
        "not_authorized": "SRI_NOT_AUTHORIZED",
    }[scenario]
    assert error["errorCode"] == expected
    assert error["documentId"] == str(document)
    assert error["jobId"] == str(job)
    assert CANARY not in errors.text + caplog.text
    assert (
        await client.get(
            "/api/v1/tax/load-errors", headers=auth(token), params={"jobId": str(uuid.uuid4())}
        )
    ).json() == []


async def test_timeout_exhausts_only_its_item_after_delayed_retry(client, monkeypatch, caplog):
    token, period, document, key, job = await start_recovery(client)

    class Client(FakeSRIClient):
        async def check_authorization(self, access_key):
            raise httpx.ReadTimeout(CANARY)

    async def no_sleep(_):
        pass

    monkeypatch.setattr(worker.asyncio, "sleep", no_sleep)
    await worker.run_recovery_job(job, sri_client=Client(b""))
    advance_past_deferred_retry(monkeypatch)
    await worker.run_recovery_job(job, sri_client=Client(b""))
    errors = (
        await client.get("/api/v1/tax/load-errors", headers=auth(token), params={"jobId": str(job)})
    ).json()
    assert len(errors) == 6
    assert {r["attempt"] for r in errors} == {1, 2, 3, 4, 5, 6}
    assert {r["errorCode"] for r in errors} == {"SRI_TIMEOUT"}
    async with SessionFactory() as session:
        item = await session.scalar(
            select(TaxXmlRecoveryItem).where(TaxXmlRecoveryItem.job_id == job)
        )
        assert item.status == "FAILED" and item.failure_reason == "SRI_TIMEOUT"
    assert CANARY not in json.dumps(errors) + caplog.text


async def test_failed_diagnostic_does_not_change_worker_failure_state(client, monkeypatch, caplog):
    token, period, document, key, job = await start_recovery(client)

    async def broken_record(*args, **kwargs):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(load_errors, "record", broken_record)
    await worker.run_recovery_job(job, sri_client=FakeSRIClient(b"invalid xml"))
    async with SessionFactory() as session:
        item = await session.scalar(
            select(TaxXmlRecoveryItem).where(TaxXmlRecoveryItem.job_id == job)
        )
        saved = await session.get(TaxXmlRecoveryJob, job)
        assert item.status == "FAILED"
        assert saved.failed_count == 1
        assert saved.status == "COMPLETED"
    assert "INVALID_XML" in caplog.text
    assert CANARY not in caplog.text


async def test_failed_diagnostic_never_masks_manual_error(
    client, stored_objects, monkeypatch, caplog
):
    token = await token_for(client)
    uploaded = await client.post(
        "/api/v1/tax/evidence",
        headers=auth(token, "upload-fallback-0001"),
        files={"file": ("invalid.xml", b"not xml", "application/xml")},
    )

    async def broken_record(*args, **kwargs):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(load_errors, "record", broken_record)
    result = await client.post(
        f"/api/v1/tax/evidence/{uploaded.json()['id']}/ingest",
        headers=auth(token, "ingest-fallback-0001"),
    )
    assert result.status_code == 422
    assert "INVALID_XML" in caplog.text
    assert CANARY not in caplog.text


async def test_worker_storage_failure_is_logged_without_confirming_document(
    client, stored_objects, monkeypatch, caplog
):
    token, period, document, key, job = await start_recovery(client)

    async def fail_upload(**kwargs):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(worker.evidence.storage, "upload_private_object", fail_upload)
    with pytest.raises(RuntimeError):
        await worker.run_recovery_job(job, sri_client=FakeSRIClient(_authorized_xml(key)))
    [error] = (await client.get("/api/v1/tax/load-errors", headers=auth(token))).json()
    assert (error["errorCode"], error["stage"], error["errorType"]) == (
        "STORAGE_ERROR",
        "storage",
        "RuntimeError",
    )
    async with SessionFactory() as session:
        saved = await session.get(FiscalDocument, document)
        assert saved.is_preliminary
    assert CANARY not in caplog.text


@pytest.mark.parametrize("http_error", [False, True])
async def test_technical_parser_error_is_retried_instead_of_rejecting_xml(
    client,
    monkeypatch,
    caplog,
    http_error,
):
    token, period, document, key, job = await start_recovery(client)
    original = HTTPException(503, CANARY) if http_error else RuntimeError(CANARY)

    def broken_parser(_xml):
        raise original

    monkeypatch.setattr(worker, "parse_authorized_document", broken_parser)
    with pytest.raises(type(original)) as raised:
        await worker.run_recovery_job(job, sri_client=FakeSRIClient(_authorized_xml(key)))
    assert raised.value is original
    async with SessionFactory() as session:
        item = await session.scalar(
            select(TaxXmlRecoveryItem).where(TaxXmlRecoveryItem.job_id == job)
        )
        saved = await session.get(TaxXmlRecoveryJob, job)
        assert item.status == "PENDING"
        assert saved.failed_count == 0
        assert saved.processed_count == 0
    [error] = (await client.get("/api/v1/tax/load-errors", headers=auth(token))).json()
    assert error["errorCode"] == ("HTTP_ERROR" if http_error else "PARSE_ERROR")
    assert CANARY not in json.dumps(error) + caplog.text


async def test_diagnostic_connection_failure_keeps_timeout_cause_and_finishes_item(
    client,
    monkeypatch,
    caplog,
):
    token, period, document, key, job = await start_recovery(client)
    original = httpx.ReadTimeout(CANARY)

    class Client(FakeSRIClient):
        async def check_authorization(self, access_key):
            raise original

    def unavailable_diagnostics():
        raise RuntimeError("DIAGNOSTIC_SECRET")

    async def no_sleep(_):
        pass

    monkeypatch.setattr(load_errors, "SessionFactory", unavailable_diagnostics)
    monkeypatch.setattr(worker.asyncio, "sleep", no_sleep)
    await worker.run_recovery_job(job, sri_client=Client(b""))
    advance_past_deferred_retry(monkeypatch)
    await worker.run_recovery_job(job, sri_client=Client(b""))
    assert "SRI_TIMEOUT" in caplog.text
    assert CANARY not in caplog.text
    assert "DIAGNOSTIC_SECRET" not in caplog.text
    async with SessionFactory() as session:
        item = await session.scalar(
            select(TaxXmlRecoveryItem).where(TaxXmlRecoveryItem.job_id == job)
        )
        assert item.status == "FAILED" and item.failure_reason == "SRI_TIMEOUT"


async def test_rollback_failure_preserves_original_load_exception(caplog):
    class Session:
        async def rollback(self):
            raise RuntimeError("ROLLBACK_SECRET")

    original = ValueError(CANARY)
    with pytest.raises(ValueError) as raised:
        async with load_errors.capture_errors(
            Session(),
            context(),
            source="EVIDENCE_INGEST",
            stage="ingest",
        ):
            raise original
    assert raised.value is original
    assert "INGEST_ERROR" in caplog.text
    assert "ROLLBACK_SECRET" not in caplog.text
    assert CANARY not in caplog.text
