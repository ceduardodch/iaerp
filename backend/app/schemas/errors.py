import uuid
from datetime import datetime
from typing import Literal

from pydantic import ConfigDict, Field

from app.schemas.base import APIModel

ErrorSource = Literal["API", "WORKER", "FRONTEND", "IMPORT"]


class ApplicationErrorRead(APIModel):
    id: uuid.UUID
    source: ErrorSource
    level: Literal["ERROR", "WARNING"]
    code: str
    message: str
    error_type: str
    correlation_id: uuid.UUID | None
    occurred_at: datetime
    request_method: str | None = None
    route: str | None = None
    status_code: int | None = None
    attempts: int | None = None


class ApplicationErrorPage(APIModel):
    items: list[ApplicationErrorRead]
    has_more: bool


class ApplicationErrorExport(APIModel):
    schema_version: int = 1
    generated_at: datetime
    from_: datetime | None = Field(default=None, serialization_alias="from")
    to: datetime
    items: list[ApplicationErrorRead]
    truncated: bool
    limit: int = 5000


class ClientErrorReport(APIModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    event_id: uuid.UUID
    source: Literal["window.onerror", "unhandledrejection", "error-boundary"]
    kind: Literal[
        "Error", "TypeError", "RangeError", "ReferenceError", "SyntaxError", "UnknownError"
    ]
    correlation_id: uuid.UUID | None = None
