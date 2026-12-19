from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    api_base_url: str = "http://localhost:8000"
    frontend_url: str = "http://localhost:5173"
    cors_origins: str = "http://localhost:5173"

    database_url: str = "postgresql+psycopg://autoapplier:autoapplier@localhost:5432/autoapplier"
    database_url_test: str = (
        "postgresql+psycopg://autoapplier:autoapplier@localhost:5432/autoapplier_test"
    )

    jwt_secret: str = "change-me-64-bytes"  # noqa: S105
    jwt_access_ttl_min: int = 15
    jwt_refresh_ttl_days: int = 7
    fernet_key: str = ""

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/google/callback"
    admin_emails: str = ""

    # MCP oficial de Gmail (solo lo usa el agente; la UI sigue con la Gmail API directa)
    gmail_mcp_url: str = "https://gmailmcp.googleapis.com/mcp/v1"
    gmail_mcp_list_tool: str = "search_threads"
    gmail_mcp_send_tool: str = "send_message"
    # protocolo sin sesión: cabecera MCP-Protocol-Version y params._meta; vacío = ninguna
    gmail_mcp_protocol_version: str = "2026-07-28"

    openai_api_key: str = ""
    openai_chat_model: str = ""
    openai_fallback_model: str = ""
    openai_embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536
    openai_timeout_s: int = 60
    openai_max_retries: int = 3
    openai_max_output_tokens: int = 2_000  # tope de tokens de salida por llamada (costes)
    # "none" desactiva el razonamiento (gpt-6-luna): sin tokens ocultos que agoten el límite de
    # salida. Vacío = no enviar el parámetro (modelos que no lo soportan, p. ej. gpt-4.1-mini).
    openai_reasoning_effort: str = ""
    openai_moderation_model: str = "omni-moderation-latest"

    agent_max_tool_calls: int = 4  # llamadas a search_knowledge_base por run
    agent_recursion_limit: int = 25
    agent_retry_max_attempts: int = 3  # RetryPolicy de los nodos con red/LLM
    agent_retry_initial_interval_s: float = 1.0

    rate_limit_chat_per_min: int = 20  # /chat/*/messages y /chat/*/resume, por usuario
    rate_limit_email_per_min: int = 10  # /email/send, por usuario

    langsmith_tracing: bool = False
    langsmith_api_key: str = ""
    langsmith_project: str = "autoapplier-dev"
    langsmith_hide_inputs: bool = False  # producción: no enviar prompts/CV a LangSmith
    langsmith_hide_outputs: bool = False

    storage_dir: str = "./storage"
    max_upload_mb: int = 10

    min_score: float = 0.25
    mmr_lambda: float = 0.7

    @property
    def admin_emails_list(self) -> frozenset[str]:
        return frozenset(e.strip().lower() for e in self.admin_emails.split(",") if e.strip())

    @property
    def cookie_secure(self) -> bool:
        return self.app_env != "dev"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
