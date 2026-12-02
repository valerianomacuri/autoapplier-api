from datetime import UTC, datetime, timedelta

import pytest

from autoapplier.domain.errors import RateLimited
from autoapplier.infrastructure.http.rate_limit import RateLimiter
from autoapplier.infrastructure.http.security_headers import SecurityHeadersMiddleware


class FixedClock:
    def __init__(self) -> None:
        self.current = datetime(2026, 1, 1, tzinfo=UTC)

    def now(self) -> datetime:
        return self.current

    def advance(self, **kw: float) -> None:
        self.current += timedelta(**kw)


def test_allows_up_to_the_limit_then_blocks_with_retry_after():
    clock = FixedClock()
    limiter = RateLimiter(clock)
    for _ in range(10):
        limiter.hit("email", "u1", 10)
    with pytest.raises(RateLimited) as exc:
        limiter.hit("email", "u1", 10)
    assert exc.value.details["retryAfterS"] == 6  # 10/min → 1 token cada 6 s


def test_tokens_refill_over_time():
    clock = FixedClock()
    limiter = RateLimiter(clock)
    for _ in range(20):
        limiter.hit("chat", "u1", 20)
    clock.advance(seconds=3)  # 20/min → 1 token cada 3 s
    limiter.hit("chat", "u1", 20)
    with pytest.raises(RateLimited):
        limiter.hit("chat", "u1", 20)


def test_buckets_are_per_user_and_per_bucket():
    limiter = RateLimiter(FixedClock())
    limiter.hit("chat", "u1", 1)
    limiter.hit("chat", "u2", 1)  # otro usuario
    limiter.hit("email", "u1", 1)  # otro bucket
    with pytest.raises(RateLimited):
        limiter.hit("chat", "u1", 1)


async def test_security_headers_middleware():
    sent: list[dict] = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "GET", "path": "/", "headers": []}
    await SecurityHeadersMiddleware(app, hsts=False)(scope, None, send)
    headers = dict(sent[0]["headers"])
    assert headers[b"x-content-type-options"] == b"nosniff"
    assert headers[b"x-frame-options"] == b"DENY"
    assert headers[b"referrer-policy"] == b"no-referrer"
    assert b"strict-transport-security" not in headers

    sent.clear()
    await SecurityHeadersMiddleware(app, hsts=True)(scope, None, send)
    assert b"strict-transport-security" in dict(sent[0]["headers"])
