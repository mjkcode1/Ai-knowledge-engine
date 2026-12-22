"""
Base connector interface and shared models.

All pull connectors subclass BaseConnector and implement three methods:
- validate_credentials: quick check that tokens work
- fetch_all: initial full crawl
- fetch_since: incremental sync since last crawl
"""

import asyncio
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional

from connectors.errors import (
    CredentialExpiredError,
    CredentialMissingError,
    InsufficientPermissionsError,
    RateLimitError,
)

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
RETRY_BASE_DELAY = 1.0


@dataclass
class ConnectorDocument:
    """Normalized document output from any connector.

    Every connector yields these — the manager feeds them
    into TeachingInterface regardless of source.
    """

    content: str
    title: str
    source_type: str
    source_url: Optional[str] = None
    source_id: Optional[str] = None
    author: Optional[str] = None
    updated_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


class BaseConnector(ABC):
    """Base interface for all pull connectors."""

    source_type: str = "unknown"

    @abstractmethod
    async def validate_credentials(self, config: Dict[str, Any]) -> None:
        """Quick check that credentials are valid.

        Should make one lightweight API call and raise:
        - CredentialMissingError if required fields are absent
        - CredentialExpiredError if token is invalid/expired
        - InsufficientPermissionsError if token lacks scopes
        - RateLimitError if rate limited during validation
        """

    @abstractmethod
    async def fetch_all(
        self, config: Dict[str, Any]
    ) -> AsyncGenerator[ConnectorDocument, None]:
        """Initial full crawl. Yields documents one at a time."""
        yield  # type: ignore

    @abstractmethod
    async def fetch_since(
        self,
        config: Dict[str, Any],
        last_synced: Optional[datetime],
        cursor: Dict[str, Any],
    ) -> tuple[AsyncGenerator[ConnectorDocument, None], Dict[str, Any]]:
        """Incremental fetch since last sync.

        Returns (async generator of documents, updated cursor dict).
        """


async def retry_async(coro_fn, *args, retries=MAX_RETRIES, **kwargs):
    """Retry an async function with exponential backoff.

    Auth failures are re-raised immediately.
    """
    last_error = None
    for attempt in range(retries):
        try:
            return await coro_fn(*args, **kwargs)
        except (CredentialExpiredError, InsufficientPermissionsError, CredentialMissingError):
            raise
        except RateLimitError as e:
            delay = max(e.retry_after_seconds, RETRY_BASE_DELAY * (2 ** attempt))
            logger.warning(f"rate_limited attempt={attempt+1} retry_after={delay}s")
            await asyncio.sleep(delay)
            last_error = e
        except Exception as e:
            delay = RETRY_BASE_DELAY * (2 ** attempt)
            logger.warning(f"retry attempt={attempt+1}/{retries} delay={delay}s error={e}")
            await asyncio.sleep(delay)
            last_error = e
    raise last_error
