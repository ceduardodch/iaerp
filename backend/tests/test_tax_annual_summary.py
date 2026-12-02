"""Filed Form 104 is the primary source; absence never becomes zero."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.db.session import SessionFactory
from app.models.platform import AuditEvent, OutboxEvent
from app.models.tax import (
    FiscalDocument,
    FiscalDocumentTax,
    FiscalRetention,
    TaxFormFieldMap,
    TaxPeriod,
    TaxReturnDraft,
)
from app.services.tax import annual_summary
from tests.conftest import TENANT_A, TENANT_B
from tests.test_billing_api import auth, token_for
from tests.test_regulatory_tax_summary import (
    RUC_A,
    RUC_B,
    _amount,
    _case,
    _context,
    _document,
    _filing,
    _period,
)


@pytest.fixture(autouse=True)
def fixed_year(monkeypatch):
    monkeypatch.setattr(annual_summary, "today_in_fiscal_timezone", lambda: date(2026, 12, 2))


def captured(**overrides):
    values = {code: "0.00" for codes in annual_summary.FIELD_CODES.values() for code in codes}
    values.update(overrides)
    return [
        _amount(code, f"Casillero sintético {code}", value, 2) for code, value in values.items()
    ]


async def summary(tenant=TENANT_A, year=2026):
    async with SessionFactory() as session:
        return await annual_summary.read_annual_summary(session, _context(tenant), year=year)


async def filed_month(session, month, amounts, tenant=TENANT_A):
    period = await _period(session, tenant, month)
    case = await _case(session, tenant, period)
    filing = await _filing(
        session,
        tenant,
        case,
        version=1,
        ruc=RUC_A if tenant == TENANT_A else RUC_B,
        amounts=amounts,
        filed_on=date(2026, min(month + 1, 12), 10),
    )
    return period, case, filing


async def fiscal_document(session, period, *, side="EMITIDO", kind="FACTURA", preliminary=False):
    document = FiscalDocument(
        tenant_id=period.tenant_id,
        tax_period_id=period.id,
        direction=side,
        doc_type=kind,
        issue_date=date(period.year, period.month, 1),
        subtotal=Decimal("100.00"),
        tax_total=Decimal("15.00"),
        total=Decimal("115.00"),
        is_preliminary=preliminary,
    )
    session.add(document)
    await session.flush()
    return document


async def tax_line(session, document, bracket, base):
    session.add(
        FiscalDocumentTax(
            tenant_id=document.tenant_id,
            fiscal_document_id=document.id,
            sri_tax_code="4" if bracket == "GRAVADO" else "0",
            tax_bracket=bracket,
            rate=Decimal("15") if bracket == "GRAVADO" else Decimal("0"),
            base_amount=Decimal(base),
            tax_amount=Decimal(base) * Decimal("0.15") if bracket == "GRAVADO" else Decimal("0"),
        )
    )


async def test_no_filing_draft_or_receipt_cannot_supply_declared_amounts():
    async with SessionFactory() as session, session.begin():
        period = await _period(session, TENANT_A, 1)
        case = await _case(session, TENANT_A, period)
        await _document(session, TENANT_A, case, role="RECEIPT", name="acuse.pdf", ruc=RUC_A)
        session.add(
            TaxReturnDraft(
                tenant_id=TENANT_A,
                tax_period_id=period.id,
                form_code="104",
                fields={"419": {"value": "999.00"}},
            )
        )
    report = await summary()
    assert [m.month for m in report.months] == list(range(1, 13))
    assert report.months[0].period_status == "DECLARADO"
    assert all(m.filing is None and m.declared.sales_base is None for m in report.months)
    assert report.totals.declared.sales_base.known_months == 0
    assert report.totals.declared.sales_base.known_amount is None
    assert report.totals.declared.sales_base.amount is None


async def test_latest_substitute_replaces_original_without_inheriting_missing_fields():
    async with SessionFactory() as session, session.begin():
        period, case, original = await filed_month(session, 1, captured(**{"419": "100.00"}))
        substitute = await _filing(
            session,
            TENANT_A,
            case,
            version=2,
            ruc=RUC_A,
            amounts=[_amount("419", "Ventas netas", "0.00", 3)],
            filed_on=date(2026, 3, 10),
            supersedes=original,
        )
    report = await summary()
    month = report.months[0]
    assert month.filing.id == substitute.id
    assert month.filing.version == 2
    assert month.filing.declaration_document_id == substitute.declaration_document_id
    assert month.filing.fields[0].page == 3
    assert month.declared.sales_base == Decimal("0.00")
    assert month.declared.purchases_taxed_base is None
    assert month.declared.net_base is None
    assert report.totals.declared.sales_base.known_amount == Decimal("0.00")
    assert report.totals.declared.sales_base.known_months == 1
    assert report.totals.declared.sales_base.amount is None


async def test_all_purchase_codes_and_nonobject_sales_are_separate_decimal_bases():
    data = captured(
        **{
            "419": "90071992547409.91",
            "510": "1.01",
            "511": "2.02",
            "533": "3.03",
            "550": "4.04",
            "512": "5.05",
            "513": "6.06",
            "514": "7.07",
            "515": "8.08",
            "516": "9.09",
            "517": "10.10",
            "518": "11.11",
            "541": "12.12",
            "542": "13.13",
            "441": "999.99",
            "609": "20.20",
            "731": "30.30",
        }
    )
    async with SessionFactory() as session, session.begin():
        await filed_month(session, 12, data)
    report = await summary()
    value = report.months[11].declared
    assert value.purchases_taxed_base == Decimal("36.36")
    assert value.purchases_untaxed_base == Decimal("55.55")
    assert value.sales_base == Decimal("90071992547409.91")
    assert value.net_base == Decimal("90071992547318.00")
    assert value.non_object_sales_base == Decimal("999.99")
    assert value.received_iva_withheld == Decimal("20.20")
    assert value.emitted_iva_withheld100 == Decimal("30.30")
    assert value.received_income_tax_withheld is None
    assert value.received_isd_withheld is None


@pytest.mark.parametrize("missing", ["533", "550", "541", "542", "516"])
async def test_missing_purchase_component_is_unknown_even_if_519_is_present(missing):
    data = [field for field in captured(**{"519": "1000.00"}) if field["code"] != missing]
    async with SessionFactory() as session, session.begin():
        await filed_month(session, 1, data)
    report = await summary()
    value = report.months[0].declared
    assert value.net_base is None
    assert (
        getattr(
            value, "purchases_taxed_base" if missing in {"533", "550"} else "purchases_untaxed_base"
        )
        is None
    )


async def test_full_year_coverage_is_required_for_complete_totals():
    async with SessionFactory() as session, session.begin():
        for month in range(1, 13):
            data = captured(**{"419": "100.01", "510": "20.02", "517": "10.03"})
            if month == 12:
                data = [field for field in data if field["code"] != "609"]
            await filed_month(session, month, data)
    report = await summary()
    assert report.totals.declared.sales_base.amount == Decimal("1200.12")
    assert report.totals.declared.sales_base.known_months == 12
    assert report.totals.declared.net_base.amount == Decimal("839.52")
    assert report.totals.declared.received_iva_withheld.amount is None
    assert report.totals.declared.received_iva_withheld.known_months == 11
    assert report.totals.declared.received_iva_withheld.known_amount == Decimal("0.00")


async def test_recorded_comparison_excludes_441_subtracts_notes_and_separates_retentions():
    async with SessionFactory() as session, session.begin():
        period, _, _ = await filed_month(
            session,
            1,
            captured(
                **{"419": "110.00", "510": "20.00", "517": "10.00", "441": "50.00", "609": "5.00"}
            ),
        )
        sale = await fiscal_document(session, period)
        for bracket, base in [
            ("GRAVADO", "100"),
            ("TARIFA_CERO", "20"),
            ("NO_OBJETO", "30"),
            ("EXENTO", "20"),
        ]:
            await tax_line(session, sale, bracket, base)
        note = await fiscal_document(session, period, kind="NOTA_CREDITO")
        await tax_line(session, note, "GRAVADO", "10")
        purchase = await fiscal_document(session, period, side="RECIBIDO")
        await tax_line(session, purchase, "GRAVADO", "20")
        await tax_line(session, purchase, "TARIFA_CERO", "10")
        retention = await fiscal_document(session, period, side="RECIBIDO", kind="RETENCION")
        for kind, amount in [("IVA", "3"), ("RENTA", "4"), ("ISD", "5")]:
            session.add(
                FiscalRetention(
                    tenant_id=TENANT_A,
                    fiscal_document_id=retention.id,
                    kind=kind,
                    sri_code="1",
                    percentage=Decimal("1"),
                    base_amount=Decimal("100"),
                    retained_amount=Decimal(amount),
                )
            )
    report = await summary()
    value = report.months[0]
    assert not value.preliminary
    assert value.recorded.sales_base == Decimal("110.00")
    assert value.recorded.non_object_sales_base == Decimal("50.00")
    assert value.difference.sales_base == Decimal("0.00")
    assert value.recorded.net_base == Decimal("80.00")
    assert value.recorded.received_income_tax_withheld == Decimal("4.00")
    assert value.recorded.received_isd_withheld == Decimal("5.00")
    assert value.difference.received_iva_withheld == Decimal("2.00")
    assert value.difference.received_income_tax_withheld is None
    assert value.declared.net_base == Decimal("80.00")  # no retention deduction


@pytest.mark.parametrize("kind", ["FACTURA", "RETENCION"])
async def test_preliminary_evidence_does_not_create_known_zero_or_a_false_difference(kind):
    async with SessionFactory() as session, session.begin():
        period, _, _ = await filed_month(session, 1, captured(**{"419": "100", "609": "10"}))
        await fiscal_document(session, period, side="RECIBIDO", kind=kind, preliminary=True)
    value = (await summary()).months[0]
    assert value.preliminary
    assert value.document_count == 1
    assert value.recorded.sales_base is None
    assert value.recorded.received_iva_withheld is None
    assert value.difference.received_iva_withheld is None
    assert value.difference.net_base is None


async def test_tenant_year_and_historical_format_are_isolated():
    async with SessionFactory() as session, session.begin():
        await filed_month(session, 1, captured(**{"419": "100"}), tenant=TENANT_B)
        period, case, _ = await filed_month(session, 12, captured(**{"419": "999"}))
        period.year = 2024
        case.year = 2024
    a = await summary()
    b = await summary(TENANT_B)
    historical = await summary(year=2024)
    assert a.months[0].filing is None and a.months[11].filing is None
    assert 2024 in a.available_years and 2024 not in b.available_years
    assert b.months[0].declared.sales_base == Decimal("100")
    assert historical.months[11].filing is not None
    assert historical.months[11].declared.sales_base is None
    assert historical.months[11].limitations


async def test_api_uses_fiscal_year_enforces_scope_and_is_read_only(client):
    token = await token_for(client, "a@iaerp.local", TENANT_A, ["tax:read"])
    no_scope = await token_for(client, "a@iaerp.local", TENANT_A, ["invoices:read"])
    path = "/api/v1/tax/annual-summary"
    assert (await client.get(path)).status_code == 401
    assert (await client.get(path, headers=auth(no_scope))).status_code == 403
    for year in [1999, 2101, "invalid"]:
        assert (
            await client.get(path, headers=auth(token), params={"year": year})
        ).status_code == 422
    async with SessionFactory() as session:
        before = [
            await session.scalar(select(func.count()).select_from(model))
            for model in (TaxPeriod, TaxFormFieldMap, TaxReturnDraft, AuditEvent, OutboxEvent)
        ]
    response = await client.get(path, headers=auth(token))
    assert response.status_code == 200, response.text
    assert response.json()["year"] == 2026
    assert response.json()["months"][0]["declared"]["salesBase"] is None
    assert response.json()["mapping"]["fieldCodes"]["salesBase"] == ["419"]
    async with SessionFactory() as session:
        after = [
            await session.scalar(select(func.count()).select_from(model))
            for model in (TaxPeriod, TaxFormFieldMap, TaxReturnDraft, AuditEvent, OutboxEvent)
        ]
    assert after == before
