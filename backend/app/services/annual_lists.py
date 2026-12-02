"""Complete, filtered document totals and bounded monthly list pages.

These are operational list totals: invoices retain positive credit-note amounts
and every visible status; purchases contribute zero when voided. They never
change fiscal calculations, balances or the existing mobile read contracts.
"""

import re
import uuid
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Select, case, extract, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import Subquery

from app.core.auth import AuthContext
from app.core.timezones import today_in_fiscal_timezone
from app.models.analytics import AnalyticAssignment
from app.models.billing import SalesDocument
from app.models.masters import EmissionPoint, Establishment, Party
from app.models.payables import Payable, PayableMovement
from app.models.tax import FiscalDocument
from app.schemas.annual_lists import (
    AnnualCurrencyTotalRead,
    AnnualInvoicePageRead,
    AnnualListMonthRead,
    AnnualListRead,
    AnnualPayablePageRead,
    AnnualPurchaseListRead,
)
from app.services import billing, payables

ZERO = Decimal("0.00")
MIN_LIST_YEAR = 2000
MAX_LIST_YEAR = 2100


@dataclass(frozen=True)
class InvoiceListFilters:
    query: str | None = None
    status: str | None = None
    party_id: uuid.UUID | None = None
    document_type: str | None = None
    analytic_value_ids: tuple[uuid.UUID, ...] = ()
    currency: str | None = None


@dataclass(frozen=True)
class PurchaseListFilters:
    query: str | None = None
    status: str | None = None
    party_id: uuid.UUID | None = None
    tax_classification: str | None = None
    internal_classification: str | None = None
    analytic_value_ids: tuple[uuid.UUID, ...] = ()
    currency: str | None = None


def _analytic_targets(
    tenant_id: uuid.UUID,
    target_type: str,
    value_ids: tuple[uuid.UUID, ...],
) -> Select[Any]:
    required = set(value_ids)
    return (
        select(AnalyticAssignment.target_id)
        .where(
            AnalyticAssignment.tenant_id == tenant_id,
            AnalyticAssignment.target_type == target_type,
            AnalyticAssignment.value_id.in_(required),
        )
        .group_by(AnalyticAssignment.target_id)
        .having(func.count(func.distinct(AnalyticAssignment.value_id)) == len(required))
    )


def _invoice_rows(tenant_id: uuid.UUID, filters: InvoiceListFilters) -> Subquery:
    statement = select(
        SalesDocument.id,
        SalesDocument.issue_date,
        SalesDocument.total,
        SalesDocument.currency,
        SalesDocument.total.label("list_amount"),
    ).where(SalesDocument.tenant_id == tenant_id, SalesDocument.archived_at.is_(None))
    if filters.party_id is not None:
        statement = statement.where(SalesDocument.party_id == filters.party_id)
    if filters.document_type is not None:
        statement = statement.where(SalesDocument.document_type == filters.document_type)
    if filters.status is not None:
        statement = statement.where(SalesDocument.status == filters.status)
    if filters.currency is not None:
        statement = statement.where(SalesDocument.currency == filters.currency)
    if filters.analytic_value_ids:
        statement = statement.where(
            SalesDocument.id.in_(
                _analytic_targets(
                    tenant_id,
                    "SALES_DOCUMENT",
                    filters.analytic_value_ids,
                )
            )
        )
    if filters.query and (term := filters.query.strip()):
        number = re.fullmatch(r"([0-9]{3})-([0-9]{3})-([0-9]{9})", term)
        if number:
            statement = (
                statement.join(
                    Establishment,
                    Establishment.id == SalesDocument.establishment_id,
                )
                .join(EmissionPoint, EmissionPoint.id == SalesDocument.emission_point_id)
                .where(
                    Establishment.tenant_id == tenant_id,
                    EmissionPoint.tenant_id == tenant_id,
                    Establishment.code == number[1],
                    EmissionPoint.code == number[2],
                    SalesDocument.sequential == number[3],
                )
            )
        else:
            term = term.lower()
            customer = select(Party.id).where(
                Party.tenant_id == tenant_id,
                func.lower(Party.name).contains(term, autoescape=True),
            )
            statement = statement.where(
                or_(
                    func.lower(SalesDocument.sequential).contains(term, autoescape=True),
                    func.lower(SalesDocument.access_key).contains(term, autoescape=True),
                    SalesDocument.party_id.in_(customer),
                )
            )
    return statement.subquery()


