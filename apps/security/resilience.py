"""Thread-safe Circuit Breaker and Exponential Backoff with Jitter for external service calls."""

import random
import threading
import time
from typing import Callable, TypeVar

T = TypeVar("T")


class CircuitOpenError(Exception):
    """Raised when a circuit breaker is OPEN and failing fast."""


class CircuitBreaker:
    """Thread-safe circuit breaker (CLOSED -> OPEN -> HALF_OPEN)."""

    def __init__(self, name: str, failure_threshold: int = 5, recovery_timeout: float = 30.0):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None

    def allow_request(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return True
            if (time.monotonic() - self._opened_at) >= self.recovery_timeout:
                # Half-open probe allowed
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._opened_at = time.monotonic()

    def call(self, fn: Callable[[], T]) -> T:
        if not self.allow_request():
            raise CircuitOpenError(f"Circuit breaker '{self.name}' is OPEN.")
        try:
            result = fn()
            self.record_success()
            return result
        except Exception:
            self.record_failure()
            raise


def retry_with_backoff(
    fn: Callable[[], T],
    *,
    retries: int = 2,
    base_delay: float = 0.25,
    max_delay: float = 2.0,
    retryable_exceptions: tuple[type[Exception], ...] = (Exception,),
) -> T:
    """Execute fn with bounded exponential backoff + jitter."""
    attempt = 0
    while True:
        try:
            return fn()
        except retryable_exceptions:
            if attempt >= retries:
                raise
            delay = min(max_delay, base_delay * (2**attempt))
            jitter = random.uniform(0, delay * 0.25)  # noqa: S311
            time.sleep(delay + jitter)
            attempt += 1


razorpay_circuit = CircuitBreaker("razorpay_api", failure_threshold=5, recovery_timeout=30.0)
turnstile_circuit = CircuitBreaker("cloudflare_turnstile", failure_threshold=5, recovery_timeout=30.0)
