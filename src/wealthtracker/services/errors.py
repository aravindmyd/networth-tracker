"""Service-layer exceptions."""


class DomainError(Exception):
    """A business-rule violation (maps to a 4xx)."""


class NotFoundError(DomainError):
    """Requested entity does not exist in this household."""


class ConflictError(DomainError):
    """Request conflicts with existing state (maps to HTTP 409)."""
