"""Shared safe error registry. Never accepts free-form diagnostic text."""

import asyncio
import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fastapi import HTTPException, Request
from minio.error import S3Error
from sqlalchemy import Integer, Select, String, Uuid, cast, func, literal, select, union_all
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.error_context import error_context
from app.db.session import SessionFactory
from app.models.application_errors import ApplicationError
from app.models.platform import DeadLetter, OutboxEvent, Tenant
from app.models.tax_load_errors import TaxLoadError
from app.schemas.errors import ApplicationErrorRead, ClientErrorReport, ErrorSource
from app.services.tax.load_errors import MESSAGES as TAX_MESSAGES
from app.services.tax.load_errors import correlation_uuid as correlation_uuid

logger = logging.getLogger(__name__)
MESSAGES = {
    "HTTP_UNAUTHORIZED": "La solicitud requiere una sesión válida.",
    "HTTP_FORBIDDEN": "La cuenta no tiene permiso para esta acción.",
    "HTTP_NOT_FOUND": "No se encontró el recurso solicitado.",
    "HTTP_CONFLICT": "La operación entra en conflicto con el estado actual.",
    "HTTP_VALIDATION": "La solicitud contiene datos que no se pudieron validar.",
    "HTTP_RATE_LIMIT": "Se alcanzó el límite de solicitudes.",
    "HTTP_REJECTED": "La aplicación rechazó la solicitud.",
    "API_UNAVAILABLE": "Un servicio requerido por la API no está disponible.",
    "API_UNEXPECTED": "La API encontró un error inesperado.",
    "DATABASE_ERROR": "La operación falló al consultar o guardar en la base de datos.",
    "STORAGE_ERROR": "No se pudo acceder al almacenamiento de archivos.",
    "EXTERNAL_TIMEOUT": "Un servicio externo no respondió a tiempo.",
    "EXTERNAL_CONNECTION": "No se pudo conectar con un servicio externo.",
    "EXTERNAL_HTTP_ERROR": "Un servicio externo rechazó la solicitud.",
    "WORKER_FAILED": "Un proceso de fondo falló; revise el identificador de seguimiento.",
    "WORKER_TERMINAL": "Un proceso de fondo agotó sus intentos.",
    "FRONTEND_ERROR": "La interfaz encontró un error al mostrar o ejecutar una acción.",
}
KNOWN_TYPES = (ValueError, TypeError, KeyError, RuntimeError, TimeoutError, OSError)
CLIENT_TYPES = {"Error", "TypeError", "RangeError", "ReferenceError", "SyntaxError", "UnknownError"}


def safe_type(exc: BaseException | None) -> str:
    if isinstance(exc, HTTPException):
        return "HTTPException"
    if isinstance(exc, httpx.TimeoutException):
        return "TimeoutError"
    if isinstance(exc, httpx.TransportError):
        return "ConnectionError"
    for external_type in (SQLAlchemyError, S3Error, httpx.HTTPStatusError):
        if isinstance(exc, external_type):
            return external_type.__name__
    for known in KNOWN_TYPES:
        if isinstance(exc, known):
            return known.__name__
    return "UnexpectedError"


def http_code(status: int) -> str:
    return {
        401: "HTTP_UNAUTHORIZED",
        403: "HTTP_FORBIDDEN",
        404: "HTTP_NOT_FOUND",
        409: "HTTP_CONFLICT",
        422: "HTTP_VALIDATION",
        429: "HTTP_RATE_LIMIT",
        502: "API_UNAVAILABLE",
        503: "API_UNAVAILABLE",
        504: "API_UNAVAILABLE",
    }.get(status, "API_UNEXPECTED" if status >= 500 else "HTTP_REJECTED")


def _emit(entity: ApplicationError) -> None:
    logger.warning(
        json.dumps(
            {
                "event": "app.error",
                "timestamp": datetime.now(UTC).isoformat(),
                "level": entity.level,
                "source": entity.source,
                "error_code": entity.code,
                "message": MESSAGES[entity.code],
                "error_type": entity.error_type,
                "correlation_id": str(entity.correlation_id),
                "http_status": entity.status_code,
                "tenant": hashlib.sha256(str(entity.tenant_id).encode()).hexdigest()[:12]
                if entity.tenant_id
                else None,
            }
        )
    )


