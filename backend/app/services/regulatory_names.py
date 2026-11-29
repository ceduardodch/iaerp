"""Nombres del explorador, independientes de las referencias de presentación."""

import json
import unicodedata
import uuid
from collections.abc import Iterable

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.regulatory import RegulatoryCase, RegulatoryDocument, RegulatoryFolderName
from app.models.tax import TaxEvidence
from app.schemas.regulatory import (
    FolderName,
    FolderRename,
    ItemName,
    ItemRename,
    RegulatoryNames,
)


async def list_names(session: AsyncSession, tenant_id: uuid.UUID) -> RegulatoryNames:
    folders = await session.scalars(
        select(RegulatoryFolderName).where(RegulatoryFolderName.tenant_id == tenant_id)
    )

    async def items(model: type[RegulatoryCase] | type[RegulatoryDocument]) -> list[ItemName]:
        rows = await session.execute(
            select(model.id, model.display_name).where(
                model.tenant_id == tenant_id, model.display_name.is_not(None)
            )
        )
        return [ItemName(id=row.id, name=row.display_name) for row in rows]

    return RegulatoryNames(
        folders=[FolderName(path=json.loads(folder.path), name=folder.name) for folder in folders],
        cases=await items(RegulatoryCase),
        documents=await items(RegulatoryDocument),
    )


_ROOT_NAMES = {
    "SRI": "SRI",
    "SCVS": "Superintendencia de Compañías",
    "MUNICIPIO": "Municipio",
    "OTRO": "Otros organismos",
}


def pdf_filename(name: str) -> str:
    return name if name.lower().endswith(".pdf") else name + ".pdf"


def ensure_available(name: str, siblings: Iterable[str]) -> None:
    key = unicodedata.normalize("NFC", name).casefold()
    if any(unicodedata.normalize("NFC", sibling).casefold() == key for sibling in siblings):
        raise HTTPException(409, "Ya existe un elemento con ese nombre en esta carpeta.")


async def rename_folder(session: AsyncSession, tenant_id: uuid.UUID, data: FolderRename) -> str:
    # Stored paths contain classification values, independent of ancestor display names.
    parent, target = data.path[:-1], data.path[-1]
    if not parent:
        children = dict(_ROOT_NAMES)
    else:
        children = {}
        case = RegulatoryCase
        paths = await session.execute(
            select(case.jurisdiction, case.obligation, case.year)
            .where(case.tenant_id == tenant_id, case.authority == parent[0])
            .distinct()
        )
        for jurisdiction, obligation, year in paths:
            parts = [parent[0], *([jurisdiction] if jurisdiction else []), obligation, str(year)]
            if parts[: len(parent)] == parent and len(parts) > len(parent):
                segment = parts[len(parent)]
                children[segment] = segment
    if target not in children:
        raise HTTPException(404, "Carpeta no encontrada.")

    # Looking up the known siblings avoids prefix matching against user-provided text.
    keys = {
        json.dumps([*parent, key], ensure_ascii=False, separators=(",", ":")): key
        for key in children
    }
    overrides = await session.scalars(
        select(RegulatoryFolderName).where(
            RegulatoryFolderName.tenant_id == tenant_id, RegulatoryFolderName.path.in_(keys.keys())
        )
    )
    folder = None
    for row in overrides:
        segment = keys[row.path]
        children[segment] = row.name
        if segment == target:
            folder = row
    del children[target]
    ensure_available(data.name, children.values())
    if folder is None:
        path = json.dumps(data.path, ensure_ascii=False, separators=(",", ":"))
        folder = RegulatoryFolderName(tenant_id=tenant_id, path=path, name=data.name)
        session.add(folder)
    else:
        folder.name = data.name
    await session.flush()
    return str(folder.id)


async def rename_item(session: AsyncSession, tenant_id: uuid.UUID, data: ItemRename) -> str:
    if data.kind == "case":
        case = RegulatoryCase
        entry = await session.scalar(
            select(case).where(case.id == data.id, case.tenant_id == tenant_id)
        )
        if entry is None:
            raise HTTPException(404, "Expediente no encontrado.")
        sibling_names = await session.scalars(
            select(func.coalesce(case.display_name, case.period_label)).where(
                case.tenant_id == tenant_id,
                case.id != data.id,
                case.authority == entry.authority,
                case.jurisdiction == entry.jurisdiction,
                case.obligation == entry.obligation,
                case.year == entry.year,
            )
        )
        ensure_available(data.name, sibling_names)
        entry.display_name = data.name
    else:
        doc = RegulatoryDocument
        item = await session.scalar(
            select(doc).where(doc.id == data.id, doc.tenant_id == tenant_id)
        )
        if item is None:
            raise HTTPException(404, "Documento no encontrado.")
        sibling_names = await session.scalars(
            select(func.coalesce(doc.display_name, TaxEvidence.filename))
            .join(TaxEvidence, TaxEvidence.id == doc.evidence_id)
            .where(
                doc.tenant_id == tenant_id,
                TaxEvidence.tenant_id == tenant_id,
                doc.id != data.id,
                doc.case_id == item.case_id,
            )
        )
        ensure_available(pdf_filename(data.name), (pdf_filename(name) for name in sibling_names))
        item.display_name = data.name
    return str(data.id)
