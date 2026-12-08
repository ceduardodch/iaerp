"""Exercise the human confirmation boundary over REST and the real MCP transport."""

from decimal import Decimal
from io import BytesIO

import pytest
from reportlab.pdfgen.canvas import Canvas

from tests.test_mcp_receivables import mcp_lifespan, mcp_session
from tests.test_regulatory_cases import CASES, attach, create_case, mutation, objects  # noqa: F401
from tests.test_tax_foundation import TAX_SCOPES, TENANT_A, TENANT_B, auth, create_period, token_for


@pytest.mark.usefixtures("objects")
async def test_accountant_reviews_latest_monthly_filing_with_a_private_page(client, monkeypatch):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    reader = await token_for(client, "a@iaerp.local", TENANT_A, ["tax:read", "regulatory:read"])
    foreign = await token_for(client, "b@iaerp.local", TENANT_B, ["tax:read"])
    period = await create_period(client, token, year=2026, month=10)
    case = await create_case(client, token, taxPeriodId=period["id"])
    path = f"{CASES}/{case['id']}"
    signed = []

    async def sign(**kwargs):
        signed.append(kwargs)
        return "https://example.test/private/temporary"

    monkeypatch.setattr("app.services.storage.generate_presigned_download_url", sign)
    previous = None
    async with mcp_lifespan(), mcp_session(reader) as mcp:
        for version, amount in enumerate(("120.00", "0.00"), start=1):
            stream = BytesIO()
            pdf = Canvas(stream, invariant=True)
            pdf.drawString(40, 730, "Formulario 104")
            pdf.drawString(40, 700, "RUC: 1799999999001")
            pdf.drawString(40, 670, "Periodo fiscal: Octubre 2026")
            pdf.showPage()
            pdf.drawString(40, 730, f"419 Total ventas netas {amount}")
            pdf.save()
            attached = await client.post(
                path + "/documents",
                headers=mutation(token),
                data={"role": "DECLARATION"},
                files={"file": ("formulario.pdf", stream.getvalue(), "application/pdf")},
            )
            assert attached.status_code == 201, attached.text
            document = attached.json()["id"]
            source = path + "/documents/" + document
            draft = await client.get(source + "/reading", headers=auth(reader))
            assert draft.status_code == 200, draft.text
            fields = draft.json()["amounts"]
            assert [(f["code"], Decimal(f["amount"]), f["page"]) for f in fields] == [
                ("419", Decimal(amount), 2)
            ]
            pending = await mcp.call_tool("regulatory.get_case", {"caseId": case["id"]})
            assert pending.structuredContent["currentVersion"] == (version - 1 or None)
            receipt = await attach(client, token, case["id"], "RECEIPT", f"acuse-{version}.pdf")
            data = {
                "filedOn": f"2026-11-0{version}",
                "reference": f"QA-{version}",
                "subjectRuc": "1799999999001",
                "declarationDocumentId": document,
                "receiptDocumentId": receipt["id"],
                "amounts": fields,
                "supersedesId": previous,
                "reason": "Rectificación" if previous else None,
            }
            assert (
                await client.post(path + "/filings", headers=mutation(reader), json=data)
            ).status_code == 403
            confirmed = await client.post(path + "/filings", headers=mutation(token), json=data)
            assert confirmed.status_code == 201, confirmed.text
            previous = confirmed.json()["id"]
            summary = await mcp.call_tool(
                "tax.get_period_summary",
                {
                    "year": 2026,
                    "startMonth": 10,
                    "endMonth": 10,
                },
            )
            assert not summary.isError, summary.content
            filed = summary.structuredContent["months"][0]["filedAmounts"]
            assert (filed["version"], filed["declarationDocumentId"]) == (version, document)
            assert [(v["code"], Decimal(v["amount"]), v["page"]) for v in filed["fields"]] == [
                ("419", Decimal(amount), 2)
            ]
            preview = source + "/download?page=2"
            assert (await client.get(preview, headers=auth(foreign))).status_code == 404
            assert (
                await client.get(source + "/download?page=3", headers=auth(reader))
            ).status_code == 422
            link = await client.get(preview, headers=auth(reader))
            assert link.json()["url"].endswith("#page=2")
            assert signed[-1]["content_disposition"] == "inline"
        archived = await mcp.call_tool("regulatory.get_case", {"caseId": case["id"], "version": 1})
        result = archived.structuredContent
        assert result["currentVersion"] == 2 and result["presentation"]["version"] == 1
        assert Decimal(result["presentation"]["amounts"][0]["amount"]) == Decimal("120.00")
