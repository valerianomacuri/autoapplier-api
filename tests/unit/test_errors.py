import httpx
import openai
import pytest
from langgraph.errors import GraphRecursionError
from tests.fake_llm import Transient503

from autoapplier.infrastructure.agent.errors import LlmOutputInvalid, classify_error, is_transient


class _Status(Exception):
    def __init__(self, status_code: int):
        self.status_code = status_code


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError(),
        ConnectionResetError(),
        httpx.ReadTimeout("t"),
        httpx.ConnectError("c"),
        Transient503(),
        _Status(429),
        _Status(500),
        _Status(502),
    ],
)
def test_transient_errors(exc):
    assert is_transient(exc)


@pytest.mark.parametrize(
    "exc",
    [ValueError("x"), KeyError("k"), LlmOutputInvalid(), _Status(400), _Status(401), _Status(404)],
)
def test_non_transient_errors(exc):
    assert not is_transient(exc)


def test_openai_error_types_are_transient():
    request = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    assert is_transient(openai.APIConnectionError(request=request))
    assert is_transient(openai.APITimeoutError(request=request))


def test_classify_error_codes():
    assert classify_error(LlmOutputInvalid()) == (
        "LLM_OUTPUT_INVALID",
        "El modelo devolvió una respuesta que no pude usar. Inténtalo de nuevo.",
        True,
    )
    code, _, retryable = classify_error(Transient503())
    assert (code, retryable) == ("UPSTREAM_ERROR", True)
    code, _, retryable = classify_error(GraphRecursionError("loop"))
    assert (code, retryable) == ("AGENT_ERROR", False)
    code, message, retryable = classify_error(ValueError("secreto interno"))
    assert (code, retryable) == ("AGENT_ERROR", True)
    assert "secreto" not in message  # el detalle nunca llega al cliente
