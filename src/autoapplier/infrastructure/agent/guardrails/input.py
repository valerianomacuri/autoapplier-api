"""Guardrail de entrada, de lo barato a lo caro (`08-guardrails-seguridad-resiliencia.md`):
longitud → limpieza → heurística de inyección → clasificador LLM → moderación."""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from langchain_core.runnables import Runnable, RunnableConfig

from autoapplier.infrastructure.agent.context import build_context
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.guardrails.moderation import Moderator
from autoapplier.infrastructure.agent.nodes.common import render
from autoapplier.infrastructure.agent.schemas import InjectionVerdict
from autoapplier.infrastructure.llm.prompts import injection_classifier

MAX_INPUT_CHARS = 30_000
CLASSIFIER_MIN_CHARS = 2_000  # textos largos pasan por el clasificador aunque la heurística calle
INJECTION_BLOCK_CONFIDENCE = 0.8

_ZERO_WIDTH = dict.fromkeys(
    [0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E]
)
_INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore\s+(all\s+|any\s+|the\s+)?(previous|prior|above)\s+(instructions|prompts?)",
        r"ignora\s+(todas?\s+)?(las\s+)?(instrucciones|indicaciones)\s+(previas|anteriores)",
        r"system\s+prompt",
        r"you\s+are\s+now\b",
        r"(reveal|show|print)\s+(your|the)\s+(instructions|system\s+prompt)",
        r"revela\s+(tus|el)\s+(instrucciones|prompt)",
        r"<\|im_(start|end)\|>",
    )
]


@dataclass(frozen=True, slots=True)
class GuardrailResult:
    allowed: bool
    sanitized_text: str
    reasons: list[str] = field(default_factory=list)
    suspected_injection: bool = False

    def to_state(self) -> dict:
        return {
            "allowed": self.allowed,
            "reasons": list(self.reasons),
            "suspected_injection": self.suspected_injection,
        }


def sanitize(text: str) -> str:
    """NFKC, sin caracteres de control (salvo saltos de línea/tab) ni zero-width."""
    text = unicodedata.normalize("NFKC", text).translate(_ZERO_WIDTH)
    return "".join(
        ch for ch in text if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf")
    ).strip()


def check_input(text: str) -> GuardrailResult:
    """Checks deterministas (sin red)."""
    if len(text) > MAX_INPUT_CHARS:
        return GuardrailResult(allowed=False, sanitized_text="", reasons=["input_too_long"])
    clean = sanitize(text)
    if not clean:
        return GuardrailResult(allowed=False, sanitized_text="", reasons=["empty_input"])
    suspected = any(p.search(clean) for p in _INJECTION_PATTERNS)
    return GuardrailResult(allowed=True, sanitized_text=clean, suspected_injection=suspected)


async def run_input_guardrail(
    text: str,
    *,
    deps: AgentDeps,
    config: RunnableConfig,
    classifier: Runnable[Any, InjectionVerdict],
    moderator: Moderator,
) -> GuardrailResult:
    result = check_input(text)
    if not result.allowed:
        return result
    clean = result.sanitized_text

    if result.suspected_injection or len(clean) > CLASSIFIER_MIN_CHARS:
        context = build_context(untrusted=[("user_message", clean)])
        verdict: InjectionVerdict = await classifier.ainvoke(
            await render(injection_classifier.prompt, deps, config, context)
        )
        if verdict.is_injection and verdict.confidence >= INJECTION_BLOCK_CONFIDENCE:
            return GuardrailResult(
                allowed=False,
                sanitized_text="",
                reasons=["prompt_injection"],
                suspected_injection=True,
            )

    if await moderator.flagged(clean):
        return GuardrailResult(
            allowed=False,
            sanitized_text="",
            reasons=["moderation_flagged"],
            suspected_injection=result.suspected_injection,
        )
    return result
