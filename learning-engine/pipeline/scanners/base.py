"""
Base scanner interface for data source scanning.

Scanners extract raw messages/documents from various sources
(Slack, GitHub, Notion, etc.) for the learning pipeline to process.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncIterator, Dict, List, Optional


@dataclass
class ScannedMessage:
    """A message or document extracted from a source."""

    content: str
    source_type: str
    source_id: Optional[str] = None
    author: Optional[str] = None
    timestamp: Optional[datetime] = None
    thread_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_thread_reply(self) -> bool:
        return self.thread_id is not None


@dataclass
class ScanResult:
    """Result of a scanning operation."""

    messages: List[ScannedMessage]
    total_scanned: int
    cursor: Optional[str] = None  # For pagination / resumption
    source_type: str = ""
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_scanned": self.total_scanned,
            "messages_extracted": len(self.messages),
            "source_type": self.source_type,
            "has_more": self.cursor is not None,
            "errors": self.errors,
        }


class BaseScanner(ABC):
    """Base class for all source scanners."""

    source_type: str = "unknown"

    @abstractmethod
    async def scan_history(
        self,
        *,
        limit: Optional[int] = None,
        since: Optional[datetime] = None,
        cursor: Optional[str] = None,
    ) -> ScanResult:
        """Scan historical messages/documents."""
        pass

    @abstractmethod
    async def scan_new(
        self,
        *,
        since_cursor: Optional[str] = None,
    ) -> ScanResult:
        """Scan for new messages since last scan."""
        pass

    async def scan_stream(
        self,
        *,
        since: Optional[datetime] = None,
        batch_size: int = 100,
    ) -> AsyncIterator[List[ScannedMessage]]:
        """Stream messages in batches (for large histories)."""
        cursor = None
        while True:
            result = await self.scan_history(
                limit=batch_size, since=since, cursor=cursor
            )
            if result.messages:
                yield result.messages
            if result.cursor is None:
                break
            cursor = result.cursor
