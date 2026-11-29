"""Recorridos de aceptación del expediente. Entidades y comprobantes son sintéticos."""

import asyncio
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

import pytest
from reportlab.pdfgen.canvas import Canvas

from app.db.session import engine
from tests.test_tax_foundation import TAX_SCOPES, TENANT_A, TENANT_B, auth, create_period, token_for

CASES = "/api/v1/regulatory/cases"
IVA = {"authority": "SRI", "obligation": "IVA", "year": 2026, "periodLabel": "Octubre"}


def mutation(token):
    return auth(token, f"regulatory-qa-{uuid4()}")


async def create_case(client, token, **changes):
    response = await client.post(CASES, json=IVA | changes, headers=mutation(token))
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def objects(monkeypatch):
    uploaded = {}

    async def upload(*, object_key, data, **kwargs):
        uploaded[object_key] = data

    monkeypatch.setattr("app.services.storage.upload_private_object", upload)

    async def download(*, object_key, **kwargs):
        return uploaded[object_key]

    monkeypatch.setattr("app.services.storage.download_artifact", download)
    return uploaded


def pdf_with_identity(name, ruc):
    buffer = BytesIO()
    pdf = Canvas(buffer, invariant=1)
    pdf.drawString(30, 730, name)
    if ruc:
        pdf.drawString(30, 710, f"RUC: {ruc}")
    pdf.save()
    return buffer.getvalue()


