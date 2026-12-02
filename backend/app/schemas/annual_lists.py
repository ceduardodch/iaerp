"""Read-only annual list metadata, separate from fiscal and accounting reports."""

import uuid
from decimal import Decimal

from pydantic import Field

from app.schemas.base import APIModel
from app.schemas.billing import SalesDocumentRead
from app.schemas.payables import PayableRead


class AnnualCurrencyTotalRead(APIModel):
    currency: str
    count: int
    total: Decimal


class AnnualListMonthRead(APIModel):
    month: str
    count: int
    totals: list[AnnualCurrencyTotalRead]


class AnnualListRead(APIModel):
    year: int
    available_years: list[int]
    total_count: int
    totals: list[AnnualCurrencyTotalRead]
    months: list[AnnualListMonthRead]


class AnnualPurchaseListRead(AnnualListRead):
    linked_fiscal_document_ids: list[uuid.UUID] = Field(default_factory=list)


class AnnualInvoicePageRead(APIModel):
    items: list[SalesDocumentRead]
    next_cursor: str | None


class AnnualPayablePageRead(APIModel):
    items: list[PayableRead]
    next_cursor: str | None
