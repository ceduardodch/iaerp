"""Annual operational lists: complete totals, stable pages and tenant isolation."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import get_args

import pytest
from sqlalchemy import select

from app.core import timezones
from app.db.session import SessionFactory
from app.models.analytics import (
    AnalyticAssignment,
    AnalyticClassification,
    AnalyticClassificationValue,
)
from app.models.billing import SalesDocument
from app.models.payables import Payable, PayableInstallment, PayableMovement
from app.models.tax import FiscalDocument
from app.schemas.billing import DocumentStatus
from app.services import annual_lists
from tests.conftest import TENANT_A, TENANT_B
from tests.test_billing_api import auth, token_for
from tests.test_payables import _create_fiscal_purchase
from tests.test_receivables_service import _create_authorized_invoice_stub, _create_party

BIG_AMOUNT = Decimal("90071992547409.91")


@pytest.fixture(autouse=True)
def fiscal_year(monkeypatch):
    monkeypatch.setattr(annual_lists, "today_in_fiscal_timezone", lambda: date(2026, 12, 2))


async def invoices_dataset():
    async with SessionFactory() as session, session.begin():
        party = await _create_party(session, tenant_id=TENANT_A, suffix="annual-a")
        prior = await _create_authorized_invoice_stub(
            session,
            tenant_id=TENANT_A,
            party_id=party.id,
            total=Decimal("7.07"),
        )
        prior.issue_date = date(2025, 12, 31)
        rows = []
        specs = [("INVOICE", "DRAFT", Decimal("1.01"), date(2026, 7, 4))] * 105 + [
            ("CREDIT_NOTE", "AUTHORIZED", Decimal("3.02"), date(2026, 7, 4)),
            ("INVOICE", "VOIDED", Decimal("4.03"), date(2026, 7, 4)),
            ("INVOICE", "AUTHORIZED", BIG_AMOUNT, date(2026, 12, 31)),
            ("INVOICE", "AUTHORIZED", Decimal("9.09"), date(2026, 1, 1)),
            ("INVOICE", "AUTHORIZED", Decimal("8.08"), date(2027, 1, 1)),
            ("INVOICE", "FAILED", Decimal("99.99"), date(2026, 7, 4)),
        ]
        for index, (kind, status, amount, issued) in enumerate(specs):
            row = SalesDocument(
                tenant_id=TENANT_A,
                establishment_id=prior.establishment_id,
                emission_point_id=prior.emission_point_id,
                party_id=party.id,
                document_type=kind,
                sequential=f"{100000 + index:09}",
                issue_date=issued,
                status=status,
                currency="EUR" if index == 108 else "USD",
                subtotal=amount,
                tax_total=Decimal("0.00"),
                total=amount,
                fiscal_policy_version="synthetic-annual",
                archived_at=datetime.now(UTC) if index == 110 else None,
            )
            rows.append(row)
        session.add_all(rows)
        other = await _create_party(session, tenant_id=TENANT_B, suffix="annual-b")
        foreign = await _create_authorized_invoice_stub(
            session,
            tenant_id=TENANT_B,
            party_id=other.id,
            total=Decimal("999.99"),
        )
        foreign.issue_date = date(2023, 1, 1)
        await session.flush()
        return str(party.id), str(other.id), [str(item.id) for item in rows[:107]]


async def purchase_dataset():
    async with SessionFactory() as session, session.begin():
        supplier = await _create_party(session, tenant_id=TENANT_A, suffix="supplier-a")
        supplier.roles = ["SUPPLIER"]
        other_supplier = await _create_party(session, tenant_id=TENANT_A, suffix="supplier-b")
        other_supplier.roles = ["SUPPLIER"]
        specs = [(Decimal("1.01"), "OPEN", None, False)] * 105 + [
            (Decimal("10.02"), "VOID", Decimal("4.00"), False),
            (Decimal("100.00"), "OPEN", Decimal("50.00"), False),
            (Decimal("40.00"), "OPEN", Decimal("40.00"), False),
            (Decimal("30.00"), "PAID", Decimal("30.00"), True),
            (Decimal("5.00"), "OPEN", Decimal("7.00"), False),
        ]
        rows = []
        for index, (amount, status, payment, reverse) in enumerate(specs):
            confirmed = index in {105, 106, 108}
            row = Payable(
                tenant_id=TENANT_A,
                supplier_id=supplier.id if index <= 105 else other_supplier.id,
                supplier_name="Proveedor _%_ prueba" if index <= 105 else "Proveedor alterno",
                description=f"Compra sintética {index:03}",
                category="Servicios",
                document_type="INVOICE",
                document_number=f"001-001-{index:09}",
                issue_date=date(2026, 7, 4),
                due_date=date(2026, 8, 4),
                total=amount,
                currency="USD",
                status=status,
                tax_classification="DEDUCTIBLE_CONFIRMED"
                if confirmed
                else ("NON_DEDUCTIBLE" if index == 107 else "DEDUCTIBLE_PENDING_REVIEW"),
                internal_classification="REAL"
                if confirmed
                else ("DECLARATION_ONLY" if index == 107 else "PENDING_REVIEW"),
                evidence_status="NONE",
            )
            session.add(row)
            await session.flush()
            rows.append(row)
            installment = PayableInstallment(
                tenant_id=TENANT_A,
                payable_id=row.id,
                sequence=1,
                due_date=row.due_date,
                amount=amount,
            )
            session.add(installment)
            await session.flush()
            if payment is not None:
                movement = PayableMovement(
                    tenant_id=TENANT_A,
                    payable_id=row.id,
                    installment_id=installment.id,
                    movement_type="PAYMENT",
                    amount=payment,
                    effective_date=date(2026, 7, 5),
                    actor_id="synthetic-annual",
                )
                session.add(movement)
                await session.flush()
                if reverse:
                    session.add(
                        PayableMovement(
                            tenant_id=TENANT_A,
                            payable_id=row.id,
                            installment_id=installment.id,
                            movement_type="REVERSAL",
                            amount=payment,
                            effective_date=date(2026, 7, 6),
                            reversed_movement_id=movement.id,
                            actor_id="synthetic-annual",
                        )
                    )
        for issued, amount, tenant in [
            (date(2025, 12, 31), Decimal("7.07"), TENANT_A),
            (date(2027, 1, 1), Decimal("8.08"), TENANT_A),
            (date(2023, 1, 1), Decimal("999.99"), TENANT_B),
        ]:
            session.add(
                Payable(
                    tenant_id=tenant,
                    supplier_name="Proveedor histórico",
                    description="Compra de otro año",
                    category="Servicios",
                    document_type="OTHER",
                    issue_date=issued,
                    due_date=issued,
                    total=amount,
                    currency="USD",
                    status="OPEN",
                    tax_classification="DEDUCTIBLE_PENDING_REVIEW",
                    internal_classification="PENDING_REVIEW",
                    evidence_status="NONE",
                )
            )
        await session.flush()
        return str(supplier.id), str(other_supplier.id), [str(item.id) for item in rows]


async def all_month_pages(client, token, base, month, **filters):
    seen = []
    cursor = None
    for _ in range(10):
        params = {**filters, "limit": 100}
        if cursor is not None:
            params["cursor"] = cursor
        response = await client.get(f"{base}/{month}", params=params, headers=auth(token))
        assert response.status_code == 200, response.text
        page = response.json()
        seen.extend(page["items"])
        cursor = page["nextCursor"]
        if cursor is None:
            return seen
    pytest.fail("Cursor repeated or failed to reach the end of the monthly list")


async def test_invoice_annual_totals_are_complete_decimal_by_currency_and_pages_keep_nc_void(
    client,
):
    party, foreign_party, july_ids = await invoices_dataset()
    token = await token_for(client, "a@iaerp.local", TENANT_A, ["invoices:read"])
    base = "/api/v1/invoices/annual"
    response = await client.get(base, params={"year": 2026}, headers=auth(token))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["year"] == 2026 and data["totalCount"] == 109
    assert data["availableYears"] == [2027, 2026, 2025]
    assert data["totals"] == [
        {"currency": "EUR", "count": 1, "total": "9.09"},
        {"currency": "USD", "count": 108, "total": "90071992547523.01"},
    ]
    assert [item["month"] for item in data["months"]] == ["2026-12", "2026-07", "2026-01"]
    july = data["months"][1]
    assert july == {
        "month": "2026-07",
        "count": 107,
        "totals": [{"currency": "USD", "count": 107, "total": "113.10"}],
    }
    items = await all_month_pages(client, token, base, "2026-07")
    assert len(items) == len({item["id"] for item in items}) == 107
    assert {item["id"] for item in items} == set(july_ids)
    assert [(item["issueDate"], item["id"]) for item in items] == sorted(
        [(item["issueDate"], item["id"]) for item in items],
        reverse=True,
    )
    assert {item["type"] for item in items} == {"INVOICE", "CREDIT_NOTE"}
    assert {item["status"] for item in items} == {"DRAFT", "AUTHORIZED", "VOIDED"}
    assert all(
        "retentionTotal" in item and "analyticAssignments" in item and "lines" in item
        for item in items
    )
    for params, count, expected_total in [
        ({"status": "VOIDED"}, 1, "4.03"),
        ({"documentType": "CREDIT_NOTE"}, 1, "3.02"),
        ({"partyId": party, "status": "DRAFT"}, 105, "106.05"),
        ({"q": "900-900-000100105"}, 1, "3.02"),
        ({"currency": "EUR"}, 1, "9.09"),
    ]:
        result = await client.get(base, params={"year": 2026, **params}, headers=auth(token))
        assert result.status_code == 200, result.text
        result = result.json()
        assert result["totalCount"] == count
        assert result["totals"][0]["total"] == expected_total
        assert result["availableYears"] == [2027, 2026, 2025]
    empty = await client.get(
        base, params={"year": 2026, "partyId": foreign_party}, headers=auth(token)
    )
    assert empty.json()["totalCount"] == 0 and empty.json()["totals"] == []
    rows = await all_month_pages(client, token, base, "2026-01", currency="USD")
    assert rows == []


async def test_purchase_annual_complete_totals_public_status_and_filters_match_existing_rows(
    client,
):
    supplier, alternate, ids = await purchase_dataset()
    token = await token_for(client, "a@iaerp.local", TENANT_A, ["payables:read"])
    base = "/api/v1/payables/annual"
    response = await client.get(base, params={"year": 2026}, headers=auth(token))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["totalCount"] == 110
    assert data["availableYears"] == [2027, 2026, 2025]
    assert data["totals"] == [{"currency": "USD", "count": 110, "total": "281.05"}]
    items = await all_month_pages(client, token, base, "2026-07")
    assert len(items) == len({item["id"] for item in items}) == 110
    assert {item["id"] for item in items} == set(ids)
    assert all("analyticAssignments" in item and "paymentStatus" in item for item in items)
    for filters, count, total in [
        ({"status": "OPEN"}, 107, "236.05"),
        ({"status": "PARTIAL"}, 1, "100.00"),
        ({"status": "SETTLED"}, 2, "45.00"),
        ({"status": "VOIDED"}, 1, "0.00"),
        ({"partyId": supplier}, 106, "106.05"),
        ({"partyId": alternate}, 4, "175.00"),
        ({"q": "_%_"}, 106, "106.05"),
        (
            {
                "status": "OPEN",
                "taxClassification": "DEDUCTIBLE_CONFIRMED",
                "internalClassification": "REAL",
            },
            2,
            "130.00",
        ),
        (
            {"taxClassification": "NON_DEDUCTIBLE", "internalClassification": "DECLARATION_ONLY"},
            1,
            "40.00",
        ),
    ]:
        result = await client.get(base, params={"year": 2026, **filters}, headers=auth(token))
        assert result.status_code == 200, result.text
        result = result.json()
        assert result["totalCount"] == count, filters
        assert result["totals"] == [{"currency": "USD", "count": count, "total": total}], filters
        rows = await all_month_pages(client, token, base, "2026-07", **filters)
        assert len(rows) == count
        assert sum(
            (Decimal(row["total"]) for row in rows if row["status"] != "VOIDED"), Decimal("0.00")
        ) == Decimal(total)
    by_id = {row["id"]: row for row in items}
    assert by_id[ids[108]]["status"] == "OPEN"  # raw PAID, but its payment was reversed.
    assert by_id[ids[109]]["status"] == "SETTLED" and by_id[ids[109]]["openAmount"] == "0.00"


@pytest.mark.parametrize(
    "kind,scope", [("invoices", "invoices:read"), ("payables", "payables:read")]
)
async def test_year_boundary_change_empty_year_and_tenant_scope(client, kind, scope):
    if kind == "invoices":
        await invoices_dataset()
    else:
        await purchase_dataset()
    token_a = await token_for(client, "a@iaerp.local", TENANT_A, [scope])
    token_b = await token_for(client, "b@iaerp.local", TENANT_B, [scope])
    base = f"/api/v1/{kind}/annual"
    previous = await client.get(base, params={"year": 2025}, headers=auth(token_a))
    following = await client.get(base, params={"year": 2027}, headers=auth(token_a))
    assert previous.json()["totalCount"] == following.json()["totalCount"] == 1
    assert previous.json()["totals"][0]["total"] == "7.07"
    assert following.json()["totals"][0]["total"] == "8.08"
    assert [item["month"] for item in previous.json()["months"]] == ["2025-12"]
    assert [item["month"] for item in following.json()["months"]] == ["2027-01"]
    empty = (await client.get(base, params={"year": 2024}, headers=auth(token_a))).json()
    assert empty["totalCount"] == 0 and empty["totals"] == empty["months"] == []
    assert 2024 in empty["availableYears"]
    foreign = await client.get(
        base, params={"year": 2026, "tenant_id": str(TENANT_A)}, headers=auth(token_b)
    )
    assert foreign.json()["totalCount"] == 0
    assert 2025 not in foreign.json()["availableYears"]
    assert await all_month_pages(client, token_b, base, "2026-07") == []


@pytest.mark.parametrize(
    "kind,scope", [("invoices", "invoices:read"), ("payables", "payables:read")]
)
async def test_default_year_uses_guayaquil_even_when_utc_has_advanced(
    client, monkeypatch, kind, scope
):
    class BoundaryClock:
        @staticmethod
        def now(tz):
            assert tz == UTC
            return datetime(2027, 1, 1, 2, 30, tzinfo=UTC)

    monkeypatch.setattr(timezones, "datetime", BoundaryClock)
    monkeypatch.setattr(
        annual_lists, "today_in_fiscal_timezone", timezones.today_in_fiscal_timezone
    )
    token = await token_for(client, "a@iaerp.local", TENANT_A, [scope])
    response = await client.get(f"/api/v1/{kind}/annual", headers=auth(token))
    assert response.status_code == 200, response.text
    assert response.json()["year"] == 2026
    assert response.json()["availableYears"] == [2026]


@pytest.mark.parametrize(
    "kind,scope", [("invoices", "invoices:read"), ("payables", "payables:read")]
)
async def test_invalid_year_month_cursor_limit_and_permissions_are_rejected(client, kind, scope):
    base = f"/api/v1/{kind}/annual"
    token = await token_for(client, "a@iaerp.local", TENANT_A, [scope])
    denied = await token_for(client, "a@iaerp.local", TENANT_A, ["organization:read"])
    for path in (base, base + "/2026-07"):
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers=auth(denied))).status_code == 403
    for path, params in [
        (base, {"year": 0}),
        (base, {"year": 1999}),
        (base, {"year": 2101}),
        (base, {"year": 10000}),
        (base + "/2026-13", {}),
        (base + "/1999-12", {}),
        (base + "/2101-01", {}),
        (base + "/0000-01", {}),
        (base + "/2026-07", {"cursor": "invalid"}),
        (base + "/2026-07", {"cursor": "2025-07-01:" + str(uuid.uuid4())}),
        (base + "/2026-07", {"limit": 101}),
        (base + "/2026-07", {"limit": 0}),
    ]:
        response = await client.get(path, params=params, headers=auth(token))
        assert response.status_code == 422, (path, params, response.text)


async def analytic_values(session, tenant):
    values = []
    for number in (1, 2):
        classification = AnalyticClassification(
            tenant_id=tenant,
            code=f"ANNUAL{number}",
            name=f"Dimensión {number}",
            max_depth=1,
        )
        session.add(classification)
        await session.flush()
        value = AnalyticClassificationValue(
            tenant_id=tenant,
            classification_id=classification.id,
            code="VALUE",
            name=f"Valor {number}",
        )
        session.add(value)
        await session.flush()
        values.append(value)
    return values


@pytest.mark.parametrize(
    "kind,scope,target",
    [
        ("invoices", "invoices:read", "SALES_DOCUMENT"),
        ("payables", "payables:read", "PAYABLE"),
    ],
)
async def test_analytic_filter_matches_all_values_without_duplicate_totals_or_cross_tenant(
    client,
    kind,
    scope,
    target,
):
    async with SessionFactory() as session, session.begin():
        values = await analytic_values(session, TENANT_A)
        foreign_values = await analytic_values(session, TENANT_B)
        party = await _create_party(session, tenant_id=TENANT_A, suffix="analytic-annual")
        documents = []
        for index, amount in enumerate((Decimal("11.11"), Decimal("22.22"))):
            if kind == "invoices":
                doc = await _create_authorized_invoice_stub(
                    session,
                    tenant_id=TENANT_A,
                    party_id=party.id,
                    total=amount,
                )
            else:
                doc = Payable(
                    tenant_id=TENANT_A,
                    supplier_id=party.id,
                    description="Compra etiquetada",
                    issue_date=date(2026, 7, 4),
                    due_date=date(2026, 8, 4),
                    total=amount,
                )
                session.add(doc)
                await session.flush()
            documents.append(doc)
            for value in values[: index + 1]:
                session.add(
                    AnalyticAssignment(
                        tenant_id=TENANT_A,
                        target_type=target,
                        target_id=doc.id,
                        classification_id=value.classification_id,
                        value_id=value.id,
                        path_snapshot=[{"id": str(value.id), "name": value.name}],
                    )
                )
        await session.flush()
        value_ids, foreign_id = [str(item.id) for item in values], str(foreign_values[0].id)
        matched_id = str(documents[1].id)
    token = await token_for(client, "a@iaerp.local", TENANT_A, [scope])
    base = f"/api/v1/{kind}/annual"
    params = [
        ("year", "2026"),
        ("analyticValueId", value_ids[0]),
        ("analyticValueId", value_ids[1]),
    ]
    response = await client.get(base, params=params, headers=auth(token))
    assert response.status_code == 200, response.text
    assert response.json()["totalCount"] == 1
    assert response.json()["totals"] == [{"currency": "USD", "count": 1, "total": "22.22"}]
    rows = await all_month_pages(client, token, base, "2026-07", analyticValueId=value_ids)
    assert [row["id"] for row in rows] == [matched_id]
    assert len(rows[0]["analyticAssignments"]) == 2
    foreign = await client.get(
        base, params={"year": 2026, "analyticValueId": foreign_id}, headers=auth(token)
    )
    assert foreign.json()["totalCount"] == 0


async def test_invoice_annual_preserves_every_visible_status_not_only_authorized(client):
    statuses = get_args(DocumentStatus)
    async with SessionFactory() as session, session.begin():
        party = await _create_party(session, tenant_id=TENANT_A, suffix="all-states")
        for status in statuses:
            doc = await _create_authorized_invoice_stub(
                session,
                tenant_id=TENANT_A,
                party_id=party.id,
                total=Decimal("0.10"),
            )
            doc.status = status
    token = await token_for(client, "a@iaerp.local", TENANT_A, ["invoices:read"])
    base = "/api/v1/invoices/annual"
    overview = await client.get(base, params={"year": 2026}, headers=auth(token))
    assert overview.status_code == 200, overview.text
    assert overview.json()["totalCount"] == len(statuses) == 11
    assert overview.json()["totals"] == [{"currency": "USD", "count": 11, "total": "1.10"}]
    items = await all_month_pages(client, token, base, "2026-07")
    assert {item["status"] for item in items} == set(statuses)


@pytest.mark.parametrize(
    "kind,scope", [("invoices", "invoices:read"), ("payables", "payables:read")]
)
async def test_available_years_never_offer_unqueryable_years(client, kind, scope):
    async with SessionFactory() as session, session.begin():
        party = await _create_party(session, tenant_id=TENANT_A, suffix="year-range")
        for year in (1999, 2000, 2100, 2101):
            if kind == "invoices":
                row = await _create_authorized_invoice_stub(
                    session,
                    tenant_id=TENANT_A,
                    party_id=party.id,
                    total=Decimal("1.01"),
                )
                row.issue_date = date(year, 1, 1)
            else:
                session.add(
                    Payable(
                        tenant_id=TENANT_A,
                        description="Compra de rango de años",
                        issue_date=date(year, 1, 1),
                        due_date=date(year, 1, 1),
                        total=Decimal("1.01"),
                    )
                )
    token = await token_for(client, "a@iaerp.local", TENANT_A, [scope])
    response = await client.get(f"/api/v1/{kind}/annual", headers=auth(token))
    assert response.status_code == 200, response.text
    assert response.json()["availableYears"] == [2100, 2026, 2000]
    assert response.json()["totalCount"] == 0


async def test_purchase_links_follow_fiscal_year_and_ignore_party_filters_or_payable_year(client):
    supplier, alternate, ids = await purchase_dataset()
    first = await _create_fiscal_purchase(sequential="870001", issue_date=date(2026, 7, 4))
    cancelled = await _create_fiscal_purchase(sequential="870002", issue_date=date(2026, 7, 4))
    previous = await _create_fiscal_purchase(sequential="870003", issue_date=date(2025, 12, 31))
    async with SessionFactory() as session, session.begin():
        open_row = await session.get(Payable, uuid.UUID(ids[0]))
        open_row.fiscal_document_id = first
        open_row.issue_date = date(2025, 12, 31)  # Fiscal 2026, existing account in 2025.
        voided_row = await session.get(Payable, uuid.UUID(ids[105]))
        voided_row.fiscal_document_id = cancelled
        voided_row.supplier_id = uuid.UUID(alternate)
        old_row = await session.scalar(
            select(Payable).where(
                Payable.tenant_id == TENANT_A,
                Payable.issue_date == date(2025, 12, 31),
            )
        )
        old_row.fiscal_document_id = previous
        old_row.issue_date = date(2026, 1, 1)  # Fiscal 2025, account date in 2026.
        foreign = FiscalDocument(
            tenant_id=TENANT_B,
            direction="RECIBIDO",
            doc_type="FACTURA",
            access_key="870004".zfill(49),
            authorization_number="870004".zfill(49),
            issue_date=date(2026, 7, 4),
            establishment_code="001",
            emission_point_code="001",
            sequential="000870004",
            counterparty_identification="1799999999002",
            counterparty_name="Proveedor sintético externo",
            subtotal=Decimal("1.01"),
            tax_total=Decimal("0.00"),
            total=Decimal("1.01"),
            payment_methods=[],
            is_preliminary=False,
        )
        session.add(foreign)
        await session.flush()
        session.add(
            Payable(
                tenant_id=TENANT_B,
                fiscal_document_id=foreign.id,
                description="Compra de otra empresa",
                issue_date=date(2026, 7, 4),
                due_date=date(2026, 8, 4),
                total=Decimal("1.01"),
            )
        )
    token = await token_for(client, "a@iaerp.local", TENANT_A, ["payables:read"])
    base = "/api/v1/payables/annual"
    response = await client.get(
        base,
        headers=auth(token),
        params={
            "year": 2026,
            "status": "SETTLED",
            "q": "no coincide con ninguna compra",
            "taxClassification": "NON_DEDUCTIBLE",
            "internalClassification": "DECLARATION_ONLY",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["totalCount"] == 0
    assert set(response.json()["linkedFiscalDocumentIds"]) == {str(first), str(cancelled)}
    own = await client.get(base, headers=auth(token), params={"year": 2026, "partyId": supplier})
    assert set(own.json()["linkedFiscalDocumentIds"]) == {str(first), str(cancelled)}
    assert own.json()["totalCount"] == 104
    other = await client.get(base, headers=auth(token), params={"year": 2026, "partyId": alternate})
    assert set(other.json()["linkedFiscalDocumentIds"]) == {str(first), str(cancelled)}
    assert other.json()["totalCount"] == 5
    old_fiscal_year = await client.get(base, headers=auth(token), params={"year": 2025})
    assert old_fiscal_year.json()["linkedFiscalDocumentIds"] == [str(previous)]
