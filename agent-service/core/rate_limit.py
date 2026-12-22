"""
In-memory rate limiting for the public API.

Token bucket algorithm per team. No external dependency needed.
Limits are configurable and can be overridden per-team later.

Default limits:
  - Runs: 60/min per team (generous for API use)
  - Knowledge queries: 120/min per team
  - Knowledge writes: 30/min per team
"""

import time
from dataclasses import dataclass, field

from fastapi import HTTPException, Request


@dataclass
class TokenBucket:
    rate: float  # tokens per second
    capacity: float  # max burst
    tokens: float = field(init=False)
    last_refill: float = field(init=False)

    def __post_init__(self):
        self.tokens = self.capacity
        self.last_refill = time.monotonic()

    def consume(self, n: int = 1) -> bool:
        now = time.monotonic()
        elapsed = now - self.last_refill
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.last_refill = now

        if self.tokens >= n:
            self.tokens -= n
            return True
        return False

    @property
    def retry_after(self) -> float:
        if self.tokens >= 1:
            return 0
        return (1 - self.tokens) / self.rate


class RateLimiter:
    """Per-team rate limiter with configurable limits per endpoint category."""

    LIMITS = {
        "runs": (60, 60),         # 60 requests/min, burst of 60
        "knowledge_read": (120, 120),  # 120 requests/min, burst of 120
        "knowledge_write": (30, 30),   # 30 requests/min, burst of 30
    }

    def __init__(self):
        # {(team_id, category): TokenBucket}
        self._buckets: dict[tuple[str, str], TokenBucket] = {}

    def _get_bucket(self, team_id: str, category: str) -> TokenBucket:
        key = (team_id, category)
        if key not in self._buckets:
            rate_per_min, burst = self.LIMITS.get(category, (60, 60))
            self._buckets[key] = TokenBucket(
                rate=rate_per_min / 60.0,
                capacity=float(burst),
            )
        return self._buckets[key]

    def check(self, team_id: str, category: str) -> None:
        """
        Check rate limit. Raises 429 if exceeded.

        Call this at the start of each endpoint handler.
        """
        bucket = self._get_bucket(team_id, category)
        if not bucket.consume():
            retry_after = bucket.retry_after
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded for {category}. Retry after {retry_after:.1f}s.",
                headers={"Retry-After": str(int(retry_after) + 1)},
            )


rate_limiter = RateLimiter()
