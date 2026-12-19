"""LlmProvider falso (sin red): las respuestas se guionizan por tipo de nodo."""

import re
from collections.abc import AsyncIterator, Callable
from typing import Any
from uuid import uuid4

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import RunnableLambda

from autoapplier.infrastructure.agent.schemas import (
    ExtractedJob,
    ExtractedSalary,
    GroundingVerdict,
    InjectionVerdict,
    QuestionList,
    RouteDecision,
)

WORDS = [
    "Tengo",
    "experiencia",
    "construyendo",
    "servicios",
    "backend",
    "con",
    "Python",
    "y",
    "FastAPI",
    "en",
    "producción,",
    "diseñando",
    "APIs",
    "claras,",
    "escribiendo",
    "pruebas",
    "automatizadas",
    "y",
    "optimizando",
    "consultas",
    "en",
    "PostgreSQL",
    "para",
    "equipos",
    "pequeños",
    "que",
    "necesitan",
    "entregar",
    "rápido",
    "y",
    "con",
    "calidad",
    "constante.",
]


def make_body(words: int = 130) -> str:
    return " ".join((WORDS * (words // len(WORDS) + 1))[:words])


def make_email(subject: str = "Backend Engineer en Acme", words: int = 130) -> str:
    greeting = "Hola equipo de Acme, me interesa la posición de Backend Engineer."
    return f"Asunto: {subject}\n\n{greeting}\n\n{make_body(words)}\n\nSaludos"


def route(intent: str = "apply_email", **kw: Any) -> RouteDecision:
    base: dict[str, Any] = {
        "intent": intent,
        "revise_target": None,
        "mail_query": None,
        "job_description": None,
        "questions_raw": None,
        "message_contains_job": True,  # la JD va en el mensaje salvo que el test diga otra cosa
        "job_description_ref": None,
        "confidence": 0.95,
    }
    return RouteDecision(**(base | kw))


def extracted_job(**kw: Any) -> ExtractedJob:
    base: dict[str, Any] = {
        "company": "Acme",
        "position": "Backend Engineer",
        "technologies": ["Python", "FastAPI", "PostgreSQL"],
        "modality": "remote",
        "location": None,
        "seniority": "Senior",
        "salary": ExtractedSalary(
            min=4000, max=5000, currency="USD", period="month", raw="USD 4000-5000/mes"
        ),
        "contact_email": "jobs@acme.io",
        "url": None,
    }
    return ExtractedJob(**(base | kw))


class FakeModerator:
    """Moderator sin red: marca como inapropiado el texto que contenga alguna de `flag_words`."""

    def __init__(self) -> None:
        self.flag_words: list[str] = []
        self.checked: list[str] = []

    async def flagged(self, text: str) -> bool:
        self.checked.append(text)
        return any(word in text for word in self.flag_words)


class Transient503(Exception):
    """Simula un 503 de OpenAI: `is_transient` lo reconoce por `status_code`."""

    status_code = 503


class _ScriptedChat(BaseChatModel):
    responder: Callable[[list[BaseMessage]], AIMessage]

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "_ScriptedChat":
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self.responder(messages))])

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        text = str(self.responder(messages).content)
        for piece in re.findall(r"\S+\s*", text) or [""]:
            yield ChatGenerationChunk(message=AIMessageChunk(content=piece))


class FakeLlm:
    """Cada tipo de salida estructurada y cada tarea de chat tiene su cola de respuestas.
    Cuando la cola se agota se repite la última."""

    def __init__(self) -> None:
        self.routes: list[RouteDecision] = [route()]
        self.jobs: list[ExtractedJob] = [extracted_job()]
        self.question_lists: list[QuestionList] = [QuestionList(questions=["Háblame de ti"])]
        self.emails: list[str] = [make_email()]
        self.answer = make_body(100)
        self.research_plans: list[list[dict[str, Any]]] = []  # tool calls por vuelta
        self.help_text = "Puedo redactar emails de postulación y responder preguntas."
        self.injections: list[InjectionVerdict] = [
            InjectionVerdict(is_injection=False, confidence=0.1)
        ]
        self.groundings: list[GroundingVerdict] = [GroundingVerdict(claims=[])]
        self.calls: list[str] = []
        self.prompts: list[str] = []  # texto completo enviado a cada llamada de chat
        # fallos a inyectar por etiqueta de llamada («draft_email», «ExtractedJob», …): se
        # consumen de a uno, antes de producir la respuesta
        self.failures: dict[str, list[Exception]] = {}

    def fail_next(self, label: str, *errors: Exception) -> None:
        self.failures.setdefault(label, []).extend(errors)

    def _maybe_fail(self, label: str) -> None:
        if self.failures.get(label):
            raise self.failures[label].pop(0)

    @staticmethod
    def _next(queue: list[Any]) -> Any:
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def structured(self, schema: type, *, temperature: float = 0.0) -> RunnableLambda:
        async def run(_: Any) -> Any:
            # las colas se resuelven en cada llamada: los tests pueden reasignarlas
            queues = {
                RouteDecision: self.routes,
                ExtractedJob: self.jobs,
                QuestionList: self.question_lists,
                InjectionVerdict: self.injections,
                GroundingVerdict: self.groundings,
            }
            self.calls.append(schema.__name__)
            self._maybe_fail(schema.__name__)
            return self._next(queues[schema])

        return RunnableLambda(run)

    def _respond(self, messages: list[BaseMessage]) -> AIMessage:
        system = str(messages[0].content)
        self.prompts.append("\n".join(str(m.content) for m in messages))
        if "Redacta el email" in system:
            self.calls.append("draft_email")
            self._maybe_fail("draft_email")
            return AIMessage(content=self._next(self.emails))
        if "Responde la pregunta de entrevista" in system:
            self.calls.append("answer_question")
            self._maybe_fail("answer_question")
            return AIMessage(content=self.answer)
        if "Planifica y ejecuta" in system:
            self.calls.append("research")
            if self.research_plans:
                calls = self.research_plans.pop(0)
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "search_knowledge_base", "args": c, "id": str(uuid4())}
                        for c in calls
                    ],
                )
            return AIMessage(content="listo")
        self.calls.append("help")
        return AIMessage(content=self.help_text)

    def chat(self, *, temperature: float, visible: bool = False, tools: Any = None) -> Any:
        model = _ScriptedChat(responder=self._respond, disable_streaming=not visible)
        return model.with_config(tags=["visible" if visible else "internal"])
