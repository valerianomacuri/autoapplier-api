"""Validación de salida determinista (B5: formato y placeholders). Groundedness llega en B7."""

import re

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


def check_email(subject: str, body: str) -> list[str]:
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
    if problem := _placeholder_problem(f"{subject}\n{body}"):
        problems.append(problem)
    return problems


SECRET_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{20,}|\bya29\.[A-Za-z0-9._-]{10,}")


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


def check_answers(answers: list[dict[str, str]], questions: list[str]) -> list[str]:
    problems: list[str] = []
    if len(answers) != len(questions):
        problems.append(f"hay {len(answers)} respuestas para {len(questions)} preguntas")
    for index, item in enumerate(answers, start=1):
        text = item.get("answer", "")
        if not text.strip():
            problems.append(f"la respuesta {index} está vacía")
        elif problem := _placeholder_problem(text):
            problems.append(f"la respuesta {index} {problem}")
    return problems
