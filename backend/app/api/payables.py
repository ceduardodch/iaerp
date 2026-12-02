from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Path, Query, UploadFile
from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext, require_scopes
from app.db.session import get_session
from app.schemas.annual_lists import AnnualPayablePageRead, AnnualPurchaseListRead
from app.schemas.bank_reconciliation import BankStatementImportRead
from app.schemas.masters import AnalyticAssignmentsUpdate
from app.schemas.payables import (
    BankDebitAllocationInput,
    ExpenseRuleCreate,
    ExpenseRuleRead,
    PayableAdjustmentCreate,
    PayableBulkClassificationItemRead,
    PayableBulkClassificationRead,
    PayableBulkClassificationUpdate,
    PayableClassificationUpdate,
    PayableCreate,
    PayableDocumentBulkReviewCreate,
    PayableDocumentBulkReviewItemRead,
    PayableDocumentBulkReviewRead,
    PayableDocumentReviewCreate,
    PayableDueDateCorrection,
    PayableFromDocumentCreate,
    PayableMovementRead,
    PayablePaymentCreate,
    PayableRead,
    PayableReversalCreate,
    PaymentScheduleCreate,
    PaymentScheduleRead,
    PurchaseTaxRuleRead,
    PurchaseTaxRuleUpdate,
)
from app.services import annual_lists, bank_reconciliation, payables, purchase_tax_rules
from app.services.unit_of_work import execute_idempotent

router = APIRouter(tags=["payables"])

Session = Annotated[AsyncSession, Depends(get_session)]
IdempotencyKey = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=16, max_length=128),
]


@router.get(
    "/payables",
    response_model=list[PayableRead],
    summary="Listar cuentas por pagar",
)
async def get_payables(
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:read"))],
    status: Annotated[str | None, Query(pattern="^(OPEN|PARTIAL|SETTLED|VOIDED)$")] = None,
    due_before: Annotated[date | None, Query(alias="dueBefore")] = None,
    analytic_value_id: Annotated[list[uuid.UUID] | None, Query(alias="analyticValueId")] = None,
    party_id: Annotated[uuid.UUID | None, Query(alias="partyId")] = None,
) -> list[PayableRead]:
    return await payables.list_payables(
        session,
        tenant_id=context.tenant_id,
        status=status,
        due_before=due_before,
        analytic_value_ids=analytic_value_id,
        supplier_id=party_id,
    )


def _annual_purchase_filters(
    q: Annotated[str | None, Query(max_length=200)] = None,
    status: Annotated[str | None, Query(pattern="^(OPEN|UNPAID|PARTIAL|SETTLED|VOIDED)$")] = None,
    party_id: Annotated[uuid.UUID | None, Query(alias="partyId")] = None,
    tax_classification: Annotated[
        str | None,
        Query(
            alias="taxClassification",
            pattern=("^(DEDUCTIBLE_PENDING_REVIEW|DEDUCTIBLE_CONFIRMED|NON_DEDUCTIBLE)$"),
        ),
    ] = None,
    internal_classification: Annotated[
        str | None,
        Query(alias="internalClassification", pattern=("^(PENDING_REVIEW|REAL|DECLARATION_ONLY)$")),
    ] = None,
    analytic_value_id: Annotated[
        list[uuid.UUID] | None, Query(alias="analyticValueId", max_length=20)
    ] = None,
    currency: Annotated[str | None, Query(pattern=r"^[A-Z]{3}$")] = None,
) -> annual_lists.PurchaseListFilters:
    return annual_lists.PurchaseListFilters(
        query=q,
        status=status,
        party_id=party_id,
        tax_classification=tax_classification,
        internal_classification=internal_classification,
        analytic_value_ids=tuple(analytic_value_id or ()),
        currency=currency,
    )


@router.get("/payables/annual", response_model=AnnualPurchaseListRead)
async def get_annual_purchases(
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:read"))],
    filters: Annotated[annual_lists.PurchaseListFilters, Depends(_annual_purchase_filters)],
    year: Annotated[int | None, Query(ge=2000, le=2100)] = None,
) -> AnnualPurchaseListRead:
    """Complete current purchase amounts, excluding voided amounts from the sum."""
    return await annual_lists.purchase_summary(session, context, year=year, filters=filters)


