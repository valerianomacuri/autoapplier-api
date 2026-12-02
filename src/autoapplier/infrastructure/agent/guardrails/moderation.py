import logging
from typing import Protocol

from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

MAX_MODERATION_CHARS = 30_000


class Moderator(Protocol):
    async def flagged(self, text: str) -> bool:
        """True si el texto incumple las políticas de contenido."""
        ...


class OpenAiModerator:
    """OpenAI Moderation API. Si el servicio falla se deja pasar (fail-open) y se registra:
    la defensa principal (delimitar la JD como dato) y el resto de guardrails siguen activos."""

    def __init__(self, *, api_key: str, model: str, timeout_s: float):
        self._client = AsyncOpenAI(api_key=api_key or "not-configured", timeout=timeout_s)
        self._model = model

    async def flagged(self, text: str) -> bool:
        try:
            result = await self._client.moderations.create(
                model=self._model, input=text[:MAX_MODERATION_CHARS]
            )
        except Exception:
            logger.warning("moderation unavailable: input allowed", exc_info=True)
            return False
        return any(r.flagged for r in result.results)
