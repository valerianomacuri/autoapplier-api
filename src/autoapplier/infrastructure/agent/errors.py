"""Errores del agente: clasificación de transitorios (RetryPolicy) y mapeo al evento SSE `error`."""

import httpx
import openai
from langgraph.errors import GraphRecursionError

TRANSIENT_STATUS = frozenset({408, 409, 429})


class LlmOutputInvalid(Exception):
    """El LLM devolvió algo que no se pudo usar tras el reintento con feedback."""

    code = "LLM_OUTPUT_INVALID"


def is_transient(exc: BaseException) -> bool:
    """Timeouts, errores de conexión, 429 y 5xx: vale la pena reintentar el nodo."""
    if isinstance(
        exc,
        TimeoutError
        | ConnectionError
        | httpx.TimeoutException
        | httpx.TransportError
        | openai.APIConnectionError
        | openai.APITimeoutError
        | openai.RateLimitError
        | openai.InternalServerError,
    ):
        return True
    status = getattr(exc, "status_code", None)
    return isinstance(status, int) and (status in TRANSIENT_STATUS or status >= 500)


def classify_error(exc: BaseException) -> tuple[str, str, bool]:
    """(code, message, retryable) del evento SSE `error`. El mensaje nunca incluye detalles."""
    if isinstance(exc, LlmOutputInvalid):
        return (
            LlmOutputInvalid.code,
            "El modelo devolvió una respuesta que no pude usar. Inténtalo de nuevo.",
            True,
        )
    if is_transient(exc):
        return (
            "UPSTREAM_ERROR",
            "El servicio de IA no está disponible ahora mismo. Inténtalo de nuevo en un momento.",
            True,
        )
    if isinstance(exc, GraphRecursionError):
        return "AGENT_ERROR", "La solicitud tardó demasiados pasos y se detuvo.", False
    return "AGENT_ERROR", "No pude completar la solicitud. Inténtalo de nuevo.", True
