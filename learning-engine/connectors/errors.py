"""
Connector-specific error types.

These allow the sync manager to distinguish between
recoverable errors (rate limit → retry) vs. fatal errors
(expired token → stop syncing, alert admin).
"""


class ConnectorError(Exception):
    """Base for all connector errors."""

    def __init__(self, message: str, integration_type: str = "unknown"):
        self.integration_type = integration_type
        super().__init__(message)


class CredentialExpiredError(ConnectorError):
    """Token is invalid or expired. Admin must reconnect."""


class CredentialMissingError(ConnectorError):
    """Required credentials not provided in config."""


class InsufficientPermissionsError(ConnectorError):
    """Token works but lacks required permissions/scopes."""


class RateLimitError(ConnectorError):
    """API rate limit hit. Retry after delay."""

    def __init__(
        self,
        message: str,
        retry_after_seconds: float = 60,
        integration_type: str = "unknown",
    ):
        self.retry_after_seconds = retry_after_seconds
        super().__init__(message, integration_type)


class ConnectorValidationError(ConnectorError):
    """Credential validation failed for an unexpected reason."""
