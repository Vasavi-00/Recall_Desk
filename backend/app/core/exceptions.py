"""Domain exceptions for RecallDesk."""

from __future__ import annotations


class RecallDeskError(Exception):
    """Base application exception with HTTP status code and safe public message."""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(self, message: str, *, status_code: int | None = None, error_code: str | None = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code
        self.message = message


class ConfigurationError(RecallDeskError):
    status_code = 503
    error_code = "configuration_error"


class MemoryServiceError(RecallDeskError):
    status_code = 502
    error_code = "memory_service_error"


class MemoryUnavailableError(MemoryServiceError):
    status_code = 503
    error_code = "memory_unavailable"


class LLMServiceError(RecallDeskError):
    status_code = 502
    error_code = "llm_service_error"


class LLMTimeoutError(LLMServiceError):
    status_code = 504
    error_code = "llm_timeout"


class ValidationError(RecallDeskError):
    status_code = 422
    error_code = "validation_error"


class AuthenticationError(RecallDeskError):
    status_code = 401
    error_code = "authentication_error"


class AuthorizationError(RecallDeskError):
    status_code = 403
    error_code = "authorization_error"


class NotFoundError(RecallDeskError):
    status_code = 404
    error_code = "not_found"


class DuplicateError(RecallDeskError):
    status_code = 409
    error_code = "duplicate_resource"


class RateLimitError(RecallDeskError):
    status_code = 429
    error_code = "rate_limit_exceeded"
