import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, model_validator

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


class FilingBase(RegulatoryModel):
    reference: str = Field(min_length=1, max_length=150)
    filed_on: date
    declaration_document_id: uuid.UUID
    receipt_document_id: uuid.UUID
    supersedes_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=500)
    amounts: list[DeclaredAmount] = Field(default_factory=list, max_length=150)


class FilingCreate(FilingBase):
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
