"""Delete empty explorer containers without deleting fiscal evidence or periods."""

import hashlib
import json

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthContext
from app.models.regulatory import (
    RegulatoryCase,
    RegulatoryDocument,
    RegulatoryFiling,
    RegulatoryFolderName,
)
from app.schemas.regulatory import CaseDelete, FolderDelete, FolderDeleted


def case_path(case: RegulatoryCase) -> list[str]:
    return [
        case.authority,
        *([case.jurisdiction] if case.jurisdiction else []),
        case.obligation,
        str(case.year),
    ]


async def delete_empty_folder(
    session: AsyncSession, context: AuthContext, data: FolderDelete | CaseDelete
) -> tuple[str, FolderDeleted]:
    """Called inside execute_idempotent, whose tenant lock serializes all writes.

    Upload, filing, create and rename use the same lock. Checking emptiness and
    deleting containers therefore cannot race an attachment or a new child.
    """
    if isinstance(data, FolderDelete) and len(data.path) == 1:
        raise HTTPException(422, "No se pueden borrar las carpetas de organismos.")
    rows = list(
        await session.scalars(
            select(RegulatoryCase)
            .where(RegulatoryCase.tenant_id == context.tenant_id)
            .order_by(RegulatoryCase.id)
            .with_for_update()
        )
    )
    if isinstance(data, CaseDelete):
        selected = [row for row in rows if row.id == data.id]
        identity = str(data.id)
    else:
        # Exact classification segments, never display aliases or text prefixes.
        selected = [row for row in rows if case_path(row)[: len(data.path)] == data.path]
        canonical = json.dumps(data.path, ensure_ascii=False, separators=(",", ":"))
        identity = hashlib.sha256(canonical.encode()).hexdigest()
    if not selected:
        raise HTTPException(404, "Carpeta o expediente no encontrado.")
    ids = [row.id for row in selected]
    counts = []
    for model in (RegulatoryDocument, RegulatoryFiling):
        counts.append(
            await session.scalar(
                select(func.count())
                .select_from(model)
                .where(model.tenant_id == context.tenant_id, model.case_id.in_(ids))
            )
            or 0
        )
    if any(counts):
        raise HTTPException(
            409,
            f"La carpeta contiene {counts[0]} documentos y {counts[1]} presentaciones. "
            "Sólo se pueden borrar carpetas y expedientes vacíos.",
        )
    deleted_ids = set(ids)
    remaining = [case_path(row) for row in rows if row.id not in deleted_ids]
    removed_paths = [case_path(row) for row in selected]
    overrides = list(
        await session.scalars(
            select(RegulatoryFolderName).where(RegulatoryFolderName.tenant_id == context.tenant_id)
        )
    )
    deleted_names = 0
    for folder in overrides:
        path = json.loads(folder.path)
        # Remove aliases only for ancestor folders that actually disappear.
        if (
            len(path) > 1
            and any(parts[: len(path)] == path for parts in removed_paths)
            and not any(parts[: len(path)] == path for parts in remaining)
        ):
            await session.delete(folder)
            deleted_names += 1
    for row in selected:
        await session.delete(row)
    await session.flush()
    return identity, FolderDeleted(deleted_case_ids=ids, deleted_folder_names=deleted_names)
