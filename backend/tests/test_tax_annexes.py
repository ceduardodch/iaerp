"""Flujo ATS desde evidencia fiscal, sin completar datos por suposicion."""

import uuid
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from app.services.tax import annexes as annexes_service
from app.services.tax import evidence as evidence_service
from app.services.tax import ingest as ingest_service
from tests.fixtures.sri_documents import received_by_tenant_a

FIXTURES = Path(__file__).parent / "fixtures" / "sri"
TENANT_ID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def stored_annex_objects(monkeypatch) -> dict[str, bytes]:
    stored: dict[str, bytes] = {}

    async def upload(*, object_key: str, data: bytes, **_kwargs):
        stored[object_key] = data
        return None

    async def download(*, object_key: str, **_kwargs) -> bytes:
        return stored[object_key]

    async def url(*, object_key: str, **_kwargs) -> str:
        return f"https://private.example/{object_key}"

    monkeypatch.setattr(evidence_service.storage, "upload_private_object", upload)
    monkeypatch.setattr(ingest_service.storage, "download_artifact", download)
    monkeypatch.setattr(annexes_service.storage, "generate_presigned_download_url", url)
    return stored


async def _token(client) -> str:
    response = await client.post(
        "/api/v1/dev/token",
        json={
            "email": "a@iaerp.local",
            "tenantId": TENANT_ID,
            "scopes": ["tax:read", "tax:write"],
        },
    )
    return response.json()["accessToken"]


