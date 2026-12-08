"""Request-local diagnostic marker shared across ASGI child tasks."""

from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class ErrorContext:
    captured: bool = False


error_context: ContextVar[ErrorContext | None] = ContextVar("error_context", default=None)
