"""Alcance de comprobantes preliminares contrastados con su XML autorizado."""

from sqlalchemy import or_, select
from sqlalchemy.sql.elements import ColumnElement

from app.models.tax import FiscalDocument, TaxXmlRecoveryItem

RECEIVER_MISMATCH = "RECEIVER_MISMATCH"


def eligible_fiscal_document() -> ColumnElement[bool]:
    blocked = (
        select(TaxXmlRecoveryItem.id)
        .where(
            TaxXmlRecoveryItem.tenant_id == FiscalDocument.tenant_id,
            TaxXmlRecoveryItem.fiscal_document_id == FiscalDocument.id,
            TaxXmlRecoveryItem.status == "FAILED",
            TaxXmlRecoveryItem.failure_reason == RECEIVER_MISMATCH,
        )
        .correlate(FiscalDocument)
        .exists()
    )
    return or_(FiscalDocument.is_preliminary.is_(False), ~blocked)
