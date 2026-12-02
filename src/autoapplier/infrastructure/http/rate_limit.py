import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

from fastapi import Depends, Request

from autoapplier.application.dto.auth import UserView
from autoapplier.application.ports.auth import Clock
from autoapplier.domain.errors import RateLimited
from autoapplier.infrastructure.http.dependencies import get_current_user

Bucket = Literal["chat", "email"]


@dataclass(slots=True)
class _State:
    tokens: float
    updated: datetime


class RateLimiter:
    """Token bucket en memoria por (bucket, usuario). Capacidad = límite por minuto."""

    def __init__(self, clock: Clock):
        self._clock = clock
        self._state: dict[tuple[str, str], _State] = {}

    def hit(self, bucket: str, user_id: str, per_minute: int) -> None:
        """Consume un token o lanza `RateLimited` (429) con `retryAfterS` en `details`."""
        now = self._clock.now()
        rate = per_minute / 60  # tokens por segundo
        state = self._state.get((bucket, user_id))
        if state is None:
            state = _State(tokens=float(per_minute), updated=now)
            self._state[(bucket, user_id)] = state
        else:
            elapsed = max((now - state.updated).total_seconds(), 0.0)
            state.tokens = min(float(per_minute), state.tokens + elapsed * rate)
            state.updated = now
        if state.tokens < 1:
            retry_after = max(math.ceil((1 - state.tokens) / rate), 1)
            raise RateLimited(
                "Demasiadas solicitudes: espera un momento antes de volver a intentarlo",
                details={"retryAfterS": retry_after},
            )
        state.tokens -= 1


def rate_limited(bucket: Bucket) -> Callable[..., Awaitable[None]]:
    """Dependencia de FastAPI: `dependencies=[Depends(rate_limited("chat"))]`."""

    async def dependency(
        request: Request, current: Annotated[UserView, Depends(get_current_user)]
    ) -> None:
        settings = request.app.state.settings
        limit = (
            settings.rate_limit_chat_per_min
            if bucket == "chat"
            else settings.rate_limit_email_per_min
        )
        request.app.state.rate_limiter.hit(bucket, str(current.user.id), limit)

    return dependency
