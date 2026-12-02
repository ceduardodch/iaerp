"""Read-only annual control of confirmed filed Form 104 net bases.

The versioned interpretation is separate from the IVA calculation engine and
never seeds field mappings or reads/OCRs evidence. Missing captured fields are
unknown, including zeros that were not explicitly confirmed.
"""

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.core.timezones import today_in_fiscal_timezone
from app.models.regulatory import RegulatoryCase, RegulatoryFiling
from app.models.tax import TaxPeriod
from app.schemas.regulatory import DeclaredAmount
from app.schemas.tax_annual_summary import (
    TaxAnnualAmountsRead,
    TaxAnnualComparisonTotalsRead,
    TaxAnnualCoverageRead,
    TaxAnnualFilingRead,
    TaxAnnualMappingRead,
    TaxAnnualMonthRead,
    TaxAnnualSummaryRead,
    TaxAnnualTotalsRead,
)
from app.services.tax.iva import compute_iva

ZERO = Decimal("0.00")
# Official SRI published format, updated 2025-02-03. Historical formats require
# their own verified interpretation; this report never treats missing codes as 0.
MAPPING_VERSION = "SRI-IVA-2025-02-03"
VERIFIED_FROM_YEAR = 2025
SOURCE_URL = (
    "https://www.sri.gob.ec/o/sri-portlet-biblioteca-alfresco-internet/descargar/"
    "4f1ee4d0-5637-4d76-be42-fa8851aa400c/FORMULARIO%20IVA.xlsx"
)
FIELD_CODES = {
    "salesBase": ["419"],
    "purchasesTaxedBase": ["510", "511", "533", "550", "512", "513", "514", "515"],
    "purchasesUntaxedBase": ["516", "517", "518", "541", "542"],
    "receivedIvaWithheld": ["609"],
    "emittedIvaWithheld100": ["731"],
    "nonObjectSalesBase": ["441"],
}


def _declared(fields: list[DeclaredAmount], *, year: int) -> TaxAnnualAmountsRead:
    if year < VERIFIED_FROM_YEAR:
        return TaxAnnualAmountsRead()
    values = {field.code: field.amount for field in fields}

    def amount(key: str) -> Decimal | None:
        codes = FIELD_CODES[key]
        if not all(code in values for code in codes):
            return None
        return sum((values[code] for code in codes), ZERO)

    sales = amount("salesBase")
    taxed = amount("purchasesTaxedBase")
    untaxed = amount("purchasesUntaxedBase")
    return TaxAnnualAmountsRead(
        sales_base=sales,
        purchases_taxed_base=taxed,
        purchases_untaxed_base=untaxed,
        net_base=sales - taxed - untaxed
        if sales is not None and taxed is not None and untaxed is not None
        else None,
        received_iva_withheld=amount("receivedIvaWithheld"),
        emitted_iva_withheld100=amount("emittedIvaWithheld100"),
        non_object_sales_base=amount("nonObjectSalesBase"),
    )


def _difference(
    declared: TaxAnnualAmountsRead, recorded: TaxAnnualAmountsRead
) -> TaxAnnualAmountsRead:
    return TaxAnnualAmountsRead(
        **{
            key: declared_value - recorded_value
            if (declared_value := getattr(declared, key)) is not None
            and (recorded_value := getattr(recorded, key)) is not None
            else None
            for key in TaxAnnualAmountsRead.model_fields
        }
    )


def _totals(months: list[TaxAnnualMonthRead], source: str) -> TaxAnnualTotalsRead:
    totals = {}
    for key in TaxAnnualAmountsRead.model_fields:
        known = [
            value for month in months if (value := getattr(getattr(month, source), key)) is not None
        ]
        known_amount = sum(known, ZERO) if known else None
        totals[key] = TaxAnnualCoverageRead(
            amount=known_amount if len(known) == 12 else None,
            known_amount=known_amount,
            known_months=len(known),
        )
    return TaxAnnualTotalsRead(**totals)


