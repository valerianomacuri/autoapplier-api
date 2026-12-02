from collections.abc import Sequence
from typing import Any, Protocol, TypeVar

from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from autoapplier.infrastructure.config.settings import Settings

T = TypeVar("T", bound=BaseModel)

VISIBLE_TAG = "visible"
INTERNAL_TAG = "internal"


class LlmProvider(Protocol):
    """Fábrica de modelos del agente. Se inyecta en el grafo (los tests usan un fake sin red)."""

    def structured(self, schema: type[T], *, temperature: float = 0.0) -> Runnable[Any, T]:
        """Runnable que devuelve una instancia de `schema` (salida estructurada estricta)."""
        ...

    def chat(
        self, *, temperature: float, visible: bool = False, tools: Sequence[Any] | None = None
    ) -> Runnable[Any, Any]:
        """Runnable que devuelve un `AIMessage`. `visible=True` → sus tokens llegan al usuario."""
        ...


class OpenAiLlmProvider:
    def __init__(self, settings: Settings):
        self._s = settings

    def _build(self, model: str, *, temperature: float, streaming: bool) -> ChatOpenAI:
        return ChatOpenAI(
            model=model,
            temperature=temperature,
            timeout=self._s.openai_timeout_s,
            max_retries=self._s.openai_max_retries,
            max_tokens=self._s.openai_max_output_tokens,
            streaming=streaming,
            # solo el modelo principal: el de respaldo puede no soportar el parámetro (400)
            reasoning_effort=(self._s.openai_reasoning_effort or None)
            if model == self._s.openai_chat_model
            else None,
            # sin clave la app arranca igual (el grafo se construye en el lifespan); la llamada
            # fallará con 401 y el runner la reportará como `error` SSE
            api_key=self._s.openai_api_key or "not-configured",
        )

    def _models(self) -> list[str]:
        models = [self._s.openai_chat_model]
        if self._s.openai_fallback_model and self._s.openai_fallback_model != models[0]:
            models.append(self._s.openai_fallback_model)
        return models

    def structured(self, schema: type[T], *, temperature: float = 0.0) -> Runnable[Any, T]:
        # La salida estructurada se aplica a cada modelo ANTES de `with_fallbacks`.
        runnables = [
            self._build(m, temperature=temperature, streaming=False).with_structured_output(
                schema, method="json_schema", strict=True
            )
            for m in self._models()
        ]
        return runnables[0].with_fallbacks(runnables[1:]).with_config(tags=[INTERNAL_TAG])

    def chat(
        self, *, temperature: float, visible: bool = False, tools: Sequence[Any] | None = None
    ) -> Runnable[Any, Any]:
        runnables: list[Runnable[Any, Any]] = []
        for m in self._models():
            model = self._build(m, temperature=temperature, streaming=visible)
            runnables.append(model.bind_tools(list(tools)) if tools else model)
        tag = VISIBLE_TAG if visible else INTERNAL_TAG
        return runnables[0].with_fallbacks(runnables[1:]).with_config(tags=[tag])
