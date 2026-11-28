"""E08 · Casilleros presentados en el resumen mensual de Tributario.

``read_monthly_summary`` toma los valores declarados de la ultima
``RegulatoryFiling`` (por ``version``) del ``RegulatoryCase`` vinculado al
``TaxPeriod`` de IVA. Estas pruebas fijan que:

- sin presentacion, o con la presentacion de otra empresa, ``filed_amounts``
  es ``None``;
- un casillero en cero es un valor explicito (``Decimal("0.00")``) y no se
  confunde con un casillero ausente;
- la version sustitutiva reemplaza los numeros y trae su propio documento de
  declaracion y su pagina, sin borrar la version original.

Datos sinteticos. Los dos tenants y sus usuarios vienen de ``conftest.py``.
"""

import hashlib
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select

from app.core.auth import AuthContext
from app.db.session import SessionFactory
from app.models.regulatory import RegulatoryCase, RegulatoryDocument, RegulatoryFiling
from app.models.tax import TaxEvidence, TaxPeriod
from app.services.tax.monthly_summary import read_monthly_summary

TENANT_A = uuid.UUID("11111111-1111-4111-8111-111111111111")
TENANT_B = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
RUC_A = "1799999999001"
RUC_B = "1799999999002"
YEAR = 2026


def _context(tenant_id: uuid.UUID) -> AuthContext:
    return AuthContext(
        actor_id=f"user-{tenant_id}",
        actor_type="USER",
        tenant_id=tenant_id,
        roles=frozenset({"owner"}),
        scopes=frozenset({"tax:read"}),
        token_id=f"token-{tenant_id}",
    )


async def _summary(tenant_id: uuid.UUID, *, start: int, end: int):
    async with SessionFactory() as session:
        return await read_monthly_summary(
            session, _context(tenant_id), year=YEAR, start_month=start, end_month=end
        )


def _month(summary, month: int):
    return next(item for item in summary.months if item.month == month)


def _amount(code: str, label: str, value: str, page: int) -> dict[str, object]:
    # Mismo formato JSON con que se persiste un ``DeclaredAmount`` validado.
    return {"code": code, "label": label, "amount": value, "page": page}


async def _period(session, tenant_id: uuid.UUID, month: int) -> TaxPeriod:
    period = TaxPeriod(
        tenant_id=tenant_id,
        year=YEAR,
        month=month,
        obligation_type="IVA",
        status="DECLARADO",
    )
    session.add(period)
    await session.flush()
    return period


async def _case(session, tenant_id: uuid.UUID, period: TaxPeriod) -> RegulatoryCase:
    case = RegulatoryCase(
        tenant_id=tenant_id,
        tax_period_id=period.id,
        authority="SRI",
        jurisdiction="",
        obligation="IVA",
        year=YEAR,
        period_label=f"{YEAR}-{period.month:02d}",
    )
    session.add(case)
    await session.flush()
    return case


async def _document(
    session,
    tenant_id: uuid.UUID,
    case: RegulatoryCase,
    *,
    role: str,
    name: str,
    ruc: str,
    pages: int = 4,
) -> RegulatoryDocument:
    digest = hashlib.sha256(f"{tenant_id}:{case.id}:{name}".encode()).hexdigest()
    evidence = TaxEvidence(
        tenant_id=tenant_id,
        tax_period_id=case.tax_period_id,
        filename=name,
        file_type="PDF",
        object_key=f"tenants/{tenant_id}/regulatory/{digest}.pdf",
        sha256=digest,
        size_bytes=2048,
        origin="MANUAL",
        uploaded_at=datetime(2026, 11, 20, 12, 0, tzinfo=UTC),
    )
    session.add(evidence)
    await session.flush()
    document = RegulatoryDocument(
        tenant_id=tenant_id,
        case_id=case.id,
        evidence_id=evidence.id,
        role=role,
        source_ruc=ruc,
        page_count=pages,
    )
    session.add(document)
    await session.flush()
    return document


async def _filing(
    session,
    tenant_id: uuid.UUID,
    case: RegulatoryCase,
    *,
    version: int,
    ruc: str,
    amounts: list[dict[str, object]],
    filed_on: date,
    supersedes: RegulatoryFiling | None = None,
) -> RegulatoryFiling:
    declaration = await _document(
        session, tenant_id, case, role="DECLARATION", name=f"declaracion-v{version}.pdf", ruc=ruc
    )
    receipt = await _document(
        session, tenant_id, case, role="RECEIPT", name=f"acuse-v{version}.pdf", ruc=ruc, pages=1
    )
    filing = RegulatoryFiling(
        tenant_id=tenant_id,
        case_id=case.id,
        version=version,
        reference=f"SINT-{case.period_label}-V{version}",
        filed_on=filed_on,
        confirmed_by="contador-sintetico",
        reason="Sustitutiva sintetica" if supersedes else None,
        supersedes_id=supersedes.id if supersedes else None,
        declaration_document_id=declaration.id,
        receipt_document_id=receipt.id,
        amounts=amounts,
    )
    session.add(filing)
    await session.flush()
    return filing


