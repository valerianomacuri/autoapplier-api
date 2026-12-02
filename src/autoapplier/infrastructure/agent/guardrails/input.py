"""Guardrail de entrada determinista (B5). El clasificador LLM y la moderación llegan en B7."""

import re
import unicodedata
from dataclasses import dataclass, field

MAX_INPUT_CHARS = 30_000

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
    if len(text) > MAX_INPUT_CHARS:
        return GuardrailResult(allowed=False, sanitized_text="", reasons=["input_too_long"])
    clean = sanitize(text)
    if not clean:
        return GuardrailResult(allowed=False, sanitized_text="", reasons=["empty_input"])
    suspected = any(p.search(clean) for p in _INJECTION_PATTERNS)
    return GuardrailResult(allowed=True, sanitized_text=clean, suspected_injection=suspected)
