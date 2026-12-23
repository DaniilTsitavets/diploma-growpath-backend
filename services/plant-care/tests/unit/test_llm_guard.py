import threading

import pytest

from app.llm.guard import ModelGuard
from app.llm.transport import ModelThrottled, PermanentModelError, TransientModelError
from app.resilience import CircuitBreaker, RateLimiter, RetryPolicy
from app.service.diagnosis_model import ModelUnavailable


def guard(
    attempts: int = 2,
    threshold: int = 5,
    bulkhead: int = 2,
    throttle_attempts: int = 3,
    rate_limiter: RateLimiter | None = None,
) -> ModelGuard:
    return ModelGuard(
        CircuitBreaker("model", threshold, 60),
        RetryPolicy(attempts, 0.1, 1),
        bulkhead,
        RetryPolicy(throttle_attempts, 1, 4),
        rate_limiter,
        sleep=lambda _: None,
    )


def test_a_transient_failure_is_retried_once():
    calls = []

    def flaky() -> str:
        calls.append(1)
        if len(calls) == 1:
            raise TransientModelError
        return "ok"

    assert guard().call(flaky) == "ok"
    assert len(calls) == 2


def test_a_permanent_failure_is_not_retried():
    calls = []

    def rejected() -> str:
        calls.append(1)
        raise PermanentModelError

    with pytest.raises(ModelUnavailable):
        guard().call(rejected)

    assert len(calls) == 1


def test_persistent_transient_failures_end_as_unavailable():
    def down() -> str:
        raise TransientModelError

    with pytest.raises(ModelUnavailable):
        guard().call(down)


def test_the_open_breaker_rejects_without_calling_the_model():
    protected = guard(attempts=1, threshold=2)
    calls = []

    def down() -> str:
        calls.append(1)
        raise TransientModelError

    for _ in range(2):
        with pytest.raises(ModelUnavailable):
            protected.call(down)
    with pytest.raises(ModelUnavailable, match="breaker"):
        protected.call(down)

    assert len(calls) == 2


def test_a_full_bulkhead_fails_at_once_and_a_slot_is_freed_afterwards():
    protected = guard(bulkhead=1)
    inside, leave = threading.Event(), threading.Event()

    def slow() -> str:
        inside.set()
        assert leave.wait(timeout=5)
        return "slow"

    worker = threading.Thread(target=protected.call, args=(slow,))
    worker.start()
    assert inside.wait(timeout=5)

    with pytest.raises(ModelUnavailable, match="bulkhead"):
        protected.call(lambda: "never runs")

    leave.set()
    worker.join(timeout=5)
    assert protected.call(lambda: "again") == "again"


def test_a_slot_is_freed_after_a_failure():
    protected = guard(bulkhead=1, attempts=1)

    def down() -> str:
        raise PermanentModelError

    for _ in range(3):
        with pytest.raises(ModelUnavailable, match="failed"):
            protected.call(down)


def throttled_then(result: str, times: int):
    calls = []

    def operation() -> str:
        calls.append(1)
        if len(calls) <= times:
            raise ModelThrottled("ThrottlingException")
        return result

    return operation, calls


def test_a_throttled_call_is_retried_and_then_succeeds():
    operation, calls = throttled_then("ok", times=2)

    assert guard().call(operation) == "ok"
    assert len(calls) == 3


def test_persistent_throttling_ends_as_unavailable_after_its_own_attempts():
    operation, calls = throttled_then("ok", times=99)

    with pytest.raises(ModelUnavailable, match="throttled"):
        guard(throttle_attempts=3).call(operation)

    assert len(calls) == 3


def test_throttling_never_opens_the_breaker():
    model_guard = guard(threshold=2, throttle_attempts=1)
    operation, _ = throttled_then("ok", times=99)

    for _ in range(5):
        with pytest.raises(ModelUnavailable, match="throttled"):
            model_guard.call(operation)

    assert model_guard.call(lambda: "healthy") == "healthy"


def test_the_rate_limiter_makes_a_call_wait_for_its_slot():
    sleeps: list[float] = []
    limiter = RateLimiter(60, 1, max_wait_seconds=5, clock=lambda: 0.0, sleep=sleeps.append)
    model_guard = guard(rate_limiter=limiter)

    assert model_guard.call(lambda: "first") == "first"
    assert model_guard.call(lambda: "second") == "second"
    assert sleeps == [1.0]


def test_a_call_whose_slot_is_too_far_away_is_unavailable():
    limiter = RateLimiter(6, 1, max_wait_seconds=5, clock=lambda: 0.0, sleep=lambda _: None)
    model_guard = guard(rate_limiter=limiter)
    model_guard.call(lambda: "first")

    with pytest.raises(ModelUnavailable, match="rate limit"):
        model_guard.call(lambda: "second")
