import logging
import threading
import time
from collections.abc import Callable

from app.llm.transport import ModelCallFailed, ModelThrottled, TransientModelError
from app.resilience import (
    CircuitBreaker,
    CircuitOpen,
    RateLimiter,
    RateLimitExceeded,
    RetryPolicy,
    retry_with_jitter,
)
from app.service.diagnosis_model import ModelUnavailable

logger = logging.getLogger(__name__)


class ModelGuard:
    """Bulkhead, rate limiter, circuit breaker and retries with jitter around every model call.

    The bulkhead never queues: when all slots are busy the call fails at once, so a slow model
    cannot hold the request threads of the service. The rate limiter keeps the calls under the
    provider quota; a throttled answer is retried with longer pauses and never opens the breaker.
    """

    def __init__(
        self,
        breaker: CircuitBreaker,
        retry: RetryPolicy,
        bulkhead_size: int,
        throttle_retry: RetryPolicy | None = None,
        rate_limiter: RateLimiter | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._breaker = breaker
        self._retry = retry
        self._throttle_retry = throttle_retry or retry
        self._rate_limiter = rate_limiter
        self._bulkhead = threading.BoundedSemaphore(bulkhead_size)
        self._sleep = sleep

    def call[T](self, operation: Callable[[], T]) -> T:
        """Raises ModelUnavailable when the model cannot be used."""
        if not self._bulkhead.acquire(blocking=False):
            raise ModelUnavailable("the model bulkhead is full")
        try:
            return retry_with_jitter(
                lambda: self._with_throttle_retries(operation),
                self._retry,
                (TransientModelError,),
                sleep=self._sleep,
            )
        except CircuitOpen as error:
            raise ModelUnavailable("the model circuit breaker is open") from error
        except RateLimitExceeded as error:
            logger.warning("model rate limit reached", extra={"reason": str(error)})
            raise ModelUnavailable("the model rate limit is reached") from error
        except ModelThrottled as error:
            raise ModelUnavailable("the model is throttled") from error
        except ModelCallFailed as error:
            raise ModelUnavailable("the model call failed") from error
        finally:
            self._bulkhead.release()

    def _with_throttle_retries[T](self, operation: Callable[[], T]) -> T:
        return retry_with_jitter(
            lambda: self._breaker.call(
                lambda: self._limited(operation), (ModelCallFailed,), (ModelThrottled,)
            ),
            self._throttle_retry,
            (ModelThrottled,),
            sleep=self._sleep,
        )

    def _limited[T](self, operation: Callable[[], T]) -> T:
        if self._rate_limiter is not None:
            self._rate_limiter.acquire()
        return operation()
