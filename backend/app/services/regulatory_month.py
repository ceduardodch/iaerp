"""Identidad mensual de expedientes y selección de la declaración confirmada vigente."""

import re
import uuid
from collections.abc import Collection

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.models.regulatory import RegulatoryCase, RegulatoryFiling
from app.models.tax import TaxPeriod
from app.services.tax.periods import get_or_create_period

_MONTHS = {
    name: number
    for number, name in enumerate(
        (
            "enero",
            "febrero",
            "marzo",
            "abril",
            "mayo",
            "junio",
            "julio",
            "agosto",
            "septiembre",
            "octubre",
            "noviembre",
            "diciembre",
        ),
        start=1,
    )
}
_MONTHS["setiembre"] = 9


def label_month(label: str, year: int) -> int | None:
    """Sólo referencias mensuales completas, nunca una fecha de carga o presentación."""
    label = label.strip().casefold()
    spanish = "|".join(_MONTHS)
    match = re.fullmatch(
        rf"(?:(?P<year_first>\d{{4}})[-/ ](?P<first>\d{{1,2}}|{spanish})"
        rf"|(?P<second>\d{{1,2}}|{spanish})(?:[-/ ](?:de )?(?P<year_last>\d{{4}}))?)",
        label,
    )
    if not match:
        return None
    value = match["first"] or match["second"]
    month = int(value) if value.isdigit() else _MONTHS[value]
    explicit_year = match["year_first"] or match["year_last"]
    if explicit_year and int(explicit_year) != year:
        return None
    return month if 1 <= month <= 12 else None


def non_monthly(label: str) -> bool:
    return bool(re.search(r"\b(?:semest|trimest|anual|ejercicio)", label, re.IGNORECASE))


async def monthly_siblings(
    session: AsyncSession,
    tenant: uuid.UUID,
    *,
    authority: str,
    obligation: str,
    jurisdiction: str,
    year: int,
    month: int,
) -> list[RegulatoryCase]:
    rows = await session.execute(
        select(RegulatoryCase, TaxPeriod.month)
        .outerjoin(
            TaxPeriod,
            (TaxPeriod.id == RegulatoryCase.tax_period_id)
            & (TaxPeriod.tenant_id == RegulatoryCase.tenant_id),
        )
        .where(
            RegulatoryCase.tenant_id == tenant,
            RegulatoryCase.year == year,
            RegulatoryCase.authority == authority,
            func.lower(RegulatoryCase.obligation) == obligation.lower(),
            func.lower(RegulatoryCase.jurisdiction) == jurisdiction.lower(),
        )
    )
    return [
        case
        for case, linked_month in rows
        if (linked_month or label_month(case.period_label, case.year)) == month
    ]


async def link_iva_month(
    session: AsyncSession,
    context: AuthContext,
    case: RegulatoryCase,
    month: int,
    *,
    confirmed_same_day_choice: bool = False,
) -> None:
    if (
        case.authority != "SRI"
        or case.obligation.upper() != "IVA"
        or non_monthly(case.period_label)
    ):
        raise HTTPException(
            422, "El vínculo mensual requiere un expediente de IVA mensual del SRI."
        )
    reference_year = re.search(r"(?<!\d)(\d{4})(?!\d)", case.period_label)
    if (
        reference_year
        and int(reference_year[1]) != case.year
        and label_month(case.period_label, int(reference_year[1])) is not None
    ):
        raise HTTPException(422, "El ejercicio del expediente contradice la referencia mensual.")
    labelled = label_month(case.period_label, case.year)
    if labelled is not None and month != labelled:
        raise HTTPException(422, "El mes elegido no coincide con el período del expediente.")
    if case.tax_period_id is not None:
        linked_month = await session.scalar(
            select(TaxPeriod.month).where(
                TaxPeriod.id == case.tax_period_id, TaxPeriod.tenant_id == context.tenant_id
            )
        )
        if linked_month != month:
            raise HTTPException(409, "El expediente ya pertenece a otro mes fiscal.")
        return
    period = await get_or_create_period(
        session, context, year=case.year, month=month, obligation_type="IVA"
    )
    existing = await session.scalar(
        select(RegulatoryCase.id).where(
            RegulatoryCase.tenant_id == context.tenant_id, RegulatoryCase.tax_period_id == period.id
        )
    )
    if existing:
        raise HTTPException(
            409, f"El mes ya tiene un expediente ({existing}). Registra allí la sustitutiva."
        )
    # Archive copies can predate monthly uniqueness. Only a later confirmed chain
    # may represent that month; never promote an unrelated draft over one by accident.
    siblings = await monthly_siblings(
        session,
        context.tenant_id,
        authority=case.authority,
        obligation=case.obligation,
        jurisdiction=case.jurisdiction,
        year=case.year,
        month=month,
    )
    other_ids = [peer.id for peer in siblings if peer.id != case.id]
    if other_ids:
        dates = dict(
            (
                await session.execute(
                    select(RegulatoryFiling.case_id, func.max(RegulatoryFiling.filed_on))
                    .where(
                        RegulatoryFiling.tenant_id == context.tenant_id,
                        RegulatoryFiling.case_id.in_([case.id, *other_ids]),
                    )
                    .group_by(RegulatoryFiling.case_id)
                )
            )
            .tuples()
            .all()
        )
        current_date = dates.pop(case.id, None)
        if any(current_date is None or other_date > current_date for other_date in dates.values()):
            raise HTTPException(
                409,
                "Hay una presentación confirmada de ese mes en otro expediente. "
                "Revisa la fecha oficial antes de vincular el mes.",
            )
        if current_date in dates.values() and not confirmed_same_day_choice:
            raise HTTPException(
                409,
                "Hay presentaciones confirmadas con la misma fecha. Revisa sus acuses, "
                "elige el expediente vigente e indica qué respaldo justifica la elección.",
            )
    case.tax_period_id = period.id
    await session.flush()


async def latest_iva_filings(
    session: AsyncSession,
    tenant: uuid.UUID,
    period_ids: Collection[uuid.UUID],
) -> dict[uuid.UUID, RegulatoryFiling]:
    if not period_ids:
        return {}
    # Una sola cadena por TaxPeriod. La declaración de más versión es la vigente,
    # aunque el último PDF subido sea antiguo o esté pendiente de confirmación.
    latest = (
        select(RegulatoryFiling.case_id, func.max(RegulatoryFiling.version).label("version"))
        .join(RegulatoryCase, RegulatoryCase.id == RegulatoryFiling.case_id)
        .where(
            RegulatoryCase.tenant_id == tenant,
            RegulatoryFiling.tenant_id == tenant,
            RegulatoryCase.authority == "SRI",
            func.upper(RegulatoryCase.obligation) == "IVA",
            RegulatoryCase.tax_period_id.in_(period_ids),
        )
        .group_by(RegulatoryFiling.case_id)
        .subquery()
    )
    rows = await session.execute(
        select(RegulatoryCase.tax_period_id, RegulatoryFiling)
        .join(RegulatoryFiling, RegulatoryFiling.case_id == RegulatoryCase.id)
        .join(
            latest,
            (latest.c.case_id == RegulatoryCase.id)
            & (latest.c.version == RegulatoryFiling.version),
        )
        .where(RegulatoryCase.tenant_id == tenant, RegulatoryFiling.tenant_id == tenant)
    )
    return {period_id: filing for period_id, filing in rows}
