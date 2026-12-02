"""Modelo juez de DeepEval: `ChatOpenAI` con el modelo configurado en `OPENAI_CHAT_MODEL`.

Se usa un wrapper propio (en vez del nombre de modelo) para no depender de la lista de modelos
conocidos por DeepEval y para respetar timeouts/reintentos de `Settings`.
"""

from typing import Any

from deepeval.models import DeepEvalBaseLLM
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, SecretStr

from autoapplier.infrastructure.config.settings import Settings


class OpenAIJudge(DeepEvalBaseLLM):
    def __init__(self, settings: Settings):
        self._settings = settings
        super().__init__(settings.openai_chat_model)

    def load_model(self) -> ChatOpenAI:
        return ChatOpenAI(
            model=self._settings.openai_chat_model,
            temperature=0,
            timeout=self._settings.openai_timeout_s,
            max_retries=self._settings.openai_max_retries,
            reasoning_effort=self._settings.openai_reasoning_effort or None,
            api_key=SecretStr(self._settings.openai_api_key),
        )

    def _runnable(self, schema: type[BaseModel] | None):
        model = self.load_model() if self.model is None else self.model
        return model.with_structured_output(schema, method="json_schema") if schema else model

    @staticmethod
    def _unwrap(result: Any, schema: type[BaseModel] | None) -> Any:
        return result if schema else result.content

    def generate(self, prompt: str, schema: type[BaseModel] | None = None) -> Any:
        return self._unwrap(self._runnable(schema).invoke(prompt), schema)

    async def a_generate(self, prompt: str, schema: type[BaseModel] | None = None) -> Any:
        return self._unwrap(await self._runnable(schema).ainvoke(prompt), schema)

    def get_model_name(self) -> str:
        return self._settings.openai_chat_model