async def test_filed_amounts_are_none_without_a_filing():
    """Periodo con expediente sin presentar, periodo sin expediente y mes sin periodo."""

    async with SessionFactory() as session, session.begin():
        october = await _period(session, TENANT_A, 10)
        await _case(session, TENANT_A, october)
        await _period(session, TENANT_A, 11)

    summary = await _summary(TENANT_A, start=10, end=12)

    assert _month(summary, 10).filed_amounts is None
    assert _month(summary, 11).filed_amounts is None
    assert _month(summary, 12).filed_amounts is None
    assert _month(summary, 12).iva_period_status is None


async def test_filed_amounts_of_another_tenant_are_not_visible():
    """La presentacion de B en el mismo mes no aparece en el resumen de A."""

    async with SessionFactory() as session, session.begin():
        await _period(session, TENANT_A, 10)
        period_b = await _period(session, TENANT_B, 10)
        case_b = await _case(session, TENANT_B, period_b)
        filing_b = await _filing(
            session,
            TENANT_B,
            case_b,
            version=1,
            ruc=RUC_B,
            amounts=[_amount("615", "Saldo de credito tributario", "120.00", 2)],
            filed_on=date(2026, 11, 10),
        )

    summary_a = await _summary(TENANT_A, start=10, end=10)
    assert _month(summary_a, 10).filed_amounts is None

    # Control: la misma consulta desde B si ve su propia presentacion.
    summary_b = await _summary(TENANT_B, start=10, end=10)
    filed_b = _month(summary_b, 10).filed_amounts
    assert filed_b is not None
    assert filed_b.case_id == case_b.id
    assert filed_b.declaration_document_id == filing_b.declaration_document_id


async def test_zero_amount_is_explicit_and_distinct_from_absent():
    """Un casillero en 0,00 se informa como valor; uno no declarado no aparece."""

    async with SessionFactory() as session, session.begin():
        period = await _period(session, TENANT_A, 10)
        case = await _case(session, TENANT_A, period)
        await _filing(
            session,
            TENANT_A,
            case,
            version=1,
            ruc=RUC_A,
            amounts=[
                _amount("615", "Saldo de credito tributario", "0.00", 2),
                _amount("699", "Total impuesto a pagar", "45.10", 3),
            ],
            filed_on=date(2026, 11, 10),
        )

    filed = _month(await _summary(TENANT_A, start=10, end=10), 10).filed_amounts

    assert filed is not None
    fields = {field.code: field for field in filed.fields}
    assert set(fields) == {"615", "699"}
    zero = fields["615"]
    assert zero.amount is not None
    assert isinstance(zero.amount, Decimal)
    assert zero.amount == Decimal("0.00")
    assert zero.page == 2
    # Un casillero ausente no se rellena con cero.
    assert "601" not in fields


async def test_substitute_version_replaces_numbers_with_its_document_and_page():
    """La version 2 es la vigente: numeros, documento y pagina propios; la 1 se conserva."""

    async with SessionFactory() as session, session.begin():
        period = await _period(session, TENANT_A, 10)
        case = await _case(session, TENANT_A, period)
        original = await _filing(
            session,
            TENANT_A,
            case,
            version=1,
            ruc=RUC_A,
            amounts=[
                _amount("615", "Saldo de credito tributario", "120.00", 2),
                _amount("699", "Total impuesto a pagar", "0.00", 3),
            ],
            filed_on=date(2026, 11, 10),
        )
        substitute = await _filing(
            session,
            TENANT_A,
            case,
            version=2,
            ruc=RUC_A,
            amounts=[_amount("615", "Saldo de credito tributario", "95.00", 4)],
            filed_on=date(2026, 11, 18),
            supersedes=original,
        )
        case_id = case.id
        original_id = original.id
        original_declaration = original.declaration_document_id
        substitute_declaration = substitute.declaration_document_id

    filed = _month(await _summary(TENANT_A, start=10, end=10), 10).filed_amounts

    assert filed is not None
    assert filed.case_id == case_id
    assert filed.version == 2
    assert filed.filed_on == date(2026, 11, 18)
    assert filed.declaration_document_id == substitute_declaration
    assert filed.declaration_document_id != original_declaration
    fields = {field.code: field for field in filed.fields}
    # Solo los casilleros de la version vigente: el 699 de la original no se arrastra.
    assert set(fields) == {"615"}
    assert fields["615"].amount == Decimal("95.00")
    assert fields["615"].page == 4

    # La original sigue intacta y consultable.
    async with SessionFactory() as session:
        stored = await session.scalar(
            select(RegulatoryFiling).where(RegulatoryFiling.id == original_id)
        )
    assert stored is not None
    assert stored.version == 1
    assert stored.declaration_document_id == original_declaration
    assert [item["amount"] for item in stored.amounts] == ["120.00", "0.00"]
