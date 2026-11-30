from dataclasses import dataclass, field

import pytest

from app.resilience import (
    BreakerState,
    CircuitBreaker,
    ResilientCall,
    RetryPolicy,
    UpstreamRateLimited,
    UpstreamUnavailable,
)


@dataclass
class FakeClock:
    value: float = 0
    sleeps: list[float] = field(default_factory=list)

    def now(self) -> float:
        return self.value

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.value += seconds


async def test_retry_backoff_honors_retry_after_with_injected_clock() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker("llm", clock=clock, failure_threshold=3)
    attempts = 0

    async def operation() -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise UpstreamRateLimited("llm", retry_after=2.5)
        return "ok"

    result = await ResilientCall(
        "llm",
        breaker,
        RetryPolicy(max_attempts=2, jitter_ratio=0),
        clock=clock,
    ).run(operation)
    assert result == "ok"
    assert clock.sleeps == [2.5]
    assert breaker.state == BreakerState.CLOSED


async def test_circuit_breaker_closed_open_half_open_recovery() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker("vector_db", clock=clock, failure_threshold=2, recovery_seconds=5)
    assert breaker.allow() and breaker.state == BreakerState.CLOSED
    breaker.failure()
    breaker.failure()
    assert breaker.state == BreakerState.OPEN
    assert not breaker.allow()
    clock.value = 5
    assert breaker.allow() and breaker.state == BreakerState.HALF_OPEN
    breaker.success()
    assert breaker.state == BreakerState.CLOSED


async def test_non_idempotent_call_is_never_retried() -> None:
    clock = FakeClock()
    attempts = 0

    async def operation() -> None:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("write may have happened")

    with pytest.raises(UpstreamUnavailable):
        await ResilientCall(
            "tools",
            CircuitBreaker("tools", clock=clock),
            RetryPolicy(max_attempts=3, jitter_ratio=0),
            clock=clock,
        ).run(operation, idempotent=False)
    assert attempts == 1
    assert not clock.sleeps
