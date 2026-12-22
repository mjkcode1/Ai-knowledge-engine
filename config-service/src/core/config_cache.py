"""
Config cache for frequently accessed configuration.

Caches channel configs, team configs, and use case definitions
to reduce database queries. TTL-based expiration.

Ported from IncidentFox config_cache.py.
"""

import asyncio
import logging
import time
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


class ConfigCache:
    """
    In-memory TTL cache for configuration data.

    Thread-safe for concurrent async access.
    """

    def __init__(self, default_ttl: int = 60):
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._default_ttl = default_ttl
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> Optional[Any]:
        async with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None
            if time.time() > entry["expires_at"]:
                del self._cache[key]
                return None
            return entry["value"]

    async def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        ttl = ttl if ttl is not None else self._default_ttl
        async with self._lock:
            self._cache[key] = {
                "value": value,
                "expires_at": time.time() + ttl,
            }

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._cache.pop(key, None)

    async def clear(self) -> None:
        async with self._lock:
            self._cache.clear()

    async def get_or_set(self, key: str, factory, ttl: Optional[int] = None) -> Any:
        """Get from cache, or call factory() and cache the result."""
        value = await self.get(key)
        if value is not None:
            return value
        value = await factory()
        if value is not None:
            await self.set(key, value, ttl)
        return value

    @property
    def size(self) -> int:
        return len(self._cache)


config_cache = ConfigCache(default_ttl=60)


async def get_cached_channel(channel_id: str, db_factory) -> Optional[Dict[str, Any]]:
    """Get channel config with caching."""
    return await config_cache.get_or_set(
        f"channel:{channel_id}",
        lambda: db_factory(channel_id),
        ttl=30,
    )


async def get_cached_team(team_id: str, db_factory) -> Optional[Dict[str, Any]]:
    """Get team config with caching."""
    return await config_cache.get_or_set(
        f"team:{team_id}",
        lambda: db_factory(team_id),
        ttl=60,
    )


async def invalidate_channel(channel_id: str) -> None:
    """Invalidate channel cache (call after updates)."""
    await config_cache.delete(f"channel:{channel_id}")


async def invalidate_team(team_id: str) -> None:
    """Invalidate team cache (call after updates)."""
    await config_cache.delete(f"team:{team_id}")