def emit(entity: ApplicationError) -> None:
    try:
        _emit(entity)
    except Exception:
        pass


async def persist(
    *,
    tenant_id: uuid.UUID | None,
    source: ErrorSource,
    code: str,
    correlation_id: str | uuid.UUID | None = None,
    exc: BaseException | None = None,
    status: int | None = None,
    method: str | None = None,
    route: str | None = None,
    attempts: int | None = None,
) -> None:
    entity = ApplicationError(
        tenant_id=tenant_id,
        source=source,
        code=code,
        level="WARNING" if status is not None and status < 500 else "ERROR",
        error_type=safe_type(exc),
        correlation_id=correlation_uuid(correlation_id),
        status_code=status,
        request_method=method,
        route=route,
        attempts=attempts,
    )
    emit(entity)  # A broken log sink must not prevent the independent DB write.
    try:
        async with asyncio.timeout(2), SessionFactory() as session, session.begin():
            session.add(entity)
            await session.flush()
    except Exception:
        # The diagnostic channel must never change the original operation/result.
        try:
            logger.warning("application_error_persistence_failed")
        except Exception:
            pass


async def capture_http(request: Request, status: int, exc: BaseException | None = None) -> None:
    state = error_context.get()
    if state is not None and state.captured:
        return
    if getattr(request.state, "error_captured", False):
        return
    request.state.error_captured = True
    route = getattr(request.scope.get("route"), "path", None)
    if isinstance(route, str) and route.endswith("/ops/client-errors"):
        return  # Do not turn rejected telemetry into new telemetry rows.
    if getattr(request.state, "tenant_id", None) is None and status < 500:
        # Access logs cover anonymous rejections; do not allow scans to fill the DB.
        return
    # Only framework route templates: an unmatched URL may contain credentials/PII.
    code = http_code(status)
    if status >= 500:
        code = {
            "SQLAlchemyError": "DATABASE_ERROR",
            "S3Error": "STORAGE_ERROR",
            "TimeoutError": "EXTERNAL_TIMEOUT",
            "ConnectionError": "EXTERNAL_CONNECTION",
            "HTTPStatusError": "EXTERNAL_HTTP_ERROR",
        }.get(safe_type(exc), code)
    await persist(
        tenant_id=getattr(request.state, "tenant_id", None),
        source="API",
        code=code,
        correlation_id=getattr(request.state, "correlation_id", None),
        exc=exc,
        status=status,
        method=request.method
        if request.method in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
        else None,
        route=route if isinstance(route, str) and len(route) <= 240 else None,
    )


async def capture_worker(event_id: uuid.UUID | None, exc: BaseException) -> None:
    """Resolve tenant from the stored event, never from task arguments/payload."""
    tenant_id = None
    correlation_id = None
    attempts = None
    try:
        async with asyncio.timeout(2), SessionFactory() as session:
            entity = await session.get(OutboxEvent, event_id) if event_id else None
            if entity:
                tenant_id, correlation_id, attempts = (
                    entity.tenant_id,
                    entity.correlation_id,
                    entity.attempts,
                )
    except Exception:
        pass
    await persist(
        tenant_id=tenant_id,
        source="WORKER",
        code="WORKER_FAILED",
        correlation_id=correlation_id,
        exc=exc,
        attempts=attempts,
    )