async def read_annual_summary(
    session: AsyncSession, context: AuthContext, *, year: int | None = None
) -> TaxAnnualSummaryRead:
    current_year = today_in_fiscal_timezone().year
    selected = current_year if year is None else year
    if not 2000 <= selected <= 2100:
        raise ValueError("Elige un año entre 2000 y 2100.")
    periods = {
        period.month: period
        for period in await session.scalars(
            select(TaxPeriod).where(
                TaxPeriod.tenant_id == context.tenant_id,
                TaxPeriod.obligation_type == "IVA",
                TaxPeriod.year == selected,
                TaxPeriod.month.between(1, 12),
            )
        )
    }
    # A linked IVA period is the source of the fiscal month. A free-text case,
    # draft or receipt on its own cannot be interpreted as a filed 104.
    rows = await session.execute(
        select(RegulatoryCase.tax_period_id, RegulatoryFiling)
        .join(
            RegulatoryFiling,
            (RegulatoryFiling.case_id == RegulatoryCase.id)
            & (RegulatoryFiling.tenant_id == RegulatoryCase.tenant_id),
        )
        .where(
            RegulatoryCase.tenant_id == context.tenant_id,
            RegulatoryFiling.tenant_id == context.tenant_id,
            RegulatoryCase.authority == "SRI",
            func.upper(RegulatoryCase.obligation) == "IVA",
            RegulatoryCase.year == selected,
            RegulatoryCase.tax_period_id.in_([p.id for p in periods.values()]),
        )
        .order_by(RegulatoryFiling.version.desc())
    )
    latest = {}
    for period_id, filing in rows:
        if period_id not in latest:
            latest[period_id] = filing
    years = set(
        await session.scalars(
            select(TaxPeriod.year)
            .distinct()
            .where(
                TaxPeriod.tenant_id == context.tenant_id,
                TaxPeriod.obligation_type == "IVA",
                TaxPeriod.year.between(2000, 2100),
            )
        )
    )
    years.add(selected)
    if 2000 <= current_year <= 2100:
        years.add(current_year)
    months = []
    for month in range(1, 13):
        period = periods.get(month)
        filing = latest.get(period.id) if period else None
        fields = (
            [DeclaredAmount.model_validate(field) for field in filing.amounts] if filing else []
        )
        declared = _declared(fields, year=selected)
        recorded = TaxAnnualAmountsRead()
        count, preliminary = 0, True
        limitations = []
        if selected < VERIFIED_FROM_YEAR:
            limitations.append("El formato histórico no tiene un mapa de casilleros verificado.")
        if filing is None:
            limitations.append(
                "No hay una presentación confirmada vinculada a este período de IVA."
            )
        elif any(
            getattr(declared, key) is None
            for key in ("sales_base", "purchases_taxed_base", "purchases_untaxed_base")
        ):
            limitations.append(
                "Faltan casilleros confirmados para completar las bases presentadas."
            )
        if period:
            iva = await compute_iva(session, context, period=period)
            count, preliminary = iva.document_count, iva.is_preliminary
            if count:
                # Incomplete/unsupported XML detail must not produce a false
                # zero discrepancy. Retentions remain a separate evidence source.
                if not preliminary:
                    non_object = iva.value("ventas_exentas_base") + iva.value(
                        "ventas_no_objeto_base"
                    )
                    sales = iva.value("ventas_netas") - non_object
                    taxed = iva.value("compras_gravadas_base")
                    untaxed = sum(
                        (
                            iva.value(key)
                            for key in (
                                "compras_tarifa_cero_base",
                                "compras_exentas_base",
                                "compras_no_objeto_base",
                            )
                        ),
                        ZERO,
                    )
                    recorded = TaxAnnualAmountsRead(
                        sales_base=sales,
                        purchases_taxed_base=taxed,
                        purchases_untaxed_base=untaxed,
                        net_base=sales - taxed - untaxed,
                        non_object_sales_base=non_object,
                        received_iva_withheld=iva.value("retenciones_iva_recibidas"),
                        emitted_iva_withheld100=iva.value("retenciones_iva_100_efectuadas"),
                        received_income_tax_withheld=iva.value("retenciones_renta_recibidas"),
                        received_isd_withheld=iva.value("retenciones_isd_recibidas"),
                    )
                else:
                    limitations.extend(iva.preliminary_reasons)
        months.append(
            TaxAnnualMonthRead(
                month=month,
                period_id=period.id if period else None,
                period_status=period.status if period else None,
                filing=TaxAnnualFilingRead(
                    id=filing.id,
                    case_id=filing.case_id,
                    version=filing.version,
                    filed_on=filing.filed_on,
                    declaration_document_id=filing.declaration_document_id,
                    fields=fields,
                )
                if filing
                else None,
                declared=declared,
                recorded=recorded,
                difference=_difference(declared, recorded),
                document_count=count,
                preliminary=preliminary,
                limitations=limitations,
            )
        )
    return TaxAnnualSummaryRead(
        year=selected,
        available_years=sorted(years, reverse=True),
        months=months,
        totals=TaxAnnualComparisonTotalsRead(
            declared=_totals(months, "declared"),
            recorded=_totals(months, "recorded"),
            difference=_totals(months, "difference"),
        ),
        mapping=TaxAnnualMappingRead(
            version=MAPPING_VERSION,
            source_url=SOURCE_URL,
            verified_from_year=VERIFIED_FROM_YEAR,
            field_codes=FIELD_CODES,
        ),
        limitations=[
            "La fuente principal son los casilleros confirmados de la presentación vigente; "
            "un PDF, un borrador o el estado DECLARADO no aportan importes por sí solos.",
            "Bases netas sin IVA: ventas 419; no objeto/exentas 441 se muestran aparte. "
            "El resultado 419 menos compras es un control de bases, no utilidad ni impuesto.",
            "Las compras sin IVA incluyen tarifa cero, no objeto y exentas. "
            "No se suman impuestos de IVA a las bases.",
            "Un casillero ausente es desconocido, no cero. Los totales completos exigen "
            "12 meses conocidos por columna; knownAmount es un subtotal parcial trazable.",
            "Diferencia = presentado menos registrado en IAERP. IAERP usa comprobantes "
            "fiscales activos netos de notas de crédito, con desglose confirmado; excluye "
            "compras emitidas y operaciones del exterior pendientes de revisión. "
            "Las ventas comparables excluyen no objeto/exentas, informadas aparte.",
            "Retenciones separadas: 609 IVA recibida y 731 IVA 100% efectuada. "
            "Renta e ISD recibidas proceden solo de comprobantes IAERP; el 104 no las declara.",
            "El mapa corresponde al formato SRI publicado en 2025; los formatos anteriores "
            "conservan su evidencia y casilleros, con importes agregados desconocidos.",
        ],
    )
