from datetime import date
from io import BytesIO
from uuid import UUID

import pytest
from reportlab.pdfgen.canvas import Canvas

from app.db.session import SessionFactory
from app.models.regulatory import RegulatoryFiling
from tests.test_regulatory_cases import CASES, attach, create_case, mutation
from tests.test_regulatory_cases import objects as objects_fixture
from tests.test_tax_foundation import TAX_SCOPES, TENANT_A, TENANT_B, auth, token_for

objects = objects_fixture


async def upload_report(
    client, token, case_id, period, ruc="1799999999001", *, extra=(), role="DECLARATION"
):
    memory = BytesIO()
    page = Canvas(memory, invariant=1)
    page.drawString(40, 710, f"RUC: {ruc}")
    page.drawString(40, 690, "Razón social: Empresa de ejemplo")
    page.drawString(40, 670, f"Período fiscal: {period}")
    for index, line in enumerate(extra):
        page.drawString(40, 650 - index * 20, line)
    page.showPage()
    page.drawString(40, 710, "615 Crédito de ejemplo 0.00")
    page.save()
    response = await client.post(
        f"{CASES}/{case_id}/documents",
        headers=mutation(token),
        data={"role": role},
        files={"file": ("declaracion.pdf", memory.getvalue(), "application/pdf")},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def reading_url(case_id, doc_id):
    return f"{CASES}/{case_id}/documents/{doc_id}/reading"


async def test_pdf_sheet_reads_an_existing_attachment_with_page_without_confirming(client, objects):
    writer = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    reader = await token_for(client, "a@iaerp.local", TENANT_A, ["tax:read"])
    foreign = await token_for(client, "b@iaerp.local", TENANT_B, TAX_SCOPES)
    case = await create_case(client, writer)
    doc_id = await upload_report(client, writer, case["id"], "OCTUBRE 2026")
    url = reading_url(case["id"], doc_id)
    assert (await client.get(url, headers=auth(foreign))).status_code == 404
    other = await create_case(client, writer, obligation="Otro")
    assert (
        await client.get(reading_url(other["id"], doc_id), headers=auth(reader))
    ).status_code == 404
    assert (await client.get(url)).status_code == 401
    result = await client.get(url, headers=auth(reader))
    assert result.status_code == 200, result.text
    sheet = result.json()
    assert "no-store" in result.headers["cache-control"]
    assert sheet["documentId"] == doc_id and sheet["pageCount"] == 2
    assert sheet["identityStatus"] == "MATCHED" and not sheet["periodMismatch"]
    assert sheet["amounts"] == [
        {"code": "615", "label": "Crédito de ejemplo", "amount": "0.00", "page": 2}
    ]
    assert {f["key"]: f["value"] for f in sheet["fields"]}["period"] == "2026-10"
    assert (await client.get(url, headers=auth(reader))).json() == sheet
    detail = await client.get(f"{CASES}/{case['id']}", headers=auth(reader))
    assert detail.json()["filings"] == []

    # Integrity check must also apply to repeated reads of an existing attachment.
    key = next(iter(objects))
    objects[key] = b"x" + objects[key][1:]
    assert (await client.get(url, headers=auth(reader))).status_code == 409


@pytest.mark.parametrize("ruc, expected", [("1799999999002", "MISMATCH"), (None, "UNREADABLE")])
async def test_sheet_suppresses_unverified_document_data(client, objects, ruc, expected):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    case = await create_case(client, token)
    doc = await attach(client, token, case["id"], "ANNEX", "anexo.pdf", ruc)
    result = await client.get(reading_url(case["id"], doc["id"]), headers=auth(token))
    assert result.status_code == 200
    sheet = result.json()
    assert sheet["status"] == expected and sheet["warnings"]
    assert sheet["fields"] == [] and sheet["amounts"] == []


async def test_distinct_fiscal_month_blocks_direct_confirmation(client, objects):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    case = await create_case(client, token, periodLabel="Octubre 2026")
    doc_id = await upload_report(client, token, case["id"], "DICIEMBRE 2026")
    receipt = await attach(client, token, case["id"], "RECEIPT", "acuse.pdf")
    sheet = await client.get(reading_url(case["id"], doc_id), headers=auth(token))
    assert sheet.json()["periodMismatch"]
    result = await client.post(
        f"{CASES}/{case['id']}/filings",
        headers=mutation(token),
        json={
            "filedOn": "2026-11-01",
            "subjectRuc": "1799999999001",
            "reference": "QA-DISTINTO",
            "declarationDocumentId": doc_id,
            "receiptDocumentId": receipt["id"],
        },
    )
    assert result.status_code == 422 and "período" in result.json()["detail"]


@pytest.mark.parametrize(
    "role,extra,key",
    [
        ("DECLARATION", ["Período fiscal: NOVIEMBRE 2026"], "period"),
        (
            "RECEIPT",
            ["Fecha de presentación: 2026-11-01", "Fecha de presentación: 2026-11-02"],
            "filedOn",
        ),
    ],
)
async def test_conflicting_metadata_blocks_confirmation_and_historical_link(
    client, objects, role, extra, key
):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    case = await create_case(client, token, periodLabel="Archivo histórico")
    path = f"{CASES}/{case['id']}"
    doc_id = await upload_report(client, token, case["id"], "OCTUBRE 2026", extra=extra, role=role)
    sheet = (await client.get(reading_url(case["id"], doc_id), headers=auth(token))).json()
    assert key in sheet["conflictingFields"]
    assert all(field["key"] != key for field in sheet["fields"])
    other_role = "RECEIPT" if role == "DECLARATION" else "DECLARATION"
    other = await attach(client, token, case["id"], other_role, "otro.pdf")
    docs = {role: doc_id, other_role: other["id"]}
    payload = {
        "filedOn": "2026-11-01",
        "subjectRuc": "1799999999001",
        "reference": "QA-AMBIGUO",
        "fiscalMonth": 10,
        "declarationDocumentId": docs["DECLARATION"],
        "receiptDocumentId": docs["RECEIPT"],
    }
    failed = await client.post(path + "/filings", headers=mutation(token), json=payload)
    assert failed.status_code == 422 and "contradictorios" in failed.text
    # An older installation may already have confirmed the same documents.
    async with SessionFactory() as session, session.begin():
        session.add(
            RegulatoryFiling(
                tenant_id=TENANT_A,
                case_id=UUID(case["id"]),
                version=1,
                reference="QA-HIST",
                confirmed_by="QA",
                filed_on=date(2026, 11, 1),
                declaration_document_id=UUID(docs["DECLARATION"]),
                receipt_document_id=UUID(docs["RECEIPT"]),
                amounts=[],
            )
        )
    failed = await client.post(
        path + "/fiscal-period", headers=mutation(token), json={"fiscalMonth": 10}
    )
    assert failed.status_code == 422 and "contradictorios" in failed.text
    assert (await client.get(path, headers=auth(token))).json()["taxPeriodId"] is None
