"""Helpers de aserción para métricas DeepEval dentro de tests async."""

import re
import unicodedata
from typing import Any

from deepeval.metrics import BaseMetric
from deepeval.test_case import LLMTestCase, ToolCall


async def assert_metrics(
    test_case: LLMTestCase, metrics: list[BaseMetric], label: str = ""
) -> None:
    """Mide cada métrica (async) y falla listando score, umbral y razón de las que no pasan."""
    failures: list[str] = []
    for metric in metrics:
        await metric.a_measure(test_case, _show_indicator=False)
        if not metric.is_successful():
            name = getattr(metric, "__name__", type(metric).__name__)
            failures.append(
                f"{name}: {metric.score:.2f} < {metric.threshold} — {getattr(metric, 'reason', '')}"
            )
    assert not failures, f"{label}\n" + "\n".join(failures)


def search_tool_calls(calls: list[dict[str, Any]]) -> list[ToolCall]:
    """`ToolCall` de DeepEval (una por nombre distinto) a partir de los tool calls del run."""
    names = dict.fromkeys(c["name"] for c in calls)
    return [ToolCall(name=n) for n in names]


def normalize(value: str | None) -> str:
    """Minúsculas, sin tildes ni signos: compara «Logiruta S.A.» con «logiruta sa»."""
    text = unicodedata.normalize("NFKD", (value or "").casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9@]+", " ", text).strip()


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text))
