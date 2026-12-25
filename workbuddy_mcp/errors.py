"""Stable error codes so MCP callers can branch without matching local prose."""
from typing import Any


class BridgeError(ValueError):
    """A rejected operation. Subclassing ValueError keeps older callers working."""

    retryable = False

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = details or {}


class BusyError(RuntimeError):
    """The task is queued or running (TASK_BUSY), or the database is locked (DB_BUSY)."""

    retryable = True

    def __init__(self, message: str, code: str = "TASK_BUSY", details: dict[str, Any] | None = None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = details or {}


class ReadOnlyError(PermissionError):
    """The server was started without --write."""

    retryable = False

    def __init__(self, message: str, code: str = "READ_ONLY"):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details: dict[str, Any] = {}


def error_payload(error: BridgeError | BusyError | ReadOnlyError) -> dict[str, Any]:
    """Shape of the structured error carried by MCP tool error results."""
    return {"code": error.code, "message": error.message,
            "retryable": error.retryable, "details": dict(error.details)}
