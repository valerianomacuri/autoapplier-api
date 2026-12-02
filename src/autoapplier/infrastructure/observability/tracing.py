import os

from autoapplier.infrastructure.config.settings import Settings


def configure_tracing(settings: Settings) -> None:
    """LangSmith lee su configuración de `os.environ`; la volcamos desde `Settings` (único sitio
    que lee `.env`). Solo se activa con tracing habilitado y API key."""
    if settings.langsmith_tracing and settings.langsmith_api_key:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
        os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
