import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Generic, Protocol, TypeVar

T = TypeVar("T")


class Clock(Protocol):
    def now(self) -> float: ...
    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class UpstreamUnavailable(RuntimeError):
    def __init__(self, upstream: str, reason: str = "unavailable") -> None:
        super().__init__(f"{upstream}:{reason}")
        self.upstream = upstream
        self.reason = reason


class UpstreamRateLimited(UpstreamUnavailable):
    def __init__(self, upstream: str, retry_after: float | None = None) -> None:
        super().__init__(upstream, "rate_limited")
        self.retry_after = retry_after


@dataclass
class CircuitBreaker:
    name: str
    clock: Clock = field(default_factory=SystemClock)
    failure_threshold: int = 2
    recovery_seconds: float = 5.0
    state: BreakerState = BreakerState.CLOSED
    failures: int = 0
    opened_at: float | None = None
    _probe_active: bool = False

    def allow(self) -> bool:
        if self.state == BreakerState.OPEN:
            if self.opened_at is None or self.clock.now() - self.opened_at < self.recovery_seconds:
                return False
            self.state = BreakerState.HALF_OPEN
        if self.state == BreakerState.HALF_OPEN:
            if self._probe_active:
                return False
            self._probe_active = True
        return True

    def success(self) -> None:
        self.state = BreakerState.CLOSED
        self.failures = 0
        self.opened_at = None
        self._probe_active = False

    def failure(self) -> None:
        self._probe_active = False
        self.failures += 1
        if self.state == BreakerState.HALF_OPEN or self.failures >= self.failure_threshold:
            self.state = BreakerState.OPEN
            self.opened_at = self.clock.now()

    def snapshot(self) -> dict[str, object]:
        return {"upstream": self.name, "state": self.state.value, "failures": self.failures}


@dataclass(frozen=True)
class RetryPolicy:
    timeout_seconds: float = 8.0
    max_attempts: int = 3
    base_delay_seconds: float = 0.1
    max_delay_seconds: float = 2.0
    jitter_ratio: float = 0.2


@dataclass
class ResilientCall(Generic[T]):
    name: str
    breaker: CircuitBreaker
    policy: RetryPolicy = field(default_factory=RetryPolicy)
    clock: Clock = field(default_factory=SystemClock)
    random_source: random.Random = field(default_factory=lambda: random.Random(42))

    async def run(self, operation: Callable[[], Awaitable[T]], *, idempotent: bool = True) -> T:
        if not self.breaker.allow():
            raise UpstreamUnavailable(self.name, "circuit_open")
        attempts = self.policy.max_attempts if idempotent else 1
        last: BaseException | None = None
        for attempt in range(attempts):
            try:
                async with asyncio.timeout(self.policy.timeout_seconds):
                    result = await operation()
                self.breaker.success()
                return result
            except asyncio.CancelledError:
                raise
            except BaseException as exc:
                last = exc
                self.breaker.failure()
                if attempt + 1 >= attempts:
                    break
                retry_after = getattr(exc, "retry_after", None)
                delay = float(retry_after) if retry_after is not None else min(
                    self.policy.max_delay_seconds, self.policy.base_delay_seconds * (2**attempt)
                )
                jitter = delay * self.policy.jitter_ratio * self.random_source.random()
                await self.clock.sleep(delay + jitter)
                if self.breaker.state == BreakerState.OPEN:
                    # Retries in the same bounded call are allowed; new calls are rejected.
                    self.breaker.state = BreakerState.HALF_OPEN
                    self.breaker._probe_active = True
        if isinstance(last, UpstreamUnavailable):
            raise last
        if isinstance(last, TimeoutError):
            raise UpstreamUnavailable(self.name, "timeout") from None
        raise UpstreamUnavailable(self.name, "failed") from last
