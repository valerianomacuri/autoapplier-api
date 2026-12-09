"""Ensamblado del contexto por llamada (capas 3-6 de `05-agente-langgraph.md`).

Las capas 1-2 (system + tarea) viven en cada prompt (`infrastructure/llm/prompts/`).
"""

import functools
from collections.abc import Sequence
from datetime import date
from typing import Any

import tiktoken
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, trim_messages

KNOWLEDGE_BUDGET = 3_000
UNTRUSTED_BUDGET = 4_000
HISTORY_BUDGET = 2_000
RECENT_MESSAGES = 10  # ventana donde se busca una oferta ya enviada (`save_job` sin oferta)
RECENT_PREVIEW_CHARS = 400
_ENCODING = "cl100k_base"


@functools.lru_cache(maxsize=1)
def _encoder() -> tiktoken.Encoding | None:
    try:
        return tiktoken.get_encoding(_ENCODING)
    except Exception:  # sin red ni caché de tiktoken: se estima por caracteres
        return None


def count_tokens(text: str) -> int:
    encoder = _encoder()
    return len(encoder.encode(text, disallowed_special=())) if encoder else -(-len(text) // 4)


def truncate_to_tokens(text: str, budget: int) -> tuple[str, bool]:
    """Recorta el final para caber en `budget` tokens. Devuelve (texto, fue_recortado)."""
    if count_tokens(text) <= budget:
        return text, False
    encoder = _encoder()
    if encoder:
        return encoder.decode(encoder.encode(text, disallowed_special=())[:budget]), True
    return text[: budget * 4], True


def _escape_tag(text: str) -> str:
    """Evita que el contenido no confiable cierre/abra etiquetas del contexto."""
    return text.replace("</", "<\\/")


def wrap_untrusted(tag: str, text: str, budget: int = UNTRUSTED_BUDGET) -> str:
    body, truncated = truncate_to_tokens(text.strip(), budget)
    note = "\n[… texto recortado por longitud]" if truncated else ""
    return f"<{tag}>\n{_escape_tag(body)}{note}\n</{tag}>"


def format_knowledge(chunks: Sequence[dict[str, Any]], budget: int = KNOWLEDGE_BUDGET) -> str:
    """Chunks deduplicados por id, de mayor a menor score; se descartan los de menor score."""
    unique: dict[str, dict[str, Any]] = {}
    for chunk in chunks:
        current = unique.get(chunk["id"])
        if current is None or chunk["score"] > current["score"]:
            unique[chunk["id"]] = chunk
    docs: list[str] = []
    used = 0
    for chunk in sorted(unique.values(), key=lambda c: c["score"], reverse=True):
        content = _escape_tag(chunk["content"])
        doc = f'<doc id="{chunk["id"]}" source="{chunk["source"]}">\n{content}\n</doc>'
        cost = count_tokens(doc)
        if used + cost > budget:
            continue
        docs.append(doc)
        used += cost
    if not docs:
        return "<knowledge>\n(sin resultados en la base de conocimiento del usuario)\n</knowledge>"
    return "<knowledge>\n" + "\n".join(docs) + "\n</knowledge>"


def format_history(messages: Sequence[AnyMessage], budget: int = HISTORY_BUDGET) -> str:
    """Últimos mensajes (excluye el último del usuario, que va aparte) dentro del presupuesto."""
    previous = [m for m in messages if isinstance(m, HumanMessage | AIMessage)]
    if previous and isinstance(previous[-1], HumanMessage):
        previous = previous[:-1]
    if not previous:
        return ""
    trimmed = trim_messages(
        previous,
        max_tokens=budget,
        token_counter=lambda msgs: sum(count_tokens(str(m.content)) for m in msgs),
        strategy="last",
        start_on="human",
        allow_partial=False,
    )
    lines = [
        f"{'Usuario' if isinstance(m, HumanMessage) else 'Asistente'}: {str(m.content)[:1500]}"
        for m in trimmed
    ]
    return wrap_untrusted("history", "\n".join(lines), budget) if lines else ""


def _recent_window(messages: Sequence[AnyMessage]) -> list[AnyMessage]:
    """Los últimos `RECENT_MESSAGES` mensajes visibles, sin el último del usuario (va aparte)."""
    visible = [m for m in messages if isinstance(m, HumanMessage | AIMessage)]
    if visible and isinstance(visible[-1], HumanMessage):
        visible = visible[:-1]
    return visible[-RECENT_MESSAGES:]


def format_recent_messages(messages: Sequence[AnyMessage]) -> str:
    """Últimos mensajes numerados `[n]` para que el router señale en cuál está la oferta.

    El texto va recortado (solo sirve para reconocerla); el texto completo se recupera después
    con `recent_user_message`, así que una oferta larga no se pierde por el recorte.
    """
    lines = [
        f"[{n}] {'Usuario' if isinstance(m, HumanMessage) else 'Asistente'}: "
        f"{str(m.content)[:RECENT_PREVIEW_CHARS]}"
        for n, m in enumerate(_recent_window(messages), start=1)
    ]
    return wrap_untrusted("recent_messages", "\n".join(lines)) if lines else ""


def recent_user_message(messages: Sequence[AnyMessage], ref: int | None) -> str | None:
    """Texto completo del mensaje del usuario `[ref]` de `format_recent_messages`, o None."""
    window = _recent_window(messages)
    if ref is None or not 1 <= ref <= len(window):
        return None
    message = window[ref - 1]
    return str(message.content).strip() or None if isinstance(message, HumanMessage) else None


def build_context(
    *,
    knowledge: Sequence[dict[str, Any]] | None = None,
    untrusted: Sequence[tuple[str, str]] = (),
    history: str = "",
    feedback: str | None = None,
    notes: Sequence[str] = (),
) -> str:
    """Capas 3 (conocimiento), 4 (datos no confiables), 5 (historial) y 6 (feedback)."""
    parts: list[str] = []
    if knowledge is not None:
        parts.append(format_knowledge(knowledge))
    parts.extend(wrap_untrusted(tag, text) for tag, text in untrusted if text)
    if history:
        parts.append(history)
    parts.extend(notes)
    if feedback:
        parts.append(f"<feedback>\n{feedback}\n</feedback>")
    return "\n\n".join(parts)


def today_iso(now_date: date) -> str:
    return now_date.isoformat()
