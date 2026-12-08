"""A confirmed filing, rather than its upload order, defines one monthly source."""

import uuid

from sqlalchemy import select

from app.db.session import SessionFactory
from app.models.regulatory import RegulatoryCase, RegulatoryFiling
from app.services.regulatory_month import label_month
from tests.test_regulatory_cases import (
    CASES,
    IVA,
    attach,
    auth,
    create_case,
    mutation,
    pdf_with_identity,
)
from tests.test_regulatory_cases import objects as objects  # noqa: PLC0414
from tests.test_regulatory_tax_summary import _summary
from tests.test_tax_foundation import TAX_SCOPES, TENANT_A, token_for


def test_month_aliases_do_not_treat_filing_dates_or_semesters_as_months():
    for label in ("2026-10", "Octubre", "OCTUBRE DE 2026", "10/2026", "10", "octubre-2026"):
        assert label_month(label, 2026) == 10
    for label in ("2026-11-10", "Octubre de 2025", "2026-00", "Segundo semestre", "REF-2026"):
        assert label_month(label, 2026) is None


async def test_same_month_other_spelling_cannot_create_second_chain(client):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    first = await create_case(client, token, **(IVA | {"obligation": "Retenciones"}))
    duplicate = await client.post(
        CASES,
        headers=mutation(token),
        json=IVA | {"obligation": "retenciones", "periodLabel": "2026-10"},
    )
    assert duplicate.status_code == 409 and first["id"] in duplicate.json()["detail"]
    await create_case(client, token, **(IVA | {"obligation": "Retenciones", "periodLabel": "11"}))


async def test_historical_confirmation_can_be_linked_and_cannot_move_months(client, objects):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    case = await create_case(client, token, periodLabel="Referencia contable")
    path = f"{CASES}/{case['id']}"
    response = await client.post(
        path + "/documents",
        headers=mutation(token),
        data={"role": "DECLARATION"},
        files={
            "file": (
                "Declaracion.pdf",
                pdf_with_identity(
                    "Período fiscal: 2026-10 Fecha de presentación: 2026-11-09", "1799999999001"
                ),
                "application/pdf",
            )
        },
    )
    assert response.status_code == 201
    doc = response.json()
    receipt = await attach(client, token, case["id"], "RECEIPT", "Acuse.pdf")
    payload = {
        "subjectRuc": "1799999999001",
        "reference": "QA-42",
        "filedOn": "2026-11-09",
        "declarationDocumentId": doc["id"],
        "receiptDocumentId": receipt["id"],
        "amounts": [{"code": "419", "label": "Ventas", "amount": "0.00", "page": 1}],
    }
    unsigned = await client.post(path + "/filings", headers=mutation(token), json=payload)
    assert unsigned.status_code == 422
    wrong_date = await client.post(
        path + "/filings",
        headers=mutation(token),
        json=payload | {"fiscalMonth": 10, "filedOn": "2026-11-15"},
    )
    assert wrong_date.status_code == 422 and "2026-11-09" in wrong_date.text
    filed = await client.post(
        path + "/filings", headers=mutation(token), json=payload | {"fiscalMonth": 10}
    )
    assert filed.status_code == 201, filed.text

    # Simulate an already-confirmed case stored before fiscal links were supported.
    async with SessionFactory() as session, session.begin():
        stored = await session.get(RegulatoryCase, uuid.UUID(case["id"]))
        stored.tax_period_id = None
    assert (await _summary(TENANT_A, start=10, end=10)).months[0].filed_amounts is None
    wrong = await client.post(
        path + "/fiscal-period", headers=mutation(token), json={"fiscalMonth": 11}
    )
    assert wrong.status_code == 422
    detail = await client.get(path, headers=auth(token))
    assert detail.json()["taxPeriodId"] is None
    key = mutation(token)
    for _ in range(2):
        linked = await client.post(path + "/fiscal-period", headers=key, json={"fiscalMonth": 10})
        assert linked.status_code == 200 and linked.json()["taxPeriodId"]
    blocked = await client.post(
        path + "/fiscal-period", headers=mutation(token), json={"fiscalMonth": 11}
    )
    assert blocked.status_code == 409
    result = (await _summary(TENANT_A, start=10, end=11)).months
    assert (
        result[0].filed_amounts.fields[0].page == 1 and not result[0].filed_amounts.fields[0].amount
    )
    assert result[1].filed_amounts is None
    # Older PDF can be retained, but cannot be confirmed over the current declaration.
    older = payload | {
        "reference": "QA-OLD",
        "reason": "Revisión",
        "filedOn": "2026-11-05",
        "supersedesId": filed.json()["id"],
        "declarationDocumentId": (
            await attach(client, token, case["id"], "DECLARATION", "old.pdf")
        )["id"],
        "receiptDocumentId": (await attach(client, token, case["id"], "RECEIPT", "old-r.pdf"))[
            "id"
        ],
    }
    rejected = await client.post(path + "/filings", headers=mutation(token), json=older)
    assert rejected.status_code == 422
    async with SessionFactory() as session:
        versions = await session.scalars(
            select(RegulatoryFiling.version).where(
                RegulatoryFiling.case_id == uuid.UUID(case["id"])
            )
        )
        assert versions.all() == [1]
    detail = await client.get(path, headers=auth(token))
    assert len(detail.json()["documents"]) == 4


async def test_accountant_resolves_same_day_legacy_filings_with_recorded_choice(client, objects):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    cases, filings = [], []
    for month in (9, 10):
        case = await create_case(client, token, periodLabel=f"Archivo {month}")
        path = f"{CASES}/{case['id']}"
        declaration = await attach(client, token, case["id"], "DECLARATION", f"f-{month}.pdf")
        receipt = await attach(client, token, case["id"], "RECEIPT", f"r-{month}.pdf")
        filed = await client.post(
            path + "/filings",
            headers=mutation(token),
            json={
                "subjectRuc": "1799999999001",
                "reference": f"QA-{month}",
                "filedOn": "2026-11-09",
                "fiscalMonth": month,
                "declarationDocumentId": declaration["id"],
                "receiptDocumentId": receipt["id"],
                "amounts": [{"code": "419", "label": "Ventas", "amount": str(month), "page": 1}],
            },
        )
        assert filed.status_code == 201, filed.text
        filings.append(filed.json()["id"])
        cases.append(case["id"])
    async with SessionFactory() as session, session.begin():
        for case_id, label in zip(cases, ("Octubre", "2026-10"), strict=True):
            stored = await session.get(RegulatoryCase, uuid.UUID(case_id))
            stored.tax_period_id = None
            stored.period_label = label

    endpoint = f"{CASES}/{cases[1]}/fiscal-period"
    base = {"fiscalMonth": 10}
    for choice, status in [
        ({}, 409),
        ({"selectedFilingId": filings[1]}, 422),
        ({"selectedFilingId": filings[0], "selectionReason": "Acuse"}, 409),
        (
            {
                "selectedFilingId": filings[1],
                "selectionReason": "El acuse identifica la sustitutiva.",
            },
            200,
        ),
    ]:
        response = await client.post(endpoint, headers=mutation(token), json=base | choice)
        assert response.status_code == status, response.text
    inactive = await client.get(f"{CASES}/{cases[0]}", headers=auth(token))
    assert (
        inactive.json()["taxPeriodId"] is None and inactive.json()["filings"][0]["id"] == filings[0]
    )
    summary = (await _summary(TENANT_A, start=10, end=10)).months[0]
    assert summary.filed_amounts.fields[0].amount == 10
