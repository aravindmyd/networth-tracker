"""Service-layer exceptions."""


class DomainError(Exception):
    """A business-rule violation (maps to a 4xx)."""


class NotFoundError(DomainError):
    """Requested entity does not exist in this household."""


class ConflictError(DomainError):
    """Request conflicts with existing state (maps to HTTP 409)."""


class RestoreOutcomeUnconfirmedError(DomainError):
    """A restore commit acknowledgement failed and the outcome could not be verified."""
