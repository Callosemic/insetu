"""Shared exception types for session ledger and turn settlement transaction failures."""


class SessionRewindError(LookupError):
    """Raised when a forward-rewind target message is missing, superseded, mismatched, or invalid."""

    def __init__(self, message: str, status_code: int = 404):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class SessionNotFoundError(LookupError):
    """Raised inside a session transaction when the target session_id does not exist."""

    def __init__(self, message: str, status_code: int = 404):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class SessionActionError(RuntimeError):
    """Raised inside a session transaction when a plan_task action cannot proceed."""

    def __init__(self, message: str, status_code: int = 404):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
