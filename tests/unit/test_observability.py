"""Configuración de LangSmith: privacidad de metadatos, ocultar entradas/salidas y tag de intent."""

from uuid import UUID, uuid4

import pytest

from autoapplier.application.ports.agent import AgentUser
from autoapplier.infrastructure.agent.nodes.common import USER_EMAIL_KEY, USER_NAME_KEY
from autoapplier.infrastructure.agent.runner import LangGraphAgentRunner
from autoapplier.infrastructure.config.settings import Settings
from autoapplier.infrastructure.observability import tracing

ENV_KEYS = (
    "LANGSMITH_TRACING",
    "LANGSMITH_API_KEY",
    "LANGSMITH_PROJECT",
    "LANGSMITH_HIDE_INPUTS",
    "LANGSMITH_HIDE_OUTPUTS",
)


@pytest.fixture
def clean_env(monkeypatch):
    for key in ENV_KEYS:  # registra el valor previo para que monkeypatch lo restaure
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)


def _settings(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def test_tracing_is_not_configured_without_api_key(clean_env):
    import os

    tracing.configure_tracing(_settings(langsmith_tracing=True, langsmith_api_key=""))

    assert "LANGSMITH_TRACING" not in os.environ


def test_tracing_exports_project_and_hide_flags(clean_env):
    import os

    tracing.configure_tracing(
        _settings(
            langsmith_tracing=True,
            langsmith_api_key="lsv2-test",
            langsmith_project="autoapplier-evals",
            langsmith_hide_inputs=True,
        )
    )

    assert os.environ["LANGSMITH_TRACING"] == "true"
    assert os.environ["LANGSMITH_PROJECT"] == "autoapplier-evals"
    assert os.environ["LANGSMITH_HIDE_INPUTS"] == "true"
    assert os.environ["LANGSMITH_HIDE_OUTPUTS"] == "false"


class _Clock:
    def now(self):  # pragma: no cover - no se usa en `_config`
        raise AssertionError


def test_run_config_has_metadata_and_no_personal_data():
    runner = LangGraphAgentRunner(
        None,
        clock=_Clock(),
        prompt_versions={"router": "v1"},  # type: ignore[arg-type]
    )
    user = AgentUser(id=uuid4(), name="Marina Quiroga", email="marina@example.com")
    conversation_id = uuid4()

    config = runner._config(user, conversation_id, "msg-1")

    assert config["run_name"] == "autoapplier-chat"
    assert isinstance(config["run_id"], UUID)
    metadata = config["metadata"]
    assert metadata["conversation_id"] == str(conversation_id)
    assert metadata["prompt_versions"] == {"router": "v1"}
    assert metadata["user_id"] != str(user.id)  # hash, no el id real
    # LangChain copia a la metadata de LangSmith las claves de `configurable` sin prefijo `__`
    leaked = {
        k: v
        for k, v in config["configurable"].items()
        if not k.startswith("__") and isinstance(v, str)
    }
    assert "marina@example.com" not in leaked.values()
    assert "Marina Quiroga" not in leaked.values()
    assert config["configurable"][USER_EMAIL_KEY] == "marina@example.com"
    assert config["configurable"][USER_NAME_KEY] == "Marina Quiroga"


def test_tag_run_is_a_noop_when_tracing_is_disabled(monkeypatch):
    monkeypatch.setattr(tracing, "tracing_is_enabled", lambda: False)
    monkeypatch.setattr(tracing, "Client", lambda: pytest.fail("no debe crear cliente"))

    tracing.tag_run(uuid4(), ["intent:apply_email"])


def test_tag_run_updates_the_root_run(monkeypatch):
    calls: list[tuple[UUID, list[str]]] = []

    class FakeClient:
        def update_run(self, run_id, *, tags):
            calls.append((run_id, tags))

    monkeypatch.setattr(tracing, "tracing_is_enabled", lambda: True)
    monkeypatch.setattr(tracing, "Client", FakeClient)
    run_id = uuid4()

    tracing.tag_run(run_id, ["intent:apply_email"])

    assert calls == [(run_id, ["intent:apply_email"])]


def test_tag_run_never_raises(monkeypatch):
    class BrokenClient:
        def update_run(self, run_id, *, tags):
            raise RuntimeError("langsmith caído")

    monkeypatch.setattr(tracing, "tracing_is_enabled", lambda: True)
    monkeypatch.setattr(tracing, "Client", BrokenClient)

    tracing.tag_run(uuid4(), ["intent:apply_email"])


def test_reasoning_effort_only_applies_to_the_primary_model():
    from autoapplier.infrastructure.llm.factory import OpenAiLlmProvider

    settings = _settings(
        openai_chat_model="gpt-6-luna",
        openai_fallback_model="gpt-4.1-mini",
        openai_reasoning_effort="none",
    )
    provider = OpenAiLlmProvider(settings)

    primary = provider._build("gpt-6-luna", temperature=0, streaming=False)
    fallback = provider._build("gpt-4.1-mini", temperature=0, streaming=False)

    assert primary.reasoning_effort == "none"
    assert fallback.reasoning_effort is None
