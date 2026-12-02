"""Empty-container deletion: tenancy, evidence retention and atomic writes."""

import asyncio
import uuid

import pytest
from sqlalchemy import func, select

from app.db.session import SessionFactory, engine
from app.models.platform import AuditEvent
from app.models.tax import TaxPeriod
from tests.test_regulatory_cases import (
    CASES,
    attach,
    create_case,
    mutation,
    pdf_with_identity,
)
from tests.test_tax_foundation import TAX_SCOPES, TENANT_A, TENANT_B, auth, create_period, token_for

pytest_plugins = ["tests.test_regulatory_cases"]

DELETE = "/api/v1/regulatory/folders"


async def remove(client, token, payload, headers=None):
    return await client.request("DELETE", DELETE, json=payload, headers=headers or mutation(token))


async def test_delete_subtree_matches_segments_preserves_other_folders_and_audits(client):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    selected = [
        await create_case(client, token, obligation="Patente", periodLabel=label)
        for label in ("Primero", "Segundo")
    ]
    keep = await create_case(client, token, obligation="Patente ampliada")
    rename = await client.put(
        "/api/v1/regulatory/names",
        json={"kind": "folder", "path": ["SRI", "Patente"], "name": "Carpeta QA"},
        headers=mutation(token),
    )
    assert rename.status_code == 200, rename.text
    payload = {"kind": "folder", "path": ["SRI", "Patente"]}
    headers = mutation(token)
    first = await remove(client, token, payload, headers)
    assert first.status_code == 200, first.text
    assert set(first.json()["deletedCaseIds"]) == {row["id"] for row in selected}
    assert first.json()["deletedFolderNames"] == 1
    replay = await remove(client, token, payload, headers)
    assert replay.status_code == 200 and replay.json() == first.json()
    collision = await remove(client, token, {"kind": "case", "id": keep["id"]}, headers)
    assert collision.status_code == 409
    listed = await client.get(CASES, headers=auth(token))
    assert [row["id"] for row in listed.json()] == [keep["id"]]
    async with SessionFactory() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.tenant_id == TENANT_A,
                AuditEvent.action == "regulatory.folder.deleted",
            )
        )
    assert count == 1


async def test_delete_case_preserves_tax_period_and_shared_folder_alias(client):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    period = await create_period(client, token, year=2026)
    row = await create_case(client, token, taxPeriodId=period["id"])
    await create_case(client, token, periodLabel="Otro expediente")
    await client.put(
        "/api/v1/regulatory/names",
        json={"kind": "folder", "path": ["SRI", "IVA"], "name": "IVA QA"},
        headers=mutation(token),
    )
    result = await remove(client, token, {"kind": "case", "id": row["id"]})
    assert result.status_code == 200, result.text
    names = await client.get("/api/v1/regulatory/names", headers=auth(token))
    assert names.json()["folders"] == [{"path": ["SRI", "IVA"], "name": "IVA QA"}]
    async with SessionFactory() as session:
        assert await session.get(TaxPeriod, uuid.UUID(period["id"])) is not None


async def test_long_municipal_path_can_be_audited_and_deleted(client):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    jurisdiction, obligation = "Cantón " + "ñ" * 113, "Trámite " + "á" * 152
    row = await create_case(
        client, token, authority="MUNICIPIO", jurisdiction=jurisdiction, obligation=obligation
    )
    result = await remove(
        client,
        token,
        {"kind": "folder", "path": ["MUNICIPIO", jurisdiction, obligation, "2026"]},
    )
    assert result.status_code == 200, result.text
    assert result.json()["deletedCaseIds"] == [row["id"]]


async def test_nonempty_subtree_is_atomic_and_keeps_documents_and_empty_sibling(client, objects):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    empty = await create_case(client, token)
    full = await create_case(client, token, periodLabel="Con respaldo")
    document = await attach(client, token, full["id"], "ANNEX", "respaldo.pdf")
    response = await remove(client, token, {"kind": "folder", "path": ["SRI", "IVA"]})
    assert response.status_code == 409 and "1 documentos" in response.json()["detail"]
    for row in (empty, full):
        detail = await client.get(f"{CASES}/{row['id']}", headers=auth(token))
        assert detail.status_code == 200
    assert detail.json()["documents"][0]["id"] == document["id"]
    assert len(objects) == 1


async def test_presented_case_cannot_be_deleted(client, objects):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    row = await create_case(client, token)
    decl = await attach(client, token, row["id"], "DECLARATION", "declaracion.pdf")
    receipt = await attach(client, token, row["id"], "RECEIPT", "acuse.pdf")
    filed = await client.post(
        f"{CASES}/{row['id']}/filings",
        headers=mutation(token),
        json={
            "filedOn": "2026-11-10",
            "reference": "QA-001",
            "subjectRuc": "1799999999001",
            "declarationDocumentId": decl["id"],
            "receiptDocumentId": receipt["id"],
        },
    )
    assert filed.status_code == 201, filed.text
    result = await remove(client, token, {"kind": "case", "id": row["id"]})
    assert result.status_code == 409 and "1 presentaciones" in result.json()["detail"]
    detail = await client.get(f"{CASES}/{row['id']}", headers=auth(token))
    assert len(detail.json()["filings"]) == 1 and len(detail.json()["documents"]) == 2


async def test_delete_enforces_scope_company_root_and_canonical_paths(client):
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    other = await token_for(client, "b@iaerp.local", TENANT_B, TAX_SCOPES)
    reader = await token_for(client, "a@iaerp.local", TENANT_A, ["tax:read"])
    row = await create_case(client, token, obligation="Revisión Ñ")
    target = {"kind": "case", "id": row["id"]}
    assert (await remove(client, reader, target)).status_code == 403
    assert (await remove(client, other, target)).status_code == 404
    assert (await remove(client, token, {"kind": "folder", "path": ["SRI"]})).status_code == 422
    assert (
        await remove(client, token, {"kind": "folder", "path": ["SRI", "Revisión"]})
    ).status_code == 404
    assert (
        await remove(client, token, {"kind": "folder", "path": ["SRI", "Revisión Ñ"]})
    ).status_code == 200


async def test_concurrent_delete_and_upload_never_remove_evidence_or_leave_orphan(client, objects):
    if engine.dialect.name != "postgresql":
        pytest.skip("Concurrency requires PostgreSQL row locks")
    token = await token_for(client, "a@iaerp.local", TENANT_A, TAX_SCOPES)
    row = await create_case(client, token)
    deletion, upload = await asyncio.gather(
        remove(client, token, {"kind": "case", "id": row["id"]}),
        client.post(
            f"{CASES}/{row['id']}/documents",
            headers=mutation(token),
            data={"role": "ANNEX"},
            files={
                "file": (
                    "respaldo.pdf",
                    pdf_with_identity("Respaldo", "1799999999001"),
                    "application/pdf",
                )
            },
        ),
    )
    detail = await client.get(f"{CASES}/{row['id']}", headers=auth(token))
    if deletion.status_code == 200:
        assert upload.status_code == 404 and detail.status_code == 404
        assert len(objects) == 0
    else:
        assert deletion.status_code == 409 and upload.status_code == 201
        assert detail.status_code == 200 and len(detail.json()["documents"]) == 1
        assert len(objects) == 1