@router.get("/payables/annual/{month}", response_model=AnnualPayablePageRead)
async def get_annual_purchase_month(
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:read"))],
    filters: Annotated[annual_lists.PurchaseListFilters, Depends(_annual_purchase_filters)],
    month: Annotated[str, Path(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")],
    cursor: Annotated[str | None, Query(max_length=80)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> AnnualPayablePageRead:
    return await annual_lists.purchase_month_page(
        session,
        context,
        month=month,
        filters=filters,
        cursor=cursor,
        limit=limit,
    )


@router.get(
    "/payables/{payable_id}",
    response_model=PayableRead,
    summary="Consultar una cuenta por pagar",
)
async def get_payable(
    payable_id: uuid.UUID,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:read"))],
) -> PayableRead:
    return await payables.get_payable(session, tenant_id=context.tenant_id, payable_id=payable_id)


@router.put(
    "/payables/{payable_id}/analytic-assignments",
    response_model=PayableRead,
    summary="Actualizar clasificaciones analíticas de una CxP",
)
async def put_payable_analytic_assignments(
    payable_id: uuid.UUID,
    data: AnalyticAssignmentsUpdate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:write"))],
) -> dict[str, object]:
    async def update() -> tuple[str, dict[str, object]]:
        item = await payables.update_payable_analytic_assignments(
            session, context, payable_id, value_ids=data.value_ids
        )
        return str(item.id), item.model_dump(mode="json", by_alias=True)

    return await execute_idempotent(
        session,
        context=context,
        operation="payables.analytic_assignments.update",
        idempotency_key=idempotency_key,
        request_payload=data.model_dump(mode="json"),
        action="payable.analytic_assignments_updated",
        entity_type="payable",
        callback=update,
    )


@router.put(
    "/payables/{payable_id}/due-date",
    response_model=PayableRead,
    summary="Corregir el vencimiento de una compra manual de una cuota",
)
async def put_payable_due_date(
    payable_id: uuid.UUID,
    data: PayableDueDateCorrection,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:write"))],
) -> dict[str, object]:
    async def update() -> tuple[str, dict[str, object]]:
        item = await payables.correct_manual_due_date(
            session, context, payable_id=payable_id, data=data
        )
        return str(item.id), item.model_dump(mode="json", by_alias=True)

    dates_and_reason = data.model_dump(mode="json", by_alias=False)
    return await execute_idempotent(
        session,
        context=context,
        operation="payables.due_date.correct",
        idempotency_key=idempotency_key,
        request_payload={"payable_id": str(payable_id), **dates_and_reason},
        action="payable.due_date_corrected",
        entity_type="payable",
        callback=update,
        audit_details=dates_and_reason,
    )


@router.put(
    "/payables/{payable_id}/classification",
    response_model=PayableRead,
    summary="Corregir el uso fiscal y las clasificaciones de una CxP",
)
async def put_payable_classification(
    payable_id: uuid.UUID,
    data: PayableClassificationUpdate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:write"))],
) -> dict[str, object]:
    async def update() -> tuple[str, dict[str, object]]:
        item = await payables.update_payable_classification(
            session,
            context,
            payable_id=payable_id,
            data=data,
        )
        return str(item.id), item.model_dump(mode="json", by_alias=True)

    payload = data.model_dump(mode="json")
    if data.foreign_digital_service is None:
        payload.pop("foreignDigitalService")
    return await execute_idempotent(
        session,
        context=context,
        operation="payables.classification.update",
        idempotency_key=idempotency_key,
        request_payload={"payable_id": str(payable_id), **payload},
        action="payable.classification_updated",
        entity_type="payable",
        callback=update,
        audit_details={
            "foreign_digital_service": data.foreign_digital_service,
            "reason": data.reason,
            "tax_classification": data.tax_classification,
            "internal_classification": data.internal_classification,
        },
    )


@router.put(
    "/payables/classifications/bulk",
    response_model=PayableBulkClassificationRead,
    summary="Editar la clasificación de varias compras",
)
async def put_payable_bulk_classification(
    data: PayableBulkClassificationUpdate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:write"))],
) -> PayableBulkClassificationRead:
    results: list[PayableBulkClassificationItemRead] = []
    base_payload = data.model_dump(mode="json")

    async def register_manifest() -> tuple[str, dict[str, object]]:
        manifest_id = hashlib.sha256(
            ":".join(sorted(str(payable_id) for payable_id in data.payable_ids)).encode()
        ).hexdigest()
        return manifest_id, {"accepted": True}

    # La clave que envía el cliente pertenece al lote completo. Este manifiesto
    # hace que reutilizarla con otros IDs o decisiones falle antes de escribir;
    # las claves hijas conservan el replay y el resultado independiente por CxP.
    await execute_idempotent(
        session,
        context=context,
        operation="payables.classification.bulk_manifest",
        idempotency_key=idempotency_key,
        request_payload=base_payload,
        action="payable.bulk_classification_started",
        entity_type="payable_bulk",
        callback=register_manifest,
        audit_details={"payable_ids": [str(item) for item in data.payable_ids]},
    )

    for payable_id in data.payable_ids:
        child_key = (
            "payable-bulk-classification:"
            + hashlib.sha256(f"{idempotency_key}:{payable_id}".encode()).hexdigest()
        )
        item_payload = {**base_payload, "payableIds": [str(payable_id)]}

        item_audit_details: dict[str, object] = {
            "bulk": True,
            "reason": data.reason,
            "requested_tax_classification": data.tax_classification,
            "internal_classification": data.internal_classification,
            "analytic_change": data.analytic_change,
        }

        async def update_item(
            current_payable_id: uuid.UUID = payable_id,
            current_audit_details: dict[str, object] = item_audit_details,
        ) -> tuple[str, dict[str, object]]:
            item, fiscal_protection_detail = await payables.update_payable_bulk_classification(
                session,
                context,
                payable_id=current_payable_id,
                data=data,
            )
            fiscal_use_protected = fiscal_protection_detail is not None
            current_audit_details["fiscal_use_protected"] = fiscal_use_protected
            current_audit_details["applied_tax_classification"] = (
                None if fiscal_use_protected else data.tax_classification
            )
            return str(item.id), {
                "payableId": str(item.id),
                "status": "UPDATED",
                "detail": fiscal_protection_detail or "Compra actualizada",
                "fiscalUseProtected": fiscal_use_protected,
            }

        try:
            response = await execute_idempotent(
                session,
                context=context,
                operation="payables.classification.bulk_item",
                idempotency_key=child_key,
                request_payload=item_payload,
                action="payable.classification_updated",
                entity_type="payable",
                callback=update_item,
                audit_details=item_audit_details,
            )
            results.append(PayableBulkClassificationItemRead.model_validate(response))
        except HTTPException as exc:
            results.append(
                PayableBulkClassificationItemRead(
                    payable_id=payable_id,
                    status="FAILED",
                    detail=str(exc.detail),
                )
            )

    return PayableBulkClassificationRead(
        updated_count=sum(item.status == "UPDATED" for item in results),
        fiscal_protected_count=sum(item.fiscal_use_protected for item in results),
        failed_count=sum(item.status == "FAILED" for item in results),
        items=results,
    )


@router.post(
    "/payables",
    response_model=PayableRead,
    status_code=201,
    summary="Crear una compra o cuenta por pagar",
)
async def post_payable(
    data: PayableCreate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:write"))],
) -> dict[str, object]:
    async def create() -> tuple[str, dict[str, object]]:
        item = await payables.create_payable(session, context, data)
        return str(item.id), item.model_dump(mode="json", by_alias=True)

    return await execute_idempotent(
        session,
        context=context,
        operation="payables.create",
        idempotency_key=idempotency_key,
        request_payload=data.idempotency_payload(),
        action="payable.created",
        entity_type="payable",
        callback=create,
    )


@router.post(
    "/payables/from-document",
    response_model=PayableRead,
    status_code=201,
    summary="Crear o enlazar CxP desde un documento fiscal",
)
async def post_payable_from_document(
    data: PayableFromDocumentCreate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:extract"))],
) -> dict[str, object]:
    async def create() -> tuple[str, dict[str, object]]:
        item = await payables.create_from_fiscal_document(
            session, context, document_id=data.document_id
        )
        return str(item.id), item.model_dump(mode="json", by_alias=True)

    return await execute_idempotent(
        session,
        context=context,
        operation="payables.create_from_document",
        idempotency_key=idempotency_key,
        request_payload=data.model_dump(mode="json"),
        action="payable.document_linked",
        entity_type="payable",
        callback=create,
    )


@router.post(
    "/payables/from-document/review",
    response_model=PayableRead,
    status_code=201,
    summary="Enlazar y revisar una compra cargada desde el SRI",
)
async def post_payable_document_review(
    data: PayableDocumentReviewCreate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[
        AuthContext,
        Depends(require_scopes("payables:extract", "payables:write")),
    ],
) -> dict[str, object]:
    async def review() -> tuple[str, dict[str, object]]:
        item = await payables.review_fiscal_document(session, context, data)
        return str(item.id), item.model_dump(mode="json", by_alias=True)

    return await execute_idempotent(
        session,
        context=context,
        operation="payables.review_from_document",
        idempotency_key=idempotency_key,
        request_payload=data.model_dump(mode="json"),
        action="payable.document_reviewed",
        entity_type="payable",
        callback=review,
    )


@router.post(
    "/payables/from-document/reviews",
    response_model=PayableDocumentBulkReviewRead,
    summary="Revisar varias compras cargadas desde el SRI",
)
async def post_payable_document_bulk_review(
    data: PayableDocumentBulkReviewCreate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[
        AuthContext,
        Depends(require_scopes("payables:extract", "payables:write")),
    ],
) -> PayableDocumentBulkReviewRead:
    results: list[PayableDocumentBulkReviewItemRead] = []
    base_payload = data.model_dump(mode="json")

    for document_id in data.document_ids:
        child_key = (
            "sri-bulk:" + hashlib.sha256(f"{idempotency_key}:{document_id}".encode()).hexdigest()
        )
        item_payload = {**base_payload, "documentIds": [str(document_id)]}

        async def review_item(
            current_document_id: uuid.UUID = document_id,
        ) -> tuple[str, dict[str, object]]:
            review_data, protected, already_reviewed = await payables.prepare_bulk_fiscal_review(
                session,
                context,
                document_id=current_document_id,
                data=data,
            )
            item = await payables.review_fiscal_document(
                session,
                context,
                review_data,
                allow_existing_classification=already_reviewed,
            )
            status = "SKIPPED" if already_reviewed else "PROTECTED" if protected else "REVIEWED"
            return str(item.id), {
                "documentId": str(current_document_id),
                "payableId": str(item.id),
                "status": status,
                "detail": (
                    "La clasificación existente se conservó y el XML quedó enlazado"
                    if already_reviewed
                    else "Pago y tags existentes conservados"
                    if protected
                    else "Compra revisada"
                ),
            }

        try:
            response = await execute_idempotent(
                session,
                context=context,
                operation="payables.review_from_document.bulk_item",
                idempotency_key=child_key,
                request_payload=item_payload,
                action="payable.document_reviewed",
                entity_type="payable",
                callback=review_item,
            )
            results.append(PayableDocumentBulkReviewItemRead.model_validate(response))
        except HTTPException as exc:
            detail = str(exc.detail)
            skipped = exc.status_code == 409 and detail == "This SRI purchase was already reviewed"
            results.append(
                PayableDocumentBulkReviewItemRead(
                    document_id=document_id,
                    status="SKIPPED" if skipped else "FAILED",
                    detail=("La compra ya había sido revisada" if skipped else detail),
                )
            )

    return PayableDocumentBulkReviewRead(
        reviewed_count=sum(item.status == "REVIEWED" for item in results),
        protected_count=sum(item.status == "PROTECTED" for item in results),
        skipped_count=sum(item.status == "SKIPPED" for item in results),
        failed_count=sum(item.status == "FAILED" for item in results),
        items=results,
    )


@router.post(
    "/payables/{payable_id}/payments",
    response_model=PayableRead,
    status_code=201,
    summary="Registrar un pago a proveedor",
)
async def post_payable_payment(
    payable_id: uuid.UUID,
    data: PayablePaymentCreate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:write"))],
) -> dict[str, object]:
    async def record() -> tuple[str, dict[str, object]]:
        item = await payables.record_payment(session, context, payable_id=payable_id, data=data)
        return str(item.id), item.model_dump(mode="json", by_alias=True)

    return await execute_idempotent(
        session,
        context=context,
        operation="payables.record_payment",
        idempotency_key=idempotency_key,
        request_payload={"payable_id": str(payable_id), **data.model_dump(mode="json")},
        action="supplier_payment.recorded",
        entity_type="payable",
        callback=record,
    )


@router.post(
    "/payables/{payable_id}/adjustments",
    response_model=PayableRead,
    status_code=201,
    summary="Registrar retención o nota de crédito",
)
async def post_payable_adjustment(
    payable_id: uuid.UUID,
    data: PayableAdjustmentCreate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:write"))],
) -> dict[str, object]:
    async def record() -> tuple[str, dict[str, object]]:
        item = await payables.record_adjustment(session, context, payable_id=payable_id, data=data)
        return str(item.id), item.model_dump(mode="json", by_alias=True)

    return await execute_idempotent(
        session,
        context=context,
        operation="payables.record_adjustment",
        idempotency_key=idempotency_key,
        request_payload={"payable_id": str(payable_id), **data.model_dump(mode="json")},
        action="payable.adjustment_recorded",
        entity_type="payable",
        callback=record,
    )


@router.get(
    "/payables/{payable_id}/movements",
    response_model=list[PayableMovementRead],
    summary="Listar movimientos de una cuenta por pagar",
)
async def get_payable_movements(
    payable_id: uuid.UUID,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:read"))],
) -> list[PayableMovementRead]:
    items = await payables.list_movements(
        session, tenant_id=context.tenant_id, payable_id=payable_id
    )
    return [PayableMovementRead.model_validate(item) for item in items]


@router.post(
    "/payables/{payable_id}/movements/{movement_id}/reversal",
    response_model=PayableRead,
    status_code=201,
    summary="Revertir un movimiento de CxP",
)
async def post_payable_reversal(
    payable_id: uuid.UUID,
    movement_id: uuid.UUID,
    data: PayableReversalCreate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:write"))],
) -> dict[str, object]:
    async def reverse() -> tuple[str, dict[str, object]]:
        item = await payables.reverse_movement(
            session,
            context,
            payable_id=payable_id,
            movement_id=movement_id,
            reason=data.reason,
            effective_date=data.effective_date,
        )
        return str(item.id), item.model_dump(mode="json", by_alias=True)

    return await execute_idempotent(
        session,
        context=context,
        operation="payables.reverse_movement",
        idempotency_key=idempotency_key,
        request_payload={
            "payable_id": str(payable_id),
            "movement_id": str(movement_id),
            **data.model_dump(mode="json"),
        },
        action="payable.movement_reversed",
        entity_type="payable",
        callback=reverse,
    )


@router.post(
    "/payables/{payable_id}/schedule",
    response_model=PaymentScheduleRead,
    status_code=201,
    summary="Programar un pago sin mover dinero",
)
async def post_payment_schedule(
    payable_id: uuid.UUID,
    data: PaymentScheduleCreate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:write"))],
) -> dict[str, object]:
    async def schedule() -> tuple[str, dict[str, object]]:
        item = await payables.schedule_payment(session, context, payable_id=payable_id, data=data)
        response = PaymentScheduleRead.model_validate(item).model_dump(mode="json", by_alias=True)
        return str(item.id), response

    return await execute_idempotent(
        session,
        context=context,
        operation="payables.schedule_payment",
        idempotency_key=idempotency_key,
        request_payload={"payable_id": str(payable_id), **data.model_dump(mode="json")},
        action="supplier_payment.scheduled",
        entity_type="supplier_payment_schedule",
        callback=schedule,
    )


@router.get(
    "/expense-rules",
    response_model=list[ExpenseRuleRead],
    summary="Listar reglas para reconocer gastos bancarios",
)
async def get_expense_rules(
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:read"))],
) -> list[ExpenseRuleRead]:
    items = await payables.list_rules(session, tenant_id=context.tenant_id)
    return [ExpenseRuleRead.model_validate(item) for item in items]


@router.get("/purchase-tax-rules", response_model=list[PurchaseTaxRuleRead])
async def get_purchase_tax_rules(
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:read"))],
) -> list[PurchaseTaxRuleRead]:
    rules = await purchase_tax_rules.list_rules(session, context)
    return [PurchaseTaxRuleRead.model_validate(rule) for rule in rules]


@router.put("/purchase-tax-rules/{supplier_ruc}", response_model=PurchaseTaxRuleRead)
async def put_purchase_tax_rule(
    supplier_ruc: Annotated[str, Path(pattern=r"^[0-9]{13}$")],
    data: PurchaseTaxRuleUpdate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[
        AuthContext, Depends(require_scopes("organization:write", "payables:write"))
    ],
) -> dict[str, object]:
    if context.actor_type != "USER" or not context.roles.intersection({"owner", "admin"}):
        raise HTTPException(status_code=403, detail="Solo un administrador puede guardar reglas")

    async def save() -> tuple[str, dict[str, object]]:
        rule = await purchase_tax_rules.save_rule(session, context, supplier_ruc, data)
        return str(rule.id), PurchaseTaxRuleRead.model_validate(rule).model_dump(
            mode="json", by_alias=True
        )

    return await execute_idempotent(
        session,
        context=context,
        operation="purchase_tax_rules.save",
        idempotency_key=idempotency_key,
        request_payload={"supplierRuc": supplier_ruc, **data.model_dump(mode="json")},
        action="purchase_tax_rule.saved",
        entity_type="purchase_tax_rule",
        callback=save,
        audit_details={"active": data.active, "tax_classification": data.tax_classification},
    )


@router.post(
    "/expense-rules",
    response_model=ExpenseRuleRead,
    status_code=201,
    summary="Crear una regla de reconocimiento de gastos",
)
async def post_expense_rule(
    data: ExpenseRuleCreate,
    idempotency_key: IdempotencyKey,
    session: Session,
    context: Annotated[AuthContext, Depends(require_scopes("payables:write"))],
) -> dict[str, object]:
    async def create() -> tuple[str, dict[str, object]]:
        item = await payables.create_rule(session, context, data)
        response = ExpenseRuleRead.model_validate(item).model_dump(mode="json", by_alias=True)
        return str(item.id), response

    return await execute_idempotent(
        session,
        context=context,
        operation="expense_rules.create",
        idempotency_key=idempotency_key,
        request_payload=data.model_dump(mode="json"),
        action="expense_rule.created",
        entity_type="expense_recognition_rule",
        callback=create,
    )


def _parse_allocations(value: str | None) -> list[BankDebitAllocationInput]:
    if not value:
        return []
    try:
        raw = json.loads(value)
        return TypeAdapter(list[BankDebitAllocationInput]).validate_python(raw)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail="Invalid debit allocations") from exc


@router.post(
    "/finance/bank-statements",
    response_model=BankStatementImportRead,
    summary="Conciliar un extracto con CxC y CxP",
)
async def post_finance_bank_statement(
    file: Annotated[UploadFile, File()],
    period: Annotated[str, Form(pattern=r"^\d{4}-\d{2}$")],
    session: Session,
    context: Annotated[
        AuthContext,
        Depends(require_scopes("receivables:write", "payables:write")),
    ],
    apply: Annotated[bool, Form()] = False,
    debit_allocations: Annotated[str | None, Form(alias="debitAllocations")] = None,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, object]:
    try:
        period_date = datetime.strptime(period, "%Y-%m").date().replace(day=1)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Period must use YYYY-MM") from exc
    allocations = _parse_allocations(debit_allocations)
    content = await file.read(bank_reconciliation.MAX_BANK_STATEMENT_BYTES + 1)
    file_name = file.filename or "estado-bancario.txt"
    if not apply:
        result = await bank_reconciliation.import_bank_statement(
            session,
            context=context,
            file_name=file_name,
            content=content,
            period=period_date,
            apply=False,
            correlation_id=str(uuid.uuid4()),
            idempotency_key=f"preview-{uuid.uuid4()}",
            debit_allocations=allocations,
            process_debits=True,
        )
        return result.model_dump(mode="json", by_alias=True)
    if idempotency_key is None or not 16 <= len(idempotency_key) <= 128:
        raise HTTPException(
            status_code=422,
            detail="An Idempotency-Key between 16 and 128 characters is required",
        )

    async def reconcile() -> tuple[str, dict[str, object]]:
        result = await bank_reconciliation.import_bank_statement(
            session,
            context=context,
            file_name=file_name,
            content=content,
            period=period_date,
            apply=True,
            correlation_id=str(uuid.uuid4()),
            idempotency_key=idempotency_key,
            debit_allocations=allocations,
            process_debits=True,
        )
        return str(context.tenant_id), result.model_dump(mode="json", by_alias=True)

    return await execute_idempotent(
        session,
        context=context,
        operation="finance.bank_statement.reconcile",
        idempotency_key=idempotency_key,
        request_payload={
            "file_name": file_name,
            "sha256": hashlib.sha256(content).hexdigest(),
            "period": period,
            "debit_allocations": [item.model_dump(mode="json") for item in allocations],
        },
        action="bank_statement.reconciled",
        entity_type="bank_statement_import",
        callback=reconcile,
    )
