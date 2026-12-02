"""Validación de salida determinista: formato, placeholders, fugas y coherencia.
La groundedness (LLM juez) vive en `groundedness.py`."""

import re
from collections.abc import Iterable

from autoapplier.infrastructure.agent.guardrails.leaks import SECRET_RE, find_leaks

PLACEHOLDER_RE = re.compile(r"\[[^\]]{2,40}\]|\{\{|<nombre>|<name>", re.IGNORECASE)
_SUBJECT_RE = re.compile(r"^\s*Asunto:[ \t]*(?P<subject>[^\n]+)\n\s*\n(?P<body>.+)$", re.DOTALL)

SUBJECT_MAX_CHARS = 80
EMAIL_MIN_WORDS = 80
EMAIL_MAX_WORDS = 350


def word_count(text: str) -> int:
    return len(text.split())


def parse_email(text: str) -> tuple[str, str] | None:
    """`Asunto: ...` + línea en blanco + cuerpo → (asunto, cuerpo). None si no cumple el formato."""
    match = _SUBJECT_RE.match(text)
    if not match:
        return None
    return match["subject"].strip(), match["body"].strip()


def _placeholder_problem(text: str) -> str | None:
    found = PLACEHOLDER_RE.search(text)
    return f"contiene un placeholder sin rellenar ({found.group(0)!r})" if found else None


def _mentions(text: str, phrase: str) -> bool:
    """La frase completa, o todas sus palabras relevantes (≥ 3 letras), aparecen en `text`."""
    haystack, needle = text.casefold(), phrase.casefold().strip()
    if not needle or needle in haystack:
        return True
    words = [w for w in re.findall(r"\w+", needle) if len(w) >= 3]
    return bool(words) and all(w in haystack for w in words)


def check_email(
    subject: str,
    body: str,
    *,
    company: str | None = None,
    position: str | None = None,
    allowed_emails: Iterable[str] = (),
) -> list[str]:
    problems: list[str] = []
    if not subject or not body:
        return ["el formato no es «Asunto: …», una línea en blanco y el cuerpo"]
    if len(subject) > SUBJECT_MAX_CHARS:
        problems.append(f"el asunto tiene {len(subject)} caracteres (máximo {SUBJECT_MAX_CHARS})")
    words = word_count(body)
    if not EMAIL_MIN_WORDS <= words <= EMAIL_MAX_WORDS:
        problems.append(
            f"el cuerpo tiene {words} palabras (debe tener entre {EMAIL_MIN_WORDS} y "
            f"{EMAIL_MAX_WORDS})"
        )
    full_text = f"{subject}\n{body}"
    if problem := _placeholder_problem(full_text):
        problems.append(problem)
    problems += find_leaks(full_text, allowed_emails=allowed_emails)
    # coherencia: debe nombrar la empresa y la posición extraídas (si existen)
    if company and not _mentions(full_text, company):
        problems.append(f"no menciona la empresa ({company})")
    if position and not _mentions(full_text, position):
        problems.append(f"no menciona la posición ({position})")
    return problems


class OutgoingEmailGuard:
    """Guardrail de salida de `/email/*` (`EmailContentGuard`): sin secretos ni placeholders."""

    def check(self, *, subject: str, body: str) -> list[str]:
        text = f"{subject}\n{body}"
        problems: list[str] = []
        if problem := _placeholder_problem(text):
            problems.append(problem)
        if SECRET_RE.search(text):
            problems.append("contiene lo que parece una clave o token")
        return problems


def check_answers(
    answers: list[dict[str, str]],
    questions: list[str],
    *,
    allowed_emails: Iterable[str] = (),
) -> list[str]:
    problems: list[str] = []
    if len(answers) != len(questions):
        problems.append(f"hay {len(answers)} respuestas para {len(questions)} preguntas")
    for index, item in enumerate(answers, start=1):
        text = item.get("answer", "")
        if not text.strip():
            problems.append(f"la respuesta {index} está vacía")
        elif problem := _placeholder_problem(text):
            problems.append(f"la respuesta {index} {problem}")
        else:
            problems += [
                f"la respuesta {index} {p}" for p in find_leaks(text, allowed_emails=allowed_emails)
            ]
    return problems
