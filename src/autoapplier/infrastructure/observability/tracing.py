import logging
import os
from uuid import UUID

from langsmith import Client
from langsmith.utils import tracing_is_enabled

from autoapplier.infrastructure.config.settings import Settings

logger = logging.getLogger(__name__)


def configure_tracing(settings: Settings) -> None:
    """LangSmith lee su configuración de `os.environ`; la volcamos desde `Settings` (único sitio
    que lee `.env`). Solo se activa con tracing habilitado y API key.

    Privacidad: los textos del CV viajan en las trazas. `LANGSMITH_HIDE_INPUTS` /
    `LANGSMITH_HIDE_OUTPUTS` los ocultan (para producción), o se usa un proyecto con retención
    corta; es una decisión por entorno.
    """
    if settings.langsmith_tracing and settings.langsmith_api_key:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
        os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
        os.environ["LANGSMITH_HIDE_INPUTS"] = str(settings.langsmith_hide_inputs).lower()
        os.environ["LANGSMITH_HIDE_OUTPUTS"] = str(settings.langsmith_hide_outputs).lower()


def tag_run(run_id: UUID, tags: list[str]) -> None:
    """Añade tags a la traza raíz de un run ya terminado (el intent solo se conoce a mitad del
    run). No hace nada con el tracing apagado; nunca lanza (la observabilidad no rompe el chat)."""
    if not tags or not tracing_is_enabled():
        return
    try:
        Client().update_run(run_id, tags=tags)
    except Exception:
        logger.warning("could not tag the LangSmith run", exc_info=True)