def _headers(token: str, prefix: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": f"{prefix}-{uuid.uuid4()}"}


async def _upload_and_ingest(
    client, token: str, filename: str, *, content: bytes | None = None
) -> None:
    if content is None:
        content = received_by_tenant_a((FIXTURES / filename).read_bytes())
    uploaded = await client.post(
        "/api/v1/tax/evidence",
        headers=_headers(token, "tax-evidence"),
        files={"file": (filename, content, "application/xml")},
    )
    assert uploaded.status_code == 201, uploaded.text
    ingested = await client.post(
        f"/api/v1/tax/evidence/{uploaded.json()['id']}/ingest",
        headers=_headers(token, "tax-ingest"),
    )
    assert ingested.status_code == 200, ingested.text


async def test_ats_is_built_from_period_evidence_and_zip_has_one_xml(
    client, stored_annex_objects
) -> None:
    token = await _token(client)
    await _upload_and_ingest(client, token, "factura_recibida_autorizada.xml")
    periods = await client.get("/api/v1/tax/periods", headers={"Authorization": f"Bearer {token}"})
    period = periods.json()[0]

    created = await client.post(
        f"/api/v1/tax/periods/{period['id']}/ats",
        headers=_headers(token, "tax-ats"),
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["annexType"] == "ATS"
    assert body["downloadUrl"].startswith("https://private.example/")

    zip_data = next(data for key, data in stored_annex_objects.items() if key.endswith(".zip"))
    archive = zipfile.ZipFile(BytesIO(zip_data))
    assert archive.namelist() == ["AT112025.xml"]
    assert b"276.30" in archive.read("AT112025.xml")


async def test_ats_uses_transfer_from_authorized_sales_xml(
    client, stored_annex_objects
) -> None:
    token = await _token(client)
    await _upload_and_ingest(client, token, "factura_emitida_autorizada.xml")
    periods = await client.get("/api/v1/tax/periods", headers={"Authorization": f"Bearer {token}"})
    period = periods.json()[0]

    response = await client.post(
        f"/api/v1/tax/periods/{period['id']}/ats",
        headers=_headers(token, "tax-ats"),
    )
    assert response.status_code == 201, response.text
    zip_data = next(data for key, data in stored_annex_objects.items() if key.endswith(".zip"))
    xml = zipfile.ZipFile(BytesIO(zip_data)).read("AT112025.xml")
    assert b"<formasDePago><formaPago>20</formaPago></formasDePago>" in xml


@pytest.mark.parametrize("request_body", [None, {}, {"missingSalesPaymentMethod": None}])
async def test_ats_defaults_to_20_for_a_sale_without_payment_evidence(
    client, stored_annex_objects, request_body
) -> None:
    token = await _token(client)
    xml = (FIXTURES / "factura_emitida_autorizada.xml").read_bytes()
    xml = xml.replace(
        b"<pagos><pago><formaPago>20</formaPago><total>115.00</total></pago></pagos>",
        b"",
    )
    await _upload_and_ingest(
        client,
        token,
        "factura_emitida_sin_forma_pago.xml",
        content=xml,
    )
    periods = await client.get(
        "/api/v1/tax/periods", headers={"Authorization": f"Bearer {token}"}
    )
    response = await client.post(
        f"/api/v1/tax/periods/{periods.json()[0]['id']}/ats",
        headers=_headers(token, "tax-ats"),
        **({"json": request_body} if request_body is not None else {}),
    )
    assert response.status_code == 201, response.text
    zip_data = next(data for key, data in stored_annex_objects.items() if key.endswith(".zip"))
    assert b"<formaPago>20</formaPago>" in zipfile.ZipFile(BytesIO(zip_data)).read("AT112025.xml")
    from sqlalchemy import select

    from app.db.session import SessionFactory
    from app.models.platform import AuditEvent
    from app.models.tax import FiscalDocument

    async with SessionFactory() as session:
        document = await session.scalar(select(FiscalDocument))
        assert document.payment_methods == []
        audit = await session.scalar(select(AuditEvent).where(
            AuditEvent.action == "tax.annex.ats.generated"))
        assert audit.details["missing_sales_payment_method"] == "20"
        assert audit.details["payment_method_source"] == "operator_authorized_default"


async def test_sri_validation_issue_is_saved_per_private_annex(
    client, stored_annex_objects
) -> None:
    token = await _token(client)
    await _upload_and_ingest(client, token, "factura_recibida_autorizada.xml")
    periods = await client.get("/api/v1/tax/periods", headers={"Authorization": f"Bearer {token}"})
    annex = (
        await client.post(
            f"/api/v1/tax/periods/{periods.json()[0]['id']}/ats",
            headers=_headers(token, "tax-ats"),
        )
    ).json()

    created = await client.post(
        f"/api/v1/tax/annexes/{annex['id']}/issues",
        headers=_headers(token, "tax-issue"),
        json={"lineNumber": 12, "columnNumber": 7, "message": "Código no aceptado"},
    )
    assert created.status_code == 201, created.text
    listed = await client.get(
        f"/api/v1/tax/annexes/{annex['id']}/issues",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert listed.status_code == 200
    assert listed.json()[0]["lineNumber"] == 12


async def test_ats_operator_declared_payment_is_audited_and_idempotent(
    client, stored_annex_objects
):
    from sqlalchemy import select

    from app.db.session import SessionFactory
    from app.models.platform import AuditEvent
    from app.models.tax import FiscalDocument

    token = await _token(client)
    xml = (
        (FIXTURES / "factura_emitida_autorizada.xml")
        .read_bytes()
        .replace(b"<pagos><pago><formaPago>20</formaPago><total>115.00</total></pago></pagos>", b"")
    )
    await _upload_and_ingest(client, token, "venta_sin_pago.xml", content=xml)
    periods = await client.get("/api/v1/tax/periods", headers={"Authorization": f"Bearer {token}"})
    path = f"/api/v1/tax/periods/{periods.json()[0]['id']}/ats"
    headers = _headers(token, "ats-operator")
    response = await client.post(path, headers=headers, json={"missingSalesPaymentMethod": "20"})
    assert response.status_code == 201, response.text
    retry = await client.post(path, headers=headers, json={"missingSalesPaymentMethod": "20"})
    assert retry.json()["id"] == response.json()["id"]
    conflict = await client.post(path, headers=headers, json={"missingSalesPaymentMethod": "01"})
    assert conflict.status_code == 409
    invalid = await client.post(
        path, headers=_headers(token, "invalid"), json={"missingSalesPaymentMethod": "99"}
    )
    assert invalid.status_code == 422
    async with SessionFactory() as session:
        document = await session.scalar(select(FiscalDocument))
        assert document.payment_methods == []
        audit = await session.scalar(
            select(AuditEvent).where(AuditEvent.action == "tax.annex.ats.generated")
        )
        assert audit.details["missing_sales_payment_method"] == "20"
        assert audit.details["payment_method_source"] == "operator_declaration"
    zip_data = next(data for key, data in stored_annex_objects.items() if key.endswith(".zip"))
    assert b"<formaPago>20</formaPago>" in zipfile.ZipFile(BytesIO(zip_data)).read("AT112025.xml")


def test_ats_without_operator_choice_preserves_legacy_request_hash():
    from app.schemas.tax import AtsGenerate
    from app.services.unit_of_work import canonical_hash

    legacy = {"periodId": "synthetic-period", "annexType": "ATS"}
    current = {**legacy, **AtsGenerate().model_dump(
        mode="json", by_alias=True, exclude_none=True, exclude_unset=True,
    )}
    assert canonical_hash(current) == canonical_hash(legacy)


async def _foreign_sale_period(client, token):
    xml = (FIXTURES / "factura_emitida_autorizada.xml").read_bytes().replace(
        b"0666666666001", b"12-3456789"
    )
    await _upload_and_ingest(client, token, "venta_extranjera_demo.xml", content=xml)
    periods = await client.get("/api/v1/tax/periods", headers={"Authorization": f"Bearer {token}"})
    return periods.json()[0]["id"]


async def test_foreign_customer_choice_is_tenant_scoped_audited_and_remembered(
    client, stored_annex_objects
):
    from sqlalchemy import select

    from app.db.session import SessionFactory
    from app.models.platform import AuditEvent
    from app.models.tax import FiscalDocument
    from app.services.tax.ats_validation import validate_ats_xml

    token = await _token(client)
    period_id = await _foreign_sale_period(client, token)
    path = f"/api/v1/tax/periods/{period_id}/ats"
    missing = await client.post(path, headers=_headers(token, "foreign-missing"))
    assert missing.status_code == 422
    headers = _headers(token, "foreign-declared")
    body = {"foreignCustomerTypes": {"12-3456789": "01"}}
    created = await client.post(path, headers=headers, json=body)
    assert created.status_code == 201, created.text
    retry = await client.post(path, headers=headers, json=body)
    assert retry.json()["id"] == created.json()["id"]
    saved = await client.get("/api/v1/tax/ats/customer-types",
                             headers={"Authorization": f"Bearer {token}"})
    assert saved.json() == {"123456789": "01"}
    regenerated = await client.post(path, headers=_headers(token, "foreign-remembered"))
    assert regenerated.status_code == 201, regenerated.text
    assert regenerated.json()["version"] == 2
    zip_data = next(data for key, data in stored_annex_objects.items()
                    if "/v2/" in key and key.endswith(".zip"))
    xml = zipfile.ZipFile(BytesIO(zip_data)).read("AT112025.xml")
    validate_ats_xml(xml)
    assert b"<idCliente>123456789</idCliente>" in xml
    assert b"<tipoCliente>01</tipoCliente><denoCli>CLIENTE DEMO</denoCli>" in xml
    async with SessionFactory() as session:
        document = await session.scalar(select(FiscalDocument))
        assert document.counterparty_identification == "12-3456789"
        event = await session.scalar(select(AuditEvent).where(
            AuditEvent.entity_id == created.json()["id"]))
        assert event.details["foreign_customer_types"] == {"123456789": "01"}
    other_token = (await client.post("/api/v1/dev/token", json={
        "email": "b@iaerp.local", "tenantId": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "scopes": ["tax:read", "tax:write"],
    })).json()["accessToken"]
    assert (await client.get("/api/v1/tax/ats/customer-types", headers={
        "Authorization": f"Bearer {other_token}"})).json() == {}
    forbidden = await client.post(path, headers=_headers(other_token, "other-tenant"), json=body)
    assert forbidden.status_code == 404


async def test_invalid_xsd_rolls_back_customer_choice_and_uploads_no_annex(
    client, stored_annex_objects, monkeypatch
):
    token = await _token(client)
    period_id = await _foreign_sale_period(client, token)
    monkeypatch.setattr(annexes_service, "build_ats_xml", lambda _: b"<iva/>")
    response = await client.post(f"/api/v1/tax/periods/{period_id}/ats",
        headers=_headers(token, "bad-xsd"),
        json={"foreignCustomerTypes": {"123456789": "01"}})
    assert response.status_code == 422
    assert "esquema del SRI" in response.json()["detail"]
    saved = await client.get("/api/v1/tax/ats/customer-types",
        headers={"Authorization": f"Bearer {token}"})
    assert saved.json() == {}
    assert not any("/tax/annexes/" in key for key in stored_annex_objects)


@pytest.mark.parametrize("declarations", [
    {"ABC@123": "01"}, {"ABC123": "99"},
    {"12-3456789": "01", "123456789": "02"},
])
async def test_foreign_customer_invalid_declarations_are_rejected(
    client, declarations, stored_annex_objects
):
    token = await _token(client)
    period_id = await _foreign_sale_period(client, token)
    response = await client.post(f"/api/v1/tax/periods/{period_id}/ats",
        headers=_headers(token, "bad-foreign"), json={"foreignCustomerTypes": declarations})
    assert response.status_code == 422
    assert "ABC@123" not in response.text