def _purchase_rows(tenant_id: uuid.UUID, filters: PurchaseListFilters) -> Subquery:
    # Match payables.to_read: ignore reversals and the original movement they
    # reverse; derive public status from the remaining applied amount.
    applied = (
        select(PayableMovement.payable_id, func.sum(PayableMovement.amount).label("applied"))
        .where(
            PayableMovement.tenant_id == tenant_id,
            PayableMovement.movement_type != "REVERSAL",
            PayableMovement.id.not_in(payables._reversed_movement_ids(tenant_id)),
        )
        .group_by(PayableMovement.payable_id)
        .subquery()
    )
    difference = Payable.total - func.coalesce(applied.c.applied, ZERO)
    open_amount = case((difference > ZERO, difference), else_=ZERO)
    public_status = case(
        (Payable.status == "VOID", "VOIDED"),
        (open_amount == ZERO, "SETTLED"),
        (open_amount < Payable.total, "PARTIAL"),
        else_="OPEN",
    )
    statement = (
        select(
            Payable.id,
            Payable.issue_date,
            Payable.total,
            Payable.currency,
            case((Payable.status == "VOID", ZERO), else_=Payable.total).label("list_amount"),
        )
        .outerjoin(applied, applied.c.payable_id == Payable.id)
        .where(Payable.tenant_id == tenant_id)
    )
    if filters.party_id is not None:
        statement = statement.where(Payable.supplier_id == filters.party_id)
    if filters.status in {"OPEN", "UNPAID"}:
        statement = statement.where(public_status.in_(["OPEN", "PARTIAL"]))
    elif filters.status is not None:
        statement = statement.where(public_status == filters.status)
    if filters.tax_classification is not None:
        statement = statement.where(Payable.tax_classification == filters.tax_classification)
    if filters.internal_classification is not None:
        statement = statement.where(
            Payable.internal_classification == filters.internal_classification
        )
    if filters.currency is not None:
        statement = statement.where(Payable.currency == filters.currency)
    if filters.analytic_value_ids:
        statement = statement.where(
            Payable.id.in_(
                _analytic_targets(
                    tenant_id,
                    "PAYABLE",
                    filters.analytic_value_ids,
                )
            )
        )
    if filters.query and (term := filters.query.strip().lower()):
        haystack = (
            func.coalesce(Payable.supplier_name, "")
            + " "
            + Payable.description
            + " "
            + func.coalesce(Payable.document_number, "")
            + " "
            + Payable.category
        )
        statement = statement.where(func.lower(haystack).contains(term, autoescape=True))
    return statement.subquery()


def _year_bounds(year: int | None) -> tuple[int, date, date]:
    selected = year if year is not None else today_in_fiscal_timezone().year
    if not MIN_LIST_YEAR <= selected <= MAX_LIST_YEAR:
        raise HTTPException(422, "Invalid document year")
    return selected, date(selected, 1, 1), date(selected, 12, 31)


async def _summary(
    session: AsyncSession,
    *,
    rows: Subquery,
    years: Select[Any],
    year: int | None,
) -> AnnualListRead:
    selected, start, end = _year_bounds(year)
    available = {
        int(value)
        for value in (await session.scalars(years)).all()
        if MIN_LIST_YEAR <= int(value) <= MAX_LIST_YEAR
    }
    available.update({today_in_fiscal_timezone().year, selected})
    month = extract("month", rows.c.issue_date)
    grouped = (
        await session.execute(
            select(month, rows.c.currency, func.count(), func.sum(rows.c.list_amount))
            .where(rows.c.issue_date.between(start, end))
            .group_by(month, rows.c.currency)
            .order_by(month.desc(), rows.c.currency)
        )
    ).all()
    totals: dict[str, AnnualCurrencyTotalRead] = {}
    months: dict[int, list[AnnualCurrencyTotalRead]] = {}
    for month_number, currency, count, total in grouped:
        item = AnnualCurrencyTotalRead(currency=currency, count=count, total=total)
        months.setdefault(int(month_number), []).append(item)
        accumulated = totals.setdefault(
            currency,
            AnnualCurrencyTotalRead(
                currency=currency,
                count=0,
                total=ZERO,
            ),
        )
        accumulated.count += count
        accumulated.total += total
    return AnnualListRead(
        year=selected,
        available_years=sorted(available, reverse=True),
        total_count=sum(item.count for item in totals.values()),
        totals=[totals[currency] for currency in sorted(totals)],
        months=[
            AnnualListMonthRead(
                month=f"{selected:04}-{number:02}",
                count=sum(item.count for item in items),
                totals=items,
            )
            for number, items in months.items()
        ],
    )


