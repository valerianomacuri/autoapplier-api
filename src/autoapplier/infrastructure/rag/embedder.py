from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr


class OpenAIEmbedder:
    """Envuelve `OpenAIEmbeddings` (cliente creado en el primer uso: la app arranca sin API key).

    Los reintentos transitorios los cubre `max_retries` del cliente.
    """

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        dimensions: int,
        timeout_s: int,
        max_retries: int,
    ):
        self._kwargs = {
            "model": model,
            "dimensions": dimensions,
            "api_key": SecretStr(api_key),
            "timeout": timeout_s,
            "max_retries": max_retries,
        }
        self._client: OpenAIEmbeddings | None = None

    def _get(self) -> OpenAIEmbeddings:
        if self._client is None:
            self._client = OpenAIEmbeddings(**self._kwargs)
        return self._client

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._get().aembed_documents(texts)

    async def embed_query(self, text: str) -> list[float]:
        return await self._get().aembed_query(text)
