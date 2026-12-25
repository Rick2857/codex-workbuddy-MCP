"""Stable error codes so MCP callers can branch without matching local prose."""


class BridgeError(ValueError):
    """A rejected operation. Subclassing ValueError keeps older callers working."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class BusyError(RuntimeError):
    """The task is queued or running (TASK_BUSY), or the database is locked (DB_BUSY)."""

    def __init__(self, message: str, code: str = "TASK_BUSY"):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class ReadOnlyError(PermissionError):
    """The server was started without --write."""

    def __init__(self, message: str, code: str = "READ_ONLY"):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