async def attach(client, token, case_id, role, name, ruc="1799999999001"):
    response = await client.post(
        f"{CASES}/{case_id}/documents",
        headers=mutation(token),
        data={"role": role},
        files={"file": (name, pdf_with_identity(name, ruc), "application/pdf")},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_same_request_replays_without_creating_a_second_case(client):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    headers = mutation(token)
    first = await client.post(CASES, headers=headers, json=IVA)
    again = await client.post(CASES, headers=headers, json=IVA)
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"]
    listed = await client.get(CASES, headers=auth(token))
    assert [item["id"] for item in listed.json()] == [first.json()["id"]]
    conflict = await client.post(CASES, headers=headers, json=IVA | {"periodLabel": "Julio"})
    assert conflict.status_code == 409


async def test_annual_and_municipal_files_are_searchable_without_a_month(client):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    annual = await create_case(
        client, token, authority="SCVS", obligation="Estados financieros", periodLabel="Anual"
    )
    municipality = dict(authority="MUNICIPIO", obligation="Registro", periodLabel="REF-QA-2026")
    missing = await client.post(CASES, json=IVA | municipality, headers=mutation(token))
    assert missing.status_code == 422
    await create_case(client, token, **municipality, jurisdiction="Quito")
    filtered = await client.get(
        CASES, params={"authority": "SCVS", "year": 2026}, headers=auth(token)
    )
    assert filtered.status_code == 200
    assert [row["id"] for row in filtered.json()] == [annual["id"]]


async def test_other_company_and_reader_cannot_change_case_or_link_its_evidence(client, objects):
    writer_a = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    writer_b = await token_for(client, "b@iaerp.local", TENANT_B, TAX_SCOPES)
    reader = await token_for(client, "a@iaerp.local", TENANT_A, ["tax:read"])
    case_a = await create_case(client, writer_a)
    case_b = await create_case(client, writer_b)
    document = await attach(client, writer_a, case_a["id"], "ANNEX", "anexo.pdf")
    detail_url = f"{CASES}/{case_a['id']}"
    invisible = await client.get(detail_url, headers=auth(writer_b))
    assert invisible.status_code == 404
    visible = await client.get(CASES, headers=auth(writer_b))
    assert [row["id"] for row in visible.json()] == [case_b["id"]]
    no_scope = await client.post(CASES, headers=mutation(reader), json=IVA)
    assert no_scope.status_code == 403
    forbidden_link = await client.post(
        f"{CASES}/{case_b['id']}/documents",
        headers=mutation(writer_b),
        data={"role": "ANNEX", "evidenceId": document["evidenceId"]},
    )
    assert forbidden_link.status_code == 404
    duplicate = await attach(client, writer_a, case_a["id"], "ANNEX", "anexo.pdf")
    assert duplicate["id"] == document["id"]
    assert len(objects) == 1


async def test_substitution_keeps_original_amount_and_requires_current_predecessor(client, objects):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    case = await create_case(client, token)
    detail_url = f"{CASES}/{case['id']}"
    filing_url = f"{detail_url}/filings"
    decl = await attach(client, token, case["id"], "DECLARATION", "original.pdf")
    receipt = await attach(client, token, case["id"], "RECEIPT", "acuse-original.pdf")
    original = {
        "filedOn": "2026-11-10",
        "reference": "QA-IVA-001",
        "subjectRuc": "1799999999001",
        "declarationDocumentId": decl["id"],
        "receiptDocumentId": receipt["id"],
        "amounts": [{"code": "615", "label": "Saldo de prueba", "amount": "120.00", "page": 1}],
    }
    for invalid in ({"subjectRuc": "1799999999002"}, {"receiptDocumentId": decl["id"]}):
        rejected = await client.post(filing_url, json=original | invalid, headers=mutation(token))
        assert 400 <= rejected.status_code < 500, rejected.text
    saved = await client.post(filing_url, json=original, headers=mutation(token))
    assert saved.status_code == 201, saved.text
    predecessor_id = saved.json()["id"]
    replacement = original | {
        "filedOn": "2026-11-15",
        "reference": "QA-IVA-002",
        "supersedesId": predecessor_id,
        "declarationDocumentId": (
            await attach(client, token, case["id"], "DECLARATION", "nueva.pdf")
        )["id"],
        "receiptDocumentId": (await attach(client, token, case["id"], "RECEIPT", "acuse-2.pdf"))[
            "id"
        ],
        "reason": "Corrección justificada",
        "amounts": [original["amounts"][0] | {"amount": "0.00"}],
    }
    newer = await client.post(filing_url, json=replacement, headers=mutation(token))
    assert newer.status_code == 201, newer.text
    stale = await client.post(
        filing_url, json=replacement | {"reference": "QA-003"}, headers=mutation(token)
    )
    assert stale.status_code == 409
    third = replacement | {
        "supersedesId": newer.json()["id"],
        "reference": "QA-IVA-003",
        "declarationDocumentId": (
            await attach(client, token, case["id"], "DECLARATION", "tercera.pdf")
        )["id"],
        "receiptDocumentId": (await attach(client, token, case["id"], "RECEIPT", "acuse-3.pdf"))[
            "id"
        ],
    }
    relabelled = await attach(client, token, case["id"], "RECEIPT", "original.pdf")
    assert relabelled["id"] != decl["id"] and relabelled["evidenceId"] == decl["evidenceId"]
    for reuse in (
        {"declarationDocumentId": decl["id"]},
        {"receiptDocumentId": receipt["id"]},
        {"receiptDocumentId": relabelled["id"]},
    ):
        rejected = await client.post(filing_url, json=third | reuse, headers=mutation(token))
        assert rejected.status_code == 409, rejected.text
    accepted = await client.post(filing_url, json=third, headers=mutation(token))
    assert accepted.status_code == 201 and accepted.json()["version"] == 3, accepted.text
    detail = await client.get(detail_url, headers=auth(token))
    assert detail.status_code == 200
    assert detail.json()["status"] == "FILED"
    versions = sorted(detail.json()["filings"], key=lambda entry: entry["version"])
    assert [entry["version"] for entry in versions] == [1, 2, 3]
    assert versions[1]["supersedesId"] == versions[0]["id"]
    assert [Decimal(entry["amounts"][0]["amount"]) for entry in versions] == [120, 0, 0]


@pytest.mark.parametrize(
    ("receipt_ruc", "expected_identity"),
    [("1799999999002", "MISMATCH"), (None, "UNREADABLE")],
)
async def test_confirmation_requires_verified_identity_on_uploaded_receipt(
    client, objects, receipt_ruc, expected_identity
):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    case = await create_case(client, token)
    declaration = await attach(client, token, case["id"], "DECLARATION", "formulario.pdf")
    receipt = await attach(client, token, case["id"], "RECEIPT", "acuse.pdf", receipt_ruc)
    assert receipt["identityStatus"] == expected_identity
    filing = await client.post(
        f"{CASES}/{case['id']}/filings",
        headers=mutation(token),
        json={
            "filedOn": "2026-11-12",
            "reference": "QA-IDENTIDAD",
            "subjectRuc": "1799999999001",
            "declarationDocumentId": declaration["id"],
            "receiptDocumentId": receipt["id"],
        },
    )
    assert filing.status_code == 422, filing.text
    detail = await client.get(f"{CASES}/{case['id']}", headers=auth(token))
    assert detail.json()["status"] == "PENDING"
    assert detail.json()["filings"] == []


async def test_relabelling_one_file_cannot_prove_two_independent_documents(client, objects):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    case = await create_case(client, token)
    declaration = await attach(client, token, case["id"], "DECLARATION", "formulario.pdf")
    receipt = await attach(client, token, case["id"], "RECEIPT", "formulario.pdf")
    assert declaration["evidenceId"] == receipt["evidenceId"]
    filing = await client.post(
        f"{CASES}/{case['id']}/filings",
        headers=mutation(token),
        json={
            "filedOn": "2026-11-12",
            "reference": "QA-SIN-ACUSE",
            "subjectRuc": "1799999999001",
            "declarationDocumentId": declaration["id"],
            "receiptDocumentId": receipt["id"],
        },
    )
    assert filing.status_code == 422, filing.text
    detail = await client.get(f"{CASES}/{case['id']}", headers=auth(token))
    assert detail.json()["filings"] == []


@pytest.mark.skipif(engine.dialect.name != "postgresql", reason="Requiere bloqueo de filas real")
async def test_two_confirmation_requests_cannot_publish_two_current_originals(client, objects):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    case = await create_case(client, token)
    declaration = await attach(client, token, case["id"], "DECLARATION", "original.pdf")
    receipt = await attach(client, token, case["id"], "RECEIPT", "acuse.pdf")
    detail_url = f"{CASES}/{case['id']}"
    common = {
        "filedOn": "2026-11-12",
        "subjectRuc": "1799999999001",
        "declarationDocumentId": declaration["id"],
        "receiptDocumentId": receipt["id"],
    }
    results = await asyncio.gather(
        *(
            client.post(
                f"{detail_url}/filings",
                headers=mutation(token),
                json=common | {"reference": f"ORIGINAL-{i}"},
            )
            for i in (1, 2)
        )
    )
    assert sorted(result.status_code for result in results) == [201, 409]
    detail = await client.get(detail_url, headers=auth(token))
    assert [filing["version"] for filing in detail.json()["filings"]] == [1]


async def test_linked_iva_period_owns_case_label_and_must_belong_to_active_tenant(client):
    writer_a = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    writer_b = await token_for(client, "b@iaerp.local", TENANT_B, TAX_SCOPES)
    july = await create_period(client, writer_a, year=2026, month=7)
    params = IVA | {"taxPeriodId": july["id"], "periodLabel": "Octubre"}
    cross = await client.post(CASES, headers=mutation(writer_b), json=params)
    assert cross.status_code == 404
    case = await create_case(client, writer_a, **params)
    assert case["periodLabel"] == "2026-07"
    assert case["taxPeriodId"] == july["id"]
    duplicate = await client.post(
        CASES,
        headers=mutation(writer_a),
        json=params | {"periodLabel": "Mayo"},
    )
    assert duplicate.status_code == 409


async def test_private_source_download_checks_case_and_company_before_signing(
    client, objects, monkeypatch
):
    writer_a = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    writer_b = await token_for(client, "b@iaerp.local", TENANT_B, TAX_SCOPES)
    a = await create_case(client, writer_a)
    wrong_folder = await create_case(client, writer_a, periodLabel="Mayo")
    doc = await attach(client, writer_a, a["id"], "ANNEX", "anexo.pdf")
    signed_keys = []
    download_options = []

    async def presign(*, object_key, **kwargs):
        signed_keys.append(object_key)
        download_options.append(kwargs)
        return "https://archivos.example.test/descarga-temporal"

    monkeypatch.setattr("app.services.storage.generate_presigned_download_url", presign)
    for token, case in ((writer_b, a), (writer_a, wrong_folder)):
        denied = await client.get(
            f"{CASES}/{case['id']}/documents/{doc['id']}/download",
            headers=auth(token),
        )
        assert denied.status_code == 404
    assert signed_keys == []
    result = await client.get(
        f"{CASES}/{a['id']}/documents/{doc['id']}/download",
        headers=auth(writer_a),
    )
    assert result.status_code == 200
    assert result.json()["url"] == "https://archivos.example.test/descarga-temporal"
    assert result.headers["cache-control"] == "no-store"
    assert signed_keys == list(objects)
    renamed = await client.put(
        "/api/v1/regulatory/names",
        headers=mutation(writer_a),
        json={"kind": "document", "id": doc["id"], "name": "Declaración de enero"},
    )
    assert renamed.status_code == 200, renamed.text
    again = await client.get(
        f"{CASES}/{a['id']}/documents/{doc['id']}/download", headers=auth(writer_a)
    )
    assert again.status_code == 200
    assert signed_keys == list(objects) * 2
    assert download_options[-1] == {
        "file_name": "Declaración de enero.pdf",
        "content_type": "application/pdf",
    }


async def test_folder_names_persist_under_original_path_and_check_siblings(client):
    a = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    b = await token_for(client, "b@iaerp.local", TENANT_B, TAX_SCOPES)
    reader = await token_for(client, "a@iaerp.local", TENANT_A, ["tax:read"])
    url = "/api/v1/regulatory/names"

    async def rename(path, name, token=a):
        return await client.put(
            url, json={"kind": "folder", "path": path, "name": name}, headers=mutation(token)
        )

    assert (await rename(["SRI"], "Municipio")).status_code == 409
    assert (await rename(["SRI"], "Tributos", reader)).status_code == 403
    assert (await rename(["SRI"], " Tributos ")).json() == {"name": "Tributos"}
    assert (await rename(["OTRO"], "TRIBUTOS")).status_code == 409
    assert (await rename(["MUNICIPIO", "Quito"], "Oficina")).status_code == 404
    await create_case(client, a, authority="MUNICIPIO", jurisdiction="Quito")
    assert (
        await rename(["MUNICIPIO", "Quito", "IVA", "2026"], "Ejercicio fiscal")
    ).status_code == 200
    assert (await rename(["MUNICIPIO", "Quito", "IVA"], "Obligación")).status_code == 200
    assert (await rename(["MUNICIPIO", "Quito", "Obligación"], "Inventado")).status_code == 404
    assert (await rename(["MUNICIPIO", "Quito"], "Oficina", b)).status_code == 404
    assert (await rename(["SRI"], "mal/nombre")).status_code == 422
    assert (await rename(["SRI"], "  ")).status_code == 422
    names = (await client.get(url, headers=auth(reader))).json()
    assert {tuple(r["path"]): r["name"] for r in names["folders"]} == {
        ("SRI",): "Tributos",
        ("MUNICIPIO", "Quito", "IVA", "2026"): "Ejercicio fiscal",
        ("MUNICIPIO", "Quito", "IVA"): "Obligación",
    }
    empty = {"folders": [], "cases": [], "documents": []}
    assert (await client.get(url, headers=auth(b))).json() == empty


async def test_case_and_document_names_preserve_originals_and_isolate_tenants(client, objects):
    a = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    b = await token_for(client, "b@iaerp.local", TENANT_B, TAX_SCOPES)
    first = await create_case(client, a)
    await create_case(client, a, periodLabel="Noviembre")
    doc = await attach(client, a, first["id"], "ANNEX", "datos.pdf")
    await attach(client, a, first["id"], "ANNEX", "otro.pdf")
    url = "/api/v1/regulatory/names"
    for kind, item, taken, name in (
        ("case", first, "NOVIEMBRE", "Expediente octubre"),
        ("document", doc, "OTRO.PDF", "Anexo de octubre.pdf"),
    ):
        payload = {"kind": kind, "id": item["id"], "name": name}
        assert (await client.put(url, json=payload, headers=mutation(b))).status_code == 404
        clash = await client.put(url, json=payload | {"name": taken}, headers=mutation(a))
        assert clash.status_code == 409
        key = mutation(a)
        assert (await client.put(url, json=payload, headers=key)).json() == {"name": name}
        assert (await client.put(url, json=payload, headers=key)).json() == {"name": name}
        conflict = await client.put(url, json=payload | {"name": "Diferente"}, headers=key)
        assert conflict.status_code == 409
    names = (await client.get(url, headers=auth(a))).json()
    assert names["cases"] == [{"id": first["id"], "name": "Expediente octubre"}]
    assert names["documents"] == [{"id": doc["id"], "name": "Anexo de octubre.pdf"}]
    case = (await client.get(f"{CASES}/{first['id']}", headers=auth(a))).json()
    assert case["periodLabel"] == "Octubre" and case["obligation"] == "IVA"
    assert doc in case["documents"]
    assert len(objects) == 2


async def test_document_rename_compares_effective_pdf_download_names(client, objects):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    entry = await create_case(client, token)
    first = await attach(client, token, entry["id"], "ANNEX", "borrador.pdf")
    second = await attach(client, token, entry["id"], "ANNEX", "informe.PDF")

    async def rename(item, name):
        return await client.put(
            "/api/v1/regulatory/names",
            json={"kind": "document", "id": item["id"], "name": name},
            headers=mutation(token),
        )

    assert (await rename(first, "INFORME")).status_code == 409
    assert (await rename(second, "Resumen")).status_code == 200
    assert (await rename(first, "resumen.pdf")).status_code == 409
    assert (await rename(first, "Informe")).status_code == 200
