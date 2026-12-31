"""Typed error hierarchy. Services raise these; the API layer maps them to HTTP."""


class WorkbenchError(Exception):
    """Base error with a stable code and HTTP status."""

    http_status: int = 500
    code: str = "internal_error"

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


class BadRequestError(WorkbenchError):
    http_status = 400
    code = "bad_request"


class NotFoundError(WorkbenchError):
    http_status = 404
    code = "not_found"


class ConflictError(WorkbenchError):
    http_status = 409
    code = "conflict"


class ServiceUnavailableError(WorkbenchError):
    http_status = 503
    code = "service_unavailable"


class UpstreamError(WorkbenchError):
    http_status = 502
    code = "upstream_error"


class BudgetExceededError(WorkbenchError):
    http_status = 429
    code = "budget_exceeded"


class ApprovalRequiredError(WorkbenchError):
    http_status = 403
    code = "approval_required"


class LaunchdError(WorkbenchError):
    http_status = 500
    code = "launchd_error"