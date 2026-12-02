"""Annual filed IVA bases, separate recorded comparison and explicit coverage."""

from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field

from app.schemas.base import APIModel
from app.schemas.regulatory import DeclaredAmount


class _ReadModel(APIModel):
    model_config = ConfigDict(extra="forbid")


class TaxAnnualAmountsRead(_ReadModel):
    sales_base: Decimal | None = None
    purchases_taxed_base: Decimal | None = None
    purchases_untaxed_base: Decimal | None = None
    net_base: Decimal | None = None
    received_iva_withheld: Decimal | None = None
    emitted_iva_withheld100: Decimal | None = None
    received_income_tax_withheld: Decimal | None = None
    received_isd_withheld: Decimal | None = None
    non_object_sales_base: Decimal | None = None


class TaxAnnualCoverageRead(_ReadModel):
    amount: Decimal | None
    known_amount: Decimal | None
    known_months: int = Field(ge=0, le=12)


class TaxAnnualTotalsRead(_ReadModel):
    sales_base: TaxAnnualCoverageRead
    purchases_taxed_base: TaxAnnualCoverageRead
    purchases_untaxed_base: TaxAnnualCoverageRead
    net_base: TaxAnnualCoverageRead
    received_iva_withheld: TaxAnnualCoverageRead
    emitted_iva_withheld100: TaxAnnualCoverageRead
    received_income_tax_withheld: TaxAnnualCoverageRead
    received_isd_withheld: TaxAnnualCoverageRead
    non_object_sales_base: TaxAnnualCoverageRead


class TaxAnnualFilingRead(_ReadModel):
    id: UUID
    case_id: UUID
    version: int
    filed_on: date
    declaration_document_id: UUID
    fields: list[DeclaredAmount]


class TaxAnnualMonthRead(_ReadModel):
    month: int = Field(ge=1, le=12)
    period_id: UUID | None
    period_status: str | None
    filing: TaxAnnualFilingRead | None
    declared: TaxAnnualAmountsRead
    recorded: TaxAnnualAmountsRead
    difference: TaxAnnualAmountsRead
    document_count: int
    preliminary: bool
    limitations: list[str]


class TaxAnnualComparisonTotalsRead(_ReadModel):
    declared: TaxAnnualTotalsRead
    recorded: TaxAnnualTotalsRead
    difference: TaxAnnualTotalsRead


class TaxAnnualMappingRead(_ReadModel):
    version: str
    source_url: str
    verified_from_year: int
    field_codes: dict[str, list[str]]


class TaxAnnualSummaryRead(_ReadModel):
    year: int = Field(ge=2000, le=2100)
    currency: Literal["USD"] = "USD"
    available_years: list[int]
    months: list[TaxAnnualMonthRead] = Field(min_length=12, max_length=12)
    totals: TaxAnnualComparisonTotalsRead
    mapping: TaxAnnualMappingRead
    limitations: list[str]
