"""Shared application-level error types for future engine boundaries."""


class ApplicationError(Exception):
    """Base class for expected application errors."""


class ConflictError(ApplicationError):
    """Raised when a requested resource conflicts with current state."""


class NotFoundError(ApplicationError):
    """Raised when a requested domain resource does not exist."""
