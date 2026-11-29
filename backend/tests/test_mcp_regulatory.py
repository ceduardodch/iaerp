from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

from app.mcp.regulatory import project_case
from app.schemas.regulatory import CaseDetail, DeclaredAmount, DocumentRead, FilingRead
from tests.conftest import TENANT_A, TENANT_B
from tests.test_billing_api import token_for
from tests.test_mcp_receivables import mcp_lifespan, mcp_session


async def create_case(client, token: str, obligation: str) -> str:
    response = await client.post(
        "/api/v1/regulatory/cases",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid4())},
        json={"authority": "SRI", "year": 2026, "obligation": obligation, "periodLabel": "Octubre"},
    )
    assert response.status_code in (200, 201), response.text
    return response.json()["id"]


async def test_mcp_search_and_detail_use_tenant_scoped_service(client):
    writer_a = await token_for(client, "a@iaerp.local", TENANT_A, ["tax:write"])
    writer_b = await token_for(client, "b@iaerp.local", TENANT_B, ["tax:write"])
    ids = {
        await create_case(client, writer_a, name)
        for name in ("Obligación de ejemplo A", "Obligación de ejemplo B")
    }
    foreign = await create_case(client, writer_b, "Obligación ajena")
    with_scope = await token_for(client, "a@iaerp.local", TENANT_A, ["regulatory:read"])
    without_scope = await token_for(client, "a@iaerp.local", TENANT_A, ["tax:read"])
    async with mcp_lifespan():
        async with mcp_session(with_scope) as session:
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert set(tools) == {"regulatory.list_cases", "regulatory.get_case"}
            for tool in tools.values():
                assert tool.annotations.readOnlyHint and not tool.annotations.openWorldHint
                assert not tool.inputSchema["additionalProperties"]
            query = {"authority": "SRI", "year": 2026, "limit": 1}
            first = await session.call_tool("regulatory.list_cases", query)
            assert not first.isError
            assert first.structuredContent["nextOffset"] == 1
            last = await session.call_tool("regulatory.list_cases", {**query, "offset": 1})
            assert last.structuredContent["nextOffset"] is None
            rows = first.structuredContent["cases"] + last.structuredContent["cases"]
            assert {r["id"] for r in rows} == ids
            record = await session.call_tool("regulatory.get_case", {"caseId": rows[0]["id"]})
            assert not record.isError
            assert record.structuredContent["currentVersion"] is None
            assert record.structuredContent["presentation"] is None
            assert set(record.structuredContent["missing"]) == {
                "DECLARATION", "RECEIPT", "CONFIRMED_FILING", "CONFIRMED_AMOUNTS",
            }
            forbidden = await session.call_tool("regulatory.get_case", {"caseId": foreign})
            absent = await session.call_tool("regulatory.get_case", {"caseId": str(uuid4())})
            assert forbidden.isError and absent.isError
            assert forbidden.content == absent.content
            for invalid in ({"tenantId": str(TENANT_B)}, {"limit": 101}):
                assert (await session.call_tool("regulatory.list_cases", invalid)).isError
        async with mcp_session(without_scope) as session:
            assert all(
                not t.name.startswith("regulatory.") for t in (await session.list_tools()).tools
            )
            assert (await session.call_tool("regulatory.get_case", {"caseId": foreign})).isError


def test_projection_keeps_version_and_page_and_discards_private_fields():
    document = DocumentRead(
        id=uuid4(), evidence_id=uuid4(), filename="archivo-reservado.pdf", sha256="x" * 64,
        role="DECLARATION", identity_status="MATCHED",
    )
    receipt = document.model_copy(update={"id": uuid4(), "role": "RECEIPT"})
    wrong_subject = document.model_copy(update={"id": uuid4(), "identity_status": "MISMATCH"})
    old = FilingRead(
        id=uuid4(), version=1, confirmed_by="IDENTIFICADOR-PRIVADO", reference="TRAMITE-PRIVADO",
        filed_on=date(2026, 10, 1), declaration_document_id=document.id,
        receipt_document_id=receipt.id, amounts=[
            DeclaredAmount(code="101", label="Monto sintético", amount=Decimal("120.00"), page=2)
        ],
    )
    current = old.model_copy(update={
        "id": uuid4(), "version": 2, "supersedes_id": old.id,
        "amounts": [old.amounts[0].model_copy(update={"amount": Decimal("0.00")})],
    })
    case = CaseDetail(
        id=UUID(int=1), authority="SRI", obligation="IVA", year=2026, period_label="Octubre",
        status="FILED", documents=[document, receipt, wrong_subject], filings=[old, current],
    )
    pending = project_case(case.model_copy(update={
        "status": "PENDING", "filings": [], "documents": [
            receipt, document.model_copy(update={"identity_status": "UNREADABLE"}),
        ],
    }), version=None)
    assert "DECLARATION" in pending.missing and "RECEIPT" not in pending.missing
    assert [(s.id, s.identity_status) for s in pending.documents] == [
        (receipt.id, "MATCHED"), (document.id, "UNREADABLE"),
    ]
    active = project_case(case, version=None)
    assert active.current_version == 2 and active.missing == []
    assert active.presentation.amounts[0].amount == Decimal("0.00")
    assert active.presentation.amounts[0].page == 2
    assert active.presentation.declaration_document_id == document.id
    assert active.presentation.supersedes_id == old.id
    prior = project_case(case, version=1)
    assert prior.current_version == 2 and prior.presentation.version == 1
    assert prior.presentation.amounts[0].amount == Decimal("120.00")
    with pytest.raises(HTTPException) as unavailable:
        project_case(case, version=3)
    assert unavailable.value.status_code == 404
    result = active.model_dump_json()
    for private in (
        str(wrong_subject.id), str(document.evidence_id), document.filename, document.sha256,
        old.reference, old.confirmed_by,
    ):
        assert private not in result
