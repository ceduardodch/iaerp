"""Schemas del modulo tributario (ver ``docs/adrs/0012-tax-module-scope.md``)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import AliasChoices, ConfigDict, Field, field_validator

from app.schemas.base import APIModel
from app.schemas.masters import AnalyticAssignmentRead


class TaxPeriodRead(APIModel):
    id: uuid.UUID
    year: int
    month: int
    obligation_type: str
    status: str
    due_date: date | None = None
    notes: str | None = None


class TaxPeriodCreate(APIModel):
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    obligation_type: str = Field(pattern="^(IVA|ATS|RDEP|RENTA|ADI)$")
    due_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)


class TaxPeriodStatusUpdate(APIModel):
    target_status: str = Field(pattern="^(LISTO_DECLARAR|DECLARADO)$")
    confirmed: bool
    external_filing_evidence_id: uuid.UUID | None = None


class TaxEvidenceRead(APIModel):
    id: uuid.UUID
    tax_period_id: uuid.UUID | None = None
    filename: str
    file_type: str
    sha256: str
    size_bytes: int
    origin: str
    uploaded_at: datetime
    processing_notes: str | None = None
    # true cuando el archivo ya existia (mismo hash) y no se volvio a guardar.
    duplicate: bool = False


class IngestResultRead(APIModel):
    created: int
    updated: int
    skipped: int
    preliminary: int
    notes: list[str]


class ReceivedReportsProcess(APIModel):
    """Reportes mensuales que el flujo local ya subio como evidencia."""

    model_config = ConfigDict(extra="forbid")

    evidence_ids: list[uuid.UUID] = Field(min_length=1, max_length=5)
    report_year: int = Field(ge=2000, le=2100)
    report_month: int = Field(ge=1, le=12)


class ReceivedReportsPreflight(APIModel):
    """RUC que el ejecutor leyó del acceso al portal SRI."""

    model_config = ConfigDict(extra="forbid")

    expected_ruc: str = Field(pattern=r"^\d{13}$")


class ReceivedReportsProcessRead(APIModel):
    """Resumen seguro: no devuelve claves de acceso ni contenido fiscal."""

    model_config = ConfigDict(extra="forbid")

    report_year: int
    report_month: int
    evidence_count: int
    listed_rows: int
    document_types: dict[str, int]
    created: int
    updated: int
    skipped: int
    preliminary: int
    recovery_job: "TaxXmlRecoveryJobRead"


class TaxLoadErrorRead(APIModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    source: str
    stage: str
    error_code: str
    message: str
    error_type: str
    correlation_id: uuid.UUID
    http_status: int | None = None
    attempt: int | None = None
    evidence_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    period_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    created_at: datetime


class TaxXmlRecoveryItemRead(APIModel):
    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID = Field(
        validation_alias=AliasChoices("documentId", "fiscal_document_id"),
        serialization_alias="documentId",
    )
    status: str
    failure_reason: str | None = None


class TaxXmlRecoveryJobRead(APIModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    tax_period_id: uuid.UUID
    status: str
    total_count: int
    processed_count: int
    recovered_count: int
    unavailable_count: int
    failed_count: int
    blocked_receiver_count: int = 0
    items: list[TaxXmlRecoveryItemRead]
    started_at: datetime | None = None
    completed_at: datetime | None = None


class DossierIsdLineRead(APIModel):
    sri_code: str
    base_amount: Decimal
    percentage: Decimal
    retained_amount: Decimal


class DossierRetentionRead(APIModel):
    access_key: str | None = None
    issue_date: date
    issuer_name: str | None = None
    iva_amount: Decimal
    income_tax_amount: Decimal
    isd_lines: list[DossierIsdLineRead]


class DossierMovementRead(APIModel):
    movement_type: str
    amount: Decimal
    occurred_at: datetime
    reference: str | None = None
    # Presente cuando el cobro vino de la conciliación del extracto bancario.
    bank_reference: str | None = None


class DocumentDossierRead(APIModel):
    """Historia completa del comprobante: retenciones, cobros y saldo."""

    document_id: uuid.UUID
    doc_type: str
    direction: str
    is_issued_purchase: bool = False
    access_key: str | None = None
    issue_date: date
    counterparty_name: str | None = None
    total: Decimal
    payment_methods: list[str]
    retentions: list[DossierRetentionRead]
    movements: list[DossierMovementRead]
    receivable_id: uuid.UUID | None = None
    receivable_status: str | None = None
    retained_iva: Decimal
    retained_income_tax: Decimal
    retained_isd: Decimal
    collected_amount: Decimal
    outstanding_amount: Decimal
    # total − retención IVA − retención renta
    expected_net: Decimal
    net_difference: Decimal
    notes: list[str]


class BulkItemRead(APIModel):
    """Una entrada del lote, ya clasificada por su contenido."""

    filename: str
    # Nombre del ZIP del que salió, si vino dentro de uno.
    source_archive: str | None = None
    status: str
    doc_type: str | None = None
    direction: str | None = None
    access_key: str | None = None
    issue_date: date | None = None
    # Periodo destino, calculado con la fecha real de emisión.
    period_year: int | None = None
    period_month: int | None = None
    counterparty_identification: str | None = None
    counterparty_name: str | None = None
    total: Decimal | None = None
    is_retention: bool = False
    error: str | None = None


class BulkResultRead(APIModel):
    """Resultado del previo o de la carga confirmada."""

    items: list[BulkItemRead]
    created: int
    updated: int
    duplicates: int
    errors: int
    # Comprobantes por periodo destino: {"2025-11": 4}
    periods: dict[str, int]
    notes: list[str]
    # Retenciones recibidas que podrían aplicarse a cartera.
    retention_count: int
    # Resultado de aplicar esas retenciones (solo si se pidió).
    retentions_applied: int = 0


class OwnDocumentsResultRead(APIModel):
    """Resultado de importar los comprobantes que la propia entidad emitió."""

    created: int
    updated: int
    # Comprobantes propios que no se pudieron importar (sin autorización o sin
    # XML firmado); el motivo va en `notes`.
    skipped: int
    notes: list[str]


class HistoricalTaxCandidateRead(APIModel):
    id: uuid.UUID
    document_number: str
    access_key: str
    issue_date: date
    customer_name: str
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    approved: bool
    xml_original_missing: bool = True


class HistoricalTaxExceptionApprove(APIModel):
    confirmed: bool
    evidence_reference: str = Field(min_length=8, max_length=500)


class FiscalDocumentRead(APIModel):
    cancelled_at: datetime | None = None
    is_issued_purchase: bool = False
    id: uuid.UUID
    direction: str
    doc_type: str
    access_key: str | None = None
    issue_date: date
    counterparty_identification: str | None = None
    counterparty_name: str | None = None
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    payment_methods: list[str]
    is_preliminary: bool
    analytic_assignments: list[AnalyticAssignmentRead] = Field(default_factory=list)


class PurchaseTaxLineRead(APIModel):
    sri_tax_code: str
    tax_bracket: str
    rate: str
    base_amount: str
    tax_amount: str


class PurchaseCancellationCreate(APIModel):
    sri_status: Literal["ANULADO"]
    economic_outcome: Literal["OPERATION_CANCELLED"] = Field(
        description="Confirmación humana de que la operación se canceló y su deuda se extinguió"
    )
    effective_date: date
    reason: str = Field(min_length=3, max_length=500, pattern=r"\S")
    evidence_id: uuid.UUID

    @field_validator("reason", mode="before")
    @classmethod
    def strip_reason(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class PurchaseCancellationRead(APIModel):
    economic_outcome: Literal["OPERATION_CANCELLED"]
    effective_date: date
    reason: str
    evidence_id: uuid.UUID
    recorded_at: datetime
    actor_id: str


class PurchaseDocumentRead(APIModel):
    lifecycle_status: Literal["ACTIVE", "CANCELLED"] = "ACTIVE"
    cancellation: PurchaseCancellationRead | None = None
    id: uuid.UUID
    doc_type: str
    access_key: str | None = None
    issue_date: date
    document_number: str | None = None
    supplier_identification: str | None = None
    supplier_name: str | None = None
    subtotal: str
    tax_total: str
    total: str
    payment_methods: list[str]
    is_preliminary: bool
    taxes: list[PurchaseTaxLineRead]


class MonthlySalesTrendRead(APIModel):
    year: int
    month: int
    total: str
    invoice_count: int
    credit_note_count: int


class CurrentMonthTaxRead(APIModel):
    year: int
    month: int
    authorized_sales_total: str
    authorized_sales_count: int
    evidenced_sales_total: str
    evidenced_sales_count: int
    purchases_total: str
    purchase_count: int
    iva_generated: str
    iva_credit: str
    retained_iva: str
    iva_payable: str
    iva_credit_balance: str
    is_preliminary: bool
    preliminary_reasons: list[str]
    needs_accounting_review: bool


class AnnualFiscalMonthRead(APIModel):
    month: int
    status: str
    is_declared: bool
    sales_base: str
    documented_purchases_base: str
    documentary_difference: str
    deductible_purchases_base: str
    income_tax_withheld: str


class AnnualFiscalRead(APIModel):
    year: int
    sales_base: str
    documented_purchases_base: str
    documentary_difference: str
    deductible_purchases_base: str
    non_deductible_purchases_base: str
    pending_review_purchases_base: str
    internal_real_expenses_total: str
    internal_real_expense_count: int
    internal_declaration_only_expenses_total: str
    internal_declaration_only_expense_count: int
    internal_pending_expenses_total: str
    internal_pending_expense_count: int
    result_before_adjustments: str
    income_tax_withheld: str
    iva_withheld: str
    isd_withheld: str
    declared_sales_base: str
    declared_deductible_purchases_base: str
    declared_result_before_adjustments: str
    declared_income_tax_withheld: str
    declared_month_count: int
    last_declared_month: int | None
    estimated_income_tax_rate: str | None
    declared_estimated_income_tax: str | None
    projected_estimated_income_tax: str | None
    declared_estimated_balance: str | None
    projected_estimated_balance: str | None
    estimate_reason: str
    pending_review_document_count: int
    preliminary_document_count: int
    refund_status: Literal["REVIEW_AT_ANNUAL_CLOSE", "NO_RECORDED_CREDIT"]
    refund_message: str
    limitations: list[str]
    months: list[AnnualFiscalMonthRead]


class DashboardTaxRead(APIModel):
    trend: list[MonthlySalesTrendRead]
    current_month: CurrentMonthTaxRead
    annual: AnnualFiscalRead


class TaxFormFieldRead(APIModel):
    field_code: str
    label: str
    source_key: str
    # true = el usuario copia el valor al formulario; false = el SRI lo autocalcula.
    is_paste: bool
    # Formateado como `1234.56`, listo para copiar.
    value: str
    # Documentos que respaldan la cifra.
    document_count: int
    # true si el valor requiere confirmar un criterio tributario o contable.
    needs_review: bool = False


class IvaSummaryRead(APIModel):
    requires_external_review: bool
    period_id: uuid.UUID
    year: int
    month: int
    status: str
    document_count: int
    is_preliminary: bool
    preliminary_reasons: list[str]
    # Totales generales visibles en el TXT, solo como control hasta cargar XML.
    pending_purchase_count: int
    pending_purchase_subtotal: str
    pending_purchase_tax_total: str
    pending_purchase_total: str
    # Todas las cifras del motor, formateadas.
    amounts: dict[str, str]
    # Campos del formulario listos para copiar/controlar.
    fields: list[TaxFormFieldRead]


class TaxAnnexRead(APIModel):
    id: uuid.UUID
    tax_period_id: uuid.UUID
    annex_type: str
    status: str
    version: int
    xml_sha256: str | None = None
    download_url: str | None = None


class SRIValidationIssueCreate(APIModel):
    severity: str = Field(default="ERROR", pattern="^(ERROR|ADVERTENCIA)$")
    line_number: int | None = Field(default=None, ge=1)
    column_number: int | None = Field(default=None, ge=1)
    message: str = Field(min_length=1, max_length=4000)
    suggested_fix: str | None = Field(default=None, max_length=4000)


class SRIValidationIssueRead(SRIValidationIssueCreate):
    id: uuid.UUID
    tax_annex_id: uuid.UUID | None = None
    status: str


class AtsGenerate(APIModel):
    """Forma de pago declarada por el operador solo para ventas sin dato XML."""

    model_config = ConfigDict(extra="forbid")
    missing_sales_payment_method: Literal["01", "20"] | None = "20"

    foreign_customer_types: dict[str, Literal["01", "02"]] = Field(
        default_factory=dict, max_length=100
    )

    @field_validator("foreign_customer_types", mode="before")
    @classmethod
    def normalize_foreign_customer_types(cls, value: object) -> dict[str, str]:
        from app.services.tax.ats_identification import (
            ats_identification_type,
            normalize_ats_identification,
        )

        if not isinstance(value, dict) or len(value) > 100:
            raise HTTPException(status_code=422, detail="Clasificaciones ATS no válidas.")
        normalized: dict[str, str] = {}
        for key, customer_type in value.items():
            if not isinstance(key, str) or customer_type not in ("01", "02"):
                raise HTTPException(status_code=422, detail="Clasificaciones ATS no válidas.")
            identification = normalize_ats_identification(key)
            if identification is None or ats_identification_type(identification, sale=True) != "06":
                raise HTTPException(
                    status_code=422, detail="Identificación extranjera ATS no válida."
                )
            if identification in normalized and normalized[identification] != customer_type:
                raise HTTPException(status_code=422, detail="Clasificaciones ATS contradictorias.")
            normalized[identification] = customer_type
        return normalized