async def report_client_error(
    session: AsyncSession, tenant_id: uuid.UUID, report: ClientErrorReport
) -> None:
    async with session.begin():
        # Serializes the quota and duplicate check across API processes.
        await session.scalar(select(Tenant.id).where(Tenant.id == tenant_id).with_for_update())
        duplicate = await session.scalar(
            select(ApplicationError.id).where(
                ApplicationError.tenant_id == tenant_id,
                ApplicationError.client_event_id == report.event_id,
            )
        )
        if duplicate:
            return
        count = await session.scalar(
            select(func.count())
            .select_from(ApplicationError)
            .where(
                ApplicationError.tenant_id == tenant_id,
                ApplicationError.source == "FRONTEND",
                ApplicationError.created_at >= datetime.now(UTC) - timedelta(minutes=1),
            )
        )
        if count is not None and count >= 60:
            raise HTTPException(429, "Se alcanzó el límite de diagnósticos de interfaz")
        entity = ApplicationError(
            tenant_id=tenant_id,
            client_event_id=report.event_id,
            source="FRONTEND",
            level="ERROR",
            code="FRONTEND_ERROR",
            error_type=report.kind,
            correlation_id=report.correlation_id or uuid.uuid4(),
        )
        session.add(entity)
        await session.flush()
    emit(entity)


def validate_dates(since: datetime | None, until: datetime | None) -> None:
    for value in (since, until):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise HTTPException(422, "Las fechas de diagnóstico deben incluir zona horaria")
    if since is not None and until is not None and since > until:
        raise HTTPException(422, "El inicio debe ser anterior al fin")


async def list_errors(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    since: datetime | None = None,
    until: datetime | None = None,
    source: ErrorSource | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ApplicationErrorRead], bool]:
    validate_dates(since, until)
    empty_str = cast(literal(None), String())
    empty_int = cast(literal(None), Integer())
    empty_uuid = cast(literal(None), Uuid())
    projections: list[
        tuple[type[ApplicationError] | type[TaxLoadError] | type[DeadLetter], Select[Any]]
    ] = [
        (
            ApplicationError,
            select(
                ApplicationError.id.label("id"),
                ApplicationError.source.label("source"),
                ApplicationError.level.label("level"),
                ApplicationError.code.label("code"),
                ApplicationError.error_type.label("error_type"),
                ApplicationError.correlation_id.label("correlation_id"),
                ApplicationError.created_at.label("occurred_at"),
                ApplicationError.request_method.label("request_method"),
                ApplicationError.route.label("route"),
                ApplicationError.status_code.label("status_code"),
                ApplicationError.attempts.label("attempts"),
            ),
        ),
        (
            TaxLoadError,
            select(
                TaxLoadError.id,
                literal("IMPORT"),
                literal("WARNING"),
                TaxLoadError.error_code,
                TaxLoadError.error_type,
                TaxLoadError.correlation_id,
                TaxLoadError.created_at,
                empty_str,
                empty_str,
                TaxLoadError.http_status,
                TaxLoadError.attempt,
            ),
        ),
        (
            DeadLetter,
            select(
                DeadLetter.id,
                literal("WORKER"),
                literal("ERROR"),
                literal("WORKER_TERMINAL"),
                literal("UnexpectedError"),
                empty_uuid,
                DeadLetter.created_at,
                empty_str,
                empty_str,
                empty_int,
                DeadLetter.attempts,
            ),
        ),
    ]
    statements = []
    for model, statement in projections:
        statement = statement.where(model.tenant_id == tenant_id)
        if since is not None:
            statement = statement.where(model.created_at >= since)
        if until is not None:
            statement = statement.where(model.created_at <= until)
        statements.append(statement)
    combined = union_all(*statements).subquery()
    statement = select(combined)
    if source is not None:
        statement = statement.where(combined.c.source == source)
    statement = (
        statement.order_by(combined.c.occurred_at.desc(), combined.c.id.desc())
        .offset(offset)
        .limit(limit + 1)
    )
    rows = (await session.execute(statement)).mappings().all()
    items = []
    for row in rows[:limit]:
        data = dict(row)
        data["message"] = {**TAX_MESSAGES, **MESSAGES}.get(data["code"], MESSAGES["API_UNEXPECTED"])
        # Normalize SQLite's naive timestamps; PostgreSQL stores timezone-aware events.
        if data["occurred_at"].tzinfo is None:
            data["occurred_at"] = data["occurred_at"].replace(tzinfo=UTC)
        items.append(ApplicationErrorRead.model_validate(data))
    return items, len(rows) > limit
