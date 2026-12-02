"""Fixtures de las evals del agente (OpenAI real + DB de test + `FakeEmailGateway`).

Todos los tests de esta carpeta llevan el marker `eval` y se omiten sin `OPENAI_API_KEY`.
"""

import os

# DeepEval envía telemetría por defecto: no queremos que salgan datos del proyecto
os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")

import pytest
from evals.common import build_stack, eval_settings, missing_openai_config
from evals.judge import OpenAIJudge
from evals.seed import EvalUser, seed
from tests.evals.agent.harness import AgentHarness
from tests.fake_email import FakeEmailGateway

from autoapplier.infrastructure.config.settings import Settings
from autoapplier.main import create_app


def pytest_collection_modifyitems(items):
    for item in items:
        if "tests/evals" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.eval)


@pytest.fixture(scope="session")
def eval_config() -> Settings:
    settings = eval_settings()
    if error := missing_openai_config(settings):
        pytest.skip(error)
    return settings


@pytest.fixture
def judge(eval_config) -> OpenAIJudge:
    return OpenAIJudge(eval_config)


@pytest.fixture
async def eval_user(eval_config) -> EvalUser:
    """Usuario de evaluación con los fixtures ingeridos (idempotente; resiembra si la suite de
    integración vació la DB de test)."""
    stack = build_stack(eval_config)
    try:
        return await seed(stack)
    finally:
        await stack.dispose()


@pytest.fixture
async def harness(eval_config, eval_user):
    app = create_app(eval_config, email_gateway=FakeEmailGateway())
    async with app.router.lifespan_context(app):
        yield AgentHarness(app, eval_user)