def _page(
    rows: Subquery,
    month: str,
    cursor: str | None,
    limit: int,
) -> Select[Any]:
    if not 1 <= limit <= 100:
        raise HTTPException(422, "Invalid document page size")
    try:
        start = date.fromisoformat(month + "-01")
        if not MIN_LIST_YEAR <= start.year <= MAX_LIST_YEAR:
            raise ValueError
        end = start.replace(day=monthrange(start.year, start.month)[1])
    except ValueError as exc:
        raise HTTPException(422, "Invalid document month") from exc
    statement = select(rows.c.id).where(rows.c.issue_date.between(start, end))
    if cursor is not None:
        try:
            last_date, last_id = cursor.split(":")
            cursor_date, cursor_id = date.fromisoformat(last_date), uuid.UUID(last_id)
            if not start <= cursor_date <= end:
                raise ValueError
        except ValueError as exc:
            raise HTTPException(422, "Invalid document cursor") from exc
        statement = statement.where(tuple_(rows.c.issue_date, rows.c.id) < (cursor_date, cursor_id))
    return statement.order_by(rows.c.issue_date.desc(), rows.c.id.desc()).limit(limit + 1)


async def invoice_summary(
    session: AsyncSession,
    context: AuthContext,
    *,
    year: int | None,
    filters: InvoiceListFilters,
) -> AnnualListRead:
    years = (
        select(extract("year", SalesDocument.issue_date))
        .where(
            SalesDocument.tenant_id == context.tenant_id,
            SalesDocument.archived_at.is_(None),
        )
        .distinct()
    )
    return await _summary(
        session,
        rows=_invoice_rows(context.tenant_id, filters),
        years=years,
        year=year,
    )


async def purchase_summary(
    session: AsyncSession,
    context: AuthContext,
    *,
    year: int | None,
    filters: PurchaseListFilters,
) -> AnnualPurchaseListRead:
    years = (
        select(extract("year", Payable.issue_date))
        .where(
            Payable.tenant_id == context.tenant_id,
        )
        .distinct()
    )
    summary = await _summary(
        session,
        rows=_purchase_rows(context.tenant_id, filters),
        years=years,
        year=year,
    )
    _, start, end = _year_bounds(summary.year)
    links = (
        select(Payable.fiscal_document_id)
        .join(FiscalDocument, FiscalDocument.id == Payable.fiscal_document_id)
        .where(
            Payable.tenant_id == context.tenant_id,
            FiscalDocument.tenant_id == context.tenant_id,
            FiscalDocument.issue_date.between(start, end),
        )
    )
    # This proves association for the complete fiscal-year inbox, independently
    # of payable dates, supplier filters and collapsed pages. A corrected fiscal
    # date can belong to a different year from its existing payable account.
    linked_ids = [
        item
        for item in (
            await session.scalars(links.distinct().order_by(Payable.fiscal_document_id))
        ).all()
        if item is not None
    ]
    return AnnualPurchaseListRead(
        **summary.model_dump(),
        linked_fiscal_document_ids=linked_ids,
    )


async def invoice_month_page(
    session: AsyncSession,
    context: AuthContext,
    *,
    month: str,
    filters: InvoiceListFilters,
    cursor: str | None,
    limit: int,
) -> AnnualInvoicePageRead:
    ids = list(
        await session.scalars(
            _page(_invoice_rows(context.tenant_id, filters), month, cursor, limit)
        )
    )
    documents = list(
        await session.scalars(
            select(SalesDocument)
            .where(
                SalesDocument.tenant_id == context.tenant_id,
                SalesDocument.id.in_(ids[:limit]),
            )
            .order_by(SalesDocument.issue_date.desc(), SalesDocument.id.desc())
        )
    )
    items = [await billing.to_sales_document_read(session, context, doc) for doc in documents]
    next_cursor = f"{items[-1].issue_date}:{items[-1].id}" if len(ids) > limit else None
    return AnnualInvoicePageRead(items=items, next_cursor=next_cursor)


async def purchase_month_page(
    session: AsyncSession,
    context: AuthContext,
    *,
    month: str,
    filters: PurchaseListFilters,
    cursor: str | None,
    limit: int,
) -> AnnualPayablePageRead:
    ids = list(
        await session.scalars(
            _page(_purchase_rows(context.tenant_id, filters), month, cursor, limit)
        )
    )
    documents = list(
        await session.scalars(
            select(Payable)
            .where(
                Payable.tenant_id == context.tenant_id,
                Payable.id.in_(ids[:limit]),
            )
            .order_by(Payable.issue_date.desc(), Payable.id.desc())
        )
    )
    items = [
        await payables.to_read(session, tenant_id=context.tenant_id, payable=doc)
        for doc in documents
    ]
    next_cursor = f"{items[-1].issue_date}:{items[-1].id}" if len(ids) > limit else None
    return AnnualPayablePageRead(items=items, next_cursor=next_cursor)
