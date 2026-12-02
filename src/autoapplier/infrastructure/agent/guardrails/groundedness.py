"""Juez de groundedness: toda afirmación sobre la experiencia del usuario debe citar un `<doc>`."""

from collections.abc import Sequence
from typing import Any

from langchain_core.runnables import Runnable, RunnableConfig

from autoapplier.infrastructure.agent.context import build_context
from autoapplier.infrastructure.agent.deps import AgentDeps
from autoapplier.infrastructure.agent.nodes.common import render
from autoapplier.infrastructure.agent.schemas import GroundingVerdict
from autoapplier.infrastructure.llm.prompts import grounding_judge

MAX_REPORTED = 5


async def find_unsupported(
    judge: Runnable[Any, GroundingVerdict],
    deps: AgentDeps,
    config: RunnableConfig,
    *,
    knowledge: Sequence[dict[str, Any]],
    text: str,
) -> list[str]:
    """Frases de `text` sin respaldo en `knowledge` (id inexistente cuenta como sin respaldo)."""
    if not text.strip():
        return []
    context = build_context(knowledge=knowledge, untrusted=[("text_to_check", text)])
    verdict: GroundingVerdict = await judge.ainvoke(
        await render(grounding_judge.prompt, deps, config, context)
    )
    known = {chunk["id"] for chunk in knowledge}
    unsupported = [
        c.text.strip() for c in verdict.claims if c.doc_id is None or c.doc_id not in known
    ]
    return [u for u in unsupported if u][:MAX_REPORTED]
