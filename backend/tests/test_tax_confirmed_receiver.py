"""Un rechazo por receptor confirmado tiene distinto alcance que un error de recuperación."""

from datetime import date
from decimal import Decimal

from app.db.session import SessionFactory
from app.models.payables import Payable
from app.models.tax import FiscalDocument, TaxPeriod, TaxXmlRecoveryItem, TaxXmlRecoveryJob
from app.services.tax.document_scope import RECEIVER_MISMATCH
from app.services.tax.iva import compute_iva
from app.services.tax.monthly_summary import read_monthly_summary
from app.services.tax.reporting import dashboard_tax_report, list_purchases
from tests.conftest import TENANT_A
from tests.test_tax_due_dates import context_for
from tests.test_tax_xml_recovery import _auth, _token


async def test_confirmed_mismatch_excluded_from_month_and_year_generic_errors_stay(client):
    context = context_for(TENANT_A)
    issue_date = date(2026, 11, 11)
    async with SessionFactory() as session, session.begin():
        period = TaxPeriod(tenant_id=TENANT_A, year=2026, month=11, obligation_type="IVA")
        session.add(period)
        await session.flush()
        job = TaxXmlRecoveryJob(
            tenant_id=TENANT_A,
            tax_period_id=period.id,
            status="COMPLETED",
            requested_by_actor_type="USER",
            requested_by_actor_id="test",
        )
        session.add(job)
        await session.flush()
        for amount, reason in [(Decimal("500"), RECEIVER_MISMATCH), (Decimal("15"), None)]:
            doc = FiscalDocument(
                tenant_id=TENANT_A,
                tax_period_id=period.id,
                doc_type="FACTURA",
                direction="RECIBIDO",
                issue_date=issue_date,
                subtotal=amount,
                total=amount,
                is_preliminary=True,
            )
            session.add(doc)
            await session.flush()
            session.add(
                TaxXmlRecoveryItem(
                    tenant_id=TENANT_A,
                    job_id=job.id,
                    fiscal_document_id=doc.id,
                    status="FAILED",
                    failure_reason=reason,
                )
            )
            session.add(
                Payable(
                    tenant_id=TENANT_A,
                    fiscal_document_id=doc.id,
                    description="Factura de prueba",
                    issue_date=issue_date,
                    due_date=issue_date,
                    total=amount,
                )
            )
            if reason:
                blocked_id = doc.id
            else:
                unknown_id = doc.id
        await session.flush()
        iva = await compute_iva(session, context, period=period)
        assert (iva.document_count, iva.pending_purchase_count, iva.pending_purchase_total) == (
            1,
            1,
            Decimal("15"),
        )
        summary = await read_monthly_summary(
            session, context, year=2026, start_month=11, end_month=11
        )
        month = summary.months[0]
        assert month.document_count == 1
        assert month.recorded.document_purchases_subtotal == Decimal("15")
        assert month.classified_purchases.pending_review_purchases_base == Decimal("15")
        annual = (await dashboard_tax_report(session, context, as_of=issue_date, months=1)).annual
        assert annual.documented_purchases_base == Decimal("15")
        assert annual.internal_pending_expenses_total == Decimal("15")
        assert annual.internal_pending_expense_count == 1
        assert any("1 cuenta(s) por pagar" in note for note in annual.limitations)
        purchases = await list_purchases(session, context, year=2026, month=11)
        assert [purchase.id for purchase in purchases] == [unknown_id]
        period_id = period.id

    token = await _token(client)
    docs = await client.get(f"/api/v1/tax/periods/{period_id}/documents", headers=_auth(token))
    assert docs.status_code == 200
    assert [doc["id"] for doc in docs.json()] == [str(unknown_id)]
    detail = await client.get(f"/api/v1/tax/documents/{blocked_id}/dossier", headers=_auth(token))
    assert detail.status_code == 404

    # A subsequent verified XML supersedes the old preliminary observation.
    async with SessionFactory() as session, session.begin():
        doc = await session.get(FiscalDocument, blocked_id)
        doc.is_preliminary = False
        await session.flush()
        assert len(await list_purchases(session, context, year=2026, month=11)) == 2
