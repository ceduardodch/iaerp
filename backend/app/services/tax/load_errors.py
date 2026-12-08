"""Historial de carga con causas de catálogo y referencias del tenant autenticado."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import InvalidOperation

import httpx
from fastapi import HTTPException
from minio.error import S3Error
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.db.session import SessionFactory
from app.models.tax import FiscalDocument, TaxEvidence, TaxPeriod, TaxXmlRecoveryJob
from app.models.tax_load_errors import TaxLoadError
from app.services.tax.identification import DocumentOwnershipError

logger = logging.getLogger(__name__)

MESSAGES = {
    "FILE_NAME_MISSING": "La carga no incluye el nombre del archivo.",
    "FILE_EMPTY": "El archivo está vacío.",
    "FILE_TOO_LARGE": "El archivo supera el tamaño permitido.",
    "EVIDENCE_NOT_FOUND": "La evidencia no está disponible en esta empresa.",
    "INVALID_TXT": "El TXT no tiene el formato del listado de comprobantes del SRI.",
    "REPORT_EMPTY": "El reporte del SRI no contiene filas.",
    "REPORT_TYPE_INVALID": "El reporte mensual debe ser un archivo TXT.",
    "DOCUMENT_OWNERSHIP_UNVERIFIED": "No consta la empresa activa como emisor o receptor.",
    "REPORT_RECEIVER_MISMATCH": "El reporte contiene filas de otra empresa.",
    "REPORT_ACCESS_KEY_INVALID": "El reporte contiene claves de acceso incoherentes.",
    "REPORT_PERIOD_MISMATCH": "El reporte contiene filas de otro período fiscal.",
    "PARSE_ERROR": "El lector del comprobante falló por un error técnico.",
    "INVALID_XML": "El XML no se pudo leer. Revisa que sea un archivo completo y válido.",
    "INVALID_EMBEDDED_XML": "El comprobante dentro de la autorización no es un XML válido.",
    "AUTHORIZATION_ENVELOPE_REQUIRED": "Falta el sobre de autorización del SRI.",
    "DOCUMENT_NOT_AUTHORIZED": "El documento no consta autorizado en la respuesta del SRI.",
    "AUTHORIZATION_EVIDENCE_MISSING": "La autorización no contiene el comprobante o su número.",
    "XML_SIZE_INVALID": "El XML está vacío o supera el tamaño permitido.",
    "ISSUE_DATE_INVALID": "El comprobante no tiene una fecha de emisión válida.",
    "RETENTION_WITHOUT_LINES": "La retención no contiene rubros que se puedan leer.",
    "RETENTION_CATEGORY_UNSUPPORTED": "La retención contiene una categoría no reconocida.",
    "ISD_DETAIL_INVALID": "El rubro de ISD tiene código, base, porcentaje o valor inválidos.",
    "UNSUPPORTED_DOCUMENT": "El XML contiene un tipo de comprobante no admitido.",
    "ZIP_WITHOUT_XML": "El ZIP no contiene XML que se puedan procesar.",
    "DATABASE_ERROR": "No se pudo guardar el comprobante en la base de datos.",
    "SRI_NOT_AUTHORIZED": "El SRI respondió que el comprobante no está autorizado.",
    "SRI_PENDING": "El SRI todavía no ha autorizado el comprobante consultado.",
    "INVALID_ZIP": "No se pudo abrir el archivo ZIP.",
    "SRI_REDIRECT": "El servicio oficial del SRI redirigió la consulta de autorización.",
    "SRI_RESPONSE_INVALID": "El SRI respondió sin un mensaje válido de autorización.",
    "SRI_TIMEOUT": "El SRI no respondió dentro del tiempo de espera.",
    "HTTP_TIMEOUT": "El servicio no respondió dentro del tiempo de espera.",
    "HTTP_ERROR": "El servicio respondió con un error HTTP.",
    "CONNECTION_ERROR": "No se pudo conectar con el servicio.",
    "SRI_XML_UNAVAILABLE": "La consulta al SRI no devolvió el XML autorizado.",
    "DOCUMENT_UNAVAILABLE": "El comprobante ya no está disponible para esta recuperación.",
    "ACCESS_KEY_MISMATCH": "La respuesta del SRI corresponde a otra clave de acceso.",
    "RECEIVER_UNVERIFIED": "El XML no permite verificar al receptor de la compra.",
    "RECEIVER_MISMATCH": "El receptor del XML no corresponde a la empresa.",
    "AUTHORIZATION_MISMATCH": "La autorización no corresponde a la clave consultada.",
    "ISSUER_MISMATCH": "El emisor del XML no corresponde al comprobante consultado.",
    "DOCUMENT_TYPE_MISMATCH": "El tipo del XML no corresponde al comprobante consultado.",
    "PERIOD_MISMATCH": "La fecha del XML pertenece a otro período fiscal.",
    "RECOVERY_CONTEXT_MISSING": "El contexto de recuperación ya no está disponible.",
    "RECOVERED_DOCUMENT_MISMATCH": "El XML recuperado no corresponde al registro solicitado.",
    "LOAD_REJECTED": "La carga no pasó las validaciones del registro fiscal.",
    "STORAGE_ERROR": "No se pudo leer o guardar la evidencia en el almacenamiento.",
    "INGEST_ERROR": "No se pudo registrar el comprobante. Consulta el identificador del error.",
    "UNEXPECTED_ERROR": "La carga falló por un error técnico no previsto.",
}

_DETAIL_CODES = {
    "Evidence file must have a filename": "FILE_NAME_MISSING",
    "Evidence file is empty": "FILE_EMPTY",
    "Evidence file exceeds 25 MB": "FILE_TOO_LARGE",
    "Evidence not found": "EVIDENCE_NOT_FOUND",
    "TXT file is empty": "FILE_EMPTY",
    "TXT file exceeds 10 MB": "FILE_TOO_LARGE",
    "TXT does not look like an SRI receipt listing": "INVALID_TXT",
    "SRI report contains no rows": "REPORT_EMPTY",
    "Monthly received reports must be TXT files": "REPORT_TYPE_INVALID",
    "Every report row must belong to the active tenant": "REPORT_RECEIVER_MISMATCH",
    "Every report row must have a coherent SRI access key": "REPORT_ACCESS_KEY_INVALID",
    "Every report row must match reportYear and reportMonth": "REPORT_PERIOD_MISMATCH",
    "Invalid SRI XML": "INVALID_XML",
    "Invalid signed receipt XML": "INVALID_XML",
    "Invalid embedded SRI receipt": "INVALID_EMBEDDED_XML",
    "XML must use the SRI authorization envelope": "AUTHORIZATION_ENVELOPE_REQUIRED",
    "Document is not authorized by SRI": "DOCUMENT_NOT_AUTHORIZED",
    "XML lacks SRI authorization evidence": "AUTHORIZATION_EVIDENCE_MISSING",
    "XML must be between 1 byte and 2 MB": "XML_SIZE_INVALID",
    "Document has no valid issue date": "ISSUE_DATE_INVALID",
    "Retention has no valid issue date": "ISSUE_DATE_INVALID",
    "El comprobante no contiene rubros de retención": "RETENTION_WITHOUT_LINES",
    "El XML contiene una categoría de retención no reconocida. "
    "Revisa el comprobante completo antes de registrarlo.": "RETENTION_CATEGORY_UNSUPPORTED",
    "Revisa el código, la base, el porcentaje y el valor del ISD en el XML.": "ISD_DETAIL_INVALID",
    "Invalid ZIP file": "INVALID_ZIP",
    "ZIP contains no readable XML": "ZIP_WITHOUT_XML",
    "SRI response access key does not match request": "ACCESS_KEY_MISMATCH",
    "SRI response receiver does not match tenant": "RECEIVER_MISMATCH",
    "SRI authorization number does not match access key": "AUTHORIZATION_MISMATCH",
    "SRI issuer does not match access key": "ISSUER_MISMATCH",
    "SRI response issuer does not match queued document": "ISSUER_MISMATCH",
    "SRI response document type does not match queued document": "DOCUMENT_TYPE_MISMATCH",
    "SRI response belongs to a different tax period": "PERIOD_MISMATCH",
    "Recovery context no longer exists": "RECOVERY_CONTEXT_MISSING",
    "Recovered XML does not match queued fiscal document": "RECOVERED_DOCUMENT_MISMATCH",
}


@dataclass(frozen=True)
class Cause:
    code: str
    error_type: str = "ValidationError"
    http_status: int | None = None


def classify(exc: Exception, *, stage: str) -> Cause:
    # Se compara el texto solo contra constantes; jamás se conserva texto libre.
    if isinstance(exc, DocumentOwnershipError):
        return Cause("DOCUMENT_OWNERSHIP_UNVERIFIED", "HTTPException", exc.status_code)
    if isinstance(exc, HTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else ""
        code = _DETAIL_CODES.get(
            detail, "HTTP_ERROR" if exc.status_code >= 500 else "LOAD_REJECTED"
        )
        if detail.startswith("Unsupported SRI document:"):
            code = "UNSUPPORTED_DOCUMENT"
        return Cause(code, "HTTPException", exc.status_code)
    if isinstance(exc, httpx.TimeoutException):
        return Cause("SRI_TIMEOUT" if stage == "authorization" else "HTTP_TIMEOUT", "TimeoutError")
    if isinstance(exc, httpx.HTTPStatusError):
        if stage == "authorization" and exc.response.is_redirect:
            return Cause("SRI_REDIRECT", "HTTPStatusError", exc.response.status_code)
        return Cause("HTTP_ERROR", "HTTPStatusError", exc.response.status_code)
    if isinstance(exc, httpx.RequestError):
        return Cause("CONNECTION_ERROR", "ConnectionError")
    if isinstance(exc, S3Error):
        return Cause("STORAGE_ERROR", "S3Error")
    if isinstance(exc, SQLAlchemyError):
        return Cause("DATABASE_ERROR", "SQLAlchemyError")
    if isinstance(exc, InvalidOperation):
        return Cause("INVALID_XML", "InvalidOperation")
    if isinstance(exc, ValueError):
        # Los rechazos de identidad del worker usan constantes internas.
        validation_code = _DETAIL_CODES.get(str(exc))
        if validation_code:
            return Cause(validation_code, "ValidationError")
    code = {"storage": "STORAGE_ERROR", "ingest": "INGEST_ERROR", "parse": "PARSE_ERROR"}.get(
        stage, "UNEXPECTED_ERROR"
    )
    error_type = "UnexpectedError"
    for known in (ValueError, TypeError, OSError, RuntimeError, KeyError):
        if isinstance(exc, known):
            error_type = known.__name__
            break
    return Cause(code, error_type)


def correlation_uuid(value: str | uuid.UUID | None) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return uuid.uuid4()


def emit(
    *,
    cause: Cause,
    source: str,
    stage: str,
    correlation_id: uuid.UUID,
    tenant_id: uuid.UUID,
    error_id: uuid.UUID | None = None,
) -> None:
    from app.core.error_context import error_context

    state = error_context.get()
    if state is not None and source != "BULK_PREVIEW":
        state.captured = True
    try:
        logger.warning(
            json.dumps(
                {
                    "event": "tax.load.failed",
                    "level": "warning",
                    "error_id": str(error_id) if error_id else None,
                    "source": source,
                    "stage": stage,
                    "error_code": cause.code,
                    "message": MESSAGES[cause.code],
                    "error_type": cause.error_type,
                    "http_status": cause.http_status,
                    "correlation_id": str(correlation_id),
                    "tenant": hashlib.sha256(str(tenant_id).encode()).hexdigest()[:12],
                }
            )
        )
    except Exception:
        pass


async def record(
    session: AsyncSession,
    context: AuthContext,
    *,
    source: str,
    stage: str,
    cause: Cause,
    correlation_id: str | uuid.UUID | None = None,
    evidence_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    period_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
    attempt: int | None = None,
) -> TaxLoadError:
    # Un 404/403 no puede dejar referencias ajenas en el diagnóstico del actor.
    references = {}
    for key, model, value in (
        ("evidence_id", TaxEvidence, evidence_id),
        ("document_id", FiscalDocument, document_id),
        ("period_id", TaxPeriod, period_id),
        ("job_id", TaxXmlRecoveryJob, job_id),
    ):
        references[key] = (
            await session.scalar(
                select(model.id).where(
                    model.tenant_id == context.tenant_id,
                    model.id == value,
                )
            )
            if value is not None
            else None
        )
    entity = TaxLoadError(
        tenant_id=context.tenant_id,
        source=source,
        stage=stage,
        error_code=cause.code,
        message=MESSAGES[cause.code],
        error_type=cause.error_type,
        http_status=cause.http_status,
        correlation_id=correlation_uuid(correlation_id),
        attempt=attempt,
        **references,
    )
    session.add(entity)
    await session.flush()
    emit(
        cause=cause,
        source=source,
        stage=stage,
        correlation_id=entity.correlation_id,
        tenant_id=context.tenant_id,
        error_id=entity.id,
    )
    return entity


async def record_best_effort(
    session: AsyncSession,
    context: AuthContext,
    *,
    source: str,
    stage: str,
    cause: Cause,
    correlation_id: str | uuid.UUID | None = None,
    evidence_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    period_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
    attempt: int | None = None,
) -> None:
    """El fallo del diagnóstico no debe cambiar el estado o reintento de la carga."""
    try:
        async with session.begin_nested():
            await record(
                session,
                context,
                source=source,
                stage=stage,
                cause=cause,
                correlation_id=correlation_id,
                evidence_id=evidence_id,
                document_id=document_id,
                period_id=period_id,
                job_id=job_id,
                attempt=attempt,
            )
    except Exception:
        emit(
            cause=cause,
            source=source,
            stage=stage,
            correlation_id=correlation_uuid(correlation_id),
            tenant_id=context.tenant_id,
        )


async def persist(
    context: AuthContext,
    *,
    source: str,
    stage: str,
    cause: Cause,
    correlation_id: str | uuid.UUID | None = None,
    evidence_id: uuid.UUID | None = None,
    document_id: uuid.UUID | None = None,
    period_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
    attempt: int | None = None,
) -> None:
    """Protege apertura, escritura y commit del diagnóstico; conserva la causa original."""
    try:
        async with SessionFactory() as diagnostics, diagnostics.begin():
            await record(
                diagnostics,
                context,
                source=source,
                stage=stage,
                cause=cause,
                correlation_id=correlation_id,
                evidence_id=evidence_id,
                document_id=document_id,
                period_id=period_id,
                job_id=job_id,
                attempt=attempt,
            )
    except Exception:
        emit(
            cause=cause,
            source=source,
            stage=stage,
            correlation_id=correlation_uuid(correlation_id),
            tenant_id=context.tenant_id,
        )


@asynccontextmanager
async def capture_errors(
    session: AsyncSession,
    context: AuthContext,
    *,
    source: str,
    stage: str = "ingest",
    correlation_id: str | None = None,
    evidence_id: uuid.UUID | None = None,
) -> AsyncIterator[None]:
    """Guarda el diagnóstico después del rollback, sin tapar la excepción original."""
    try:
        yield
    except Exception as exc:
        cause = classify(exc, stage=stage)
        try:
            await session.rollback()
            async with SessionFactory() as diagnostics, diagnostics.begin():
                await record(
                    diagnostics,
                    context,
                    source=source,
                    stage=stage,
                    cause=cause,
                    correlation_id=correlation_id,
                    evidence_id=evidence_id,
                )
        except Exception:
            # Sin base de datos queda un log seguro; no emitir mensajes del driver.
            emit(
                cause=cause,
                source=source,
                stage=stage,
                correlation_id=correlation_uuid(correlation_id),
                tenant_id=context.tenant_id,
            )
        raise


async def list_errors(
    session: AsyncSession,
    context: AuthContext,
    *,
    since: datetime | None = None,
    job_id: uuid.UUID | None = None,
    evidence_id: uuid.UUID | None = None,
    period_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[TaxLoadError]:
    query = select(TaxLoadError).where(TaxLoadError.tenant_id == context.tenant_id)
    for column, value in (
        (TaxLoadError.job_id, job_id),
        (TaxLoadError.evidence_id, evidence_id),
        (TaxLoadError.period_id, period_id),
    ):
        if value is not None:
            query = query.where(column == value)
    if since is not None:
        if since.utcoffset() is None:
            raise HTTPException(422, "Las fechas de diagnóstico deben incluir zona horaria")
        query = query.where(TaxLoadError.created_at >= since)
    return list(
        await session.scalars(
            query.order_by(
                TaxLoadError.created_at.desc(),
                TaxLoadError.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )
    )
