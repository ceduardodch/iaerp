import unicodedata
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self, get_args

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.schemas.base import APIModel

Authority = Literal["SRI", "SCVS", "MUNICIPIO", "OTRO"]
DocumentRole = Literal["DECLARATION", "RECEIPT", "ANNEX", "PAYMENT", "COMMUNICATION"]


class RegulatoryModel(APIModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CaseCreate(RegulatoryModel):
    tax_period_id: uuid.UUID | None = None
    authority: Authority
    obligation: str = Field(min_length=1, max_length=160)
    year: int = Field(ge=1900, le=2100)
    period_label: str = Field(min_length=1, max_length=100)
    jurisdiction: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def municipality_requires_jurisdiction(self) -> Self:
        if self.authority == "MUNICIPIO" and not self.jurisdiction:
            raise ValueError("Selecciona el cantón del trámite municipal.")
        return self


class CaseRead(CaseCreate):
    id: uuid.UUID
    status: Literal["PENDING", "FILED"]


class DocumentRead(RegulatoryModel):
    id: uuid.UUID
    evidence_id: uuid.UUID
    filename: str
    role: DocumentRole
    sha256: str
    identity_status: Literal["MATCHED", "MISMATCH", "UNREADABLE"]


class DeclaredAmount(RegulatoryModel):
    code: str = Field(min_length=1, max_length=32)
    label: str = Field(min_length=1, max_length=240)
    amount: Annotated[Decimal, Field(max_digits=18, decimal_places=2)]
    page: int = Field(ge=1, le=1000)


FieldKey = Literal["ruc", "company", "authority", "period", "filedOn", "reference"]


class RegulatoryPdfField(RegulatoryModel):
    key: FieldKey
    label: str
    value: str
    page: int = Field(ge=1, le=1000)


class RegulatoryPdfExtraction(RegulatoryModel):
    status: Literal["READABLE", "PARTIAL", "UNREADABLE", "MISMATCH"]
    page_count: int = Field(ge=0, le=1000)
    fields: list[RegulatoryPdfField] = Field(default_factory=list)
    conflicting_fields: list[FieldKey] = Field(default_factory=list)
    amounts: list[DeclaredAmount] = Field(default_factory=list, max_length=150)
    warnings: list[str] = Field(default_factory=list)


class RegulatoryDocumentReading(RegulatoryPdfExtraction):
    document_id: uuid.UUID
    reader_version: Literal[1] = 1
    identity_status: Literal["MATCHED", "MISMATCH", "UNREADABLE"]
    period_mismatch: bool = False


class FilingBase(RegulatoryModel):
    reference: str = Field(min_length=1, max_length=150)
    filed_on: date
    declaration_document_id: uuid.UUID
    receipt_document_id: uuid.UUID
    supersedes_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=500)
    amounts: list[DeclaredAmount] = Field(default_factory=list, max_length=150)


class FiscalMonthLink(RegulatoryModel):
    fiscal_month: int = Field(ge=1, le=12)
    selected_filing_id: uuid.UUID | None = None
    selection_reason: str | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def check_choice(self) -> Self:
        if self.selection_reason is not None:
            self.selection_reason = self.selection_reason.strip()
            if not self.selection_reason:
                raise ValueError("Indica el respaldo que justifica la elección.")
        if bool(self.selected_filing_id) != bool(self.selection_reason):
            raise ValueError("La selección requiere la presentación y el motivo.")
        return self


class FilingCreate(FilingBase):
    fiscal_month: int | None = Field(default=None, ge=1, le=12)
    subject_ruc: str = Field(pattern=r"^[0-9]{13}$")

    @model_validator(mode="after")
    def check_source_values(self) -> Self:
        if self.supersedes_id and not self.reason:
            raise ValueError("Indica el motivo de la sustitución.")
        if len({v.code for v in self.amounts}) != len(self.amounts):
            raise ValueError("Cada casillero debe aparecer una sola vez.")
        return self


class FilingRead(FilingBase):
    id: uuid.UUID
    version: int
    confirmed_by: str


class CaseDetail(CaseRead):
    documents: list[DocumentRead]
    filings: list[FilingRead]


class RegulatoryName(RegulatoryModel):
    name: str = Field(min_length=1, max_length=160)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        if any(ch in "/\\" or unicodedata.category(ch) == "Cc" for ch in value):
            raise ValueError("Evita separadores de ruta y caracteres de control.")
        return value


class FolderName(RegulatoryName):
    path: list[Annotated[str, Field(min_length=1, max_length=160)]] = Field(
        min_length=1, max_length=4
    )

    @field_validator("path")
    @classmethod
    def check_authority(cls, path: list[str]) -> list[str]:
        if path[0] not in get_args(Authority):
            raise ValueError("Selecciona un organismo válido.")
        return path


class ItemName(RegulatoryName):
    id: uuid.UUID


class FolderRename(FolderName):
    kind: Literal["folder"]


class ItemRename(ItemName):
    kind: Literal["case", "document"]


class RegulatoryNames(RegulatoryModel):
    folders: list[FolderName]
    cases: list[ItemName]
    documents: list[ItemName]


class FolderDelete(RegulatoryModel):
    kind: Literal["folder"]
    path: list[Annotated[str, Field(min_length=1, max_length=160)]] = Field(
        min_length=1, max_length=4
    )

    @field_validator("path")
    @classmethod
    def check_authority(cls, path: list[str]) -> list[str]:
        return FolderName.check_authority(path)


class CaseDelete(RegulatoryModel):
    kind: Literal["case"]
    id: uuid.UUID


class FolderDeleted(RegulatoryModel):
    deleted_case_ids: list[uuid.UUID]
    deleted_folder_names: int = Field(ge=0)
