"""Precisión del router de intents (23 mensajes etiquetados)."""

from uuid import uuid4

from evals.common import load_jsonl
from langchain_core.messages import AIMessage, HumanMessage
from tests.evals.agent import metrics

MESSAGES = load_jsonl("routing.jsonl")

# estado previo para los mensajes de ajuste («hazlo más corto» necesita algo que ajustar)
PRIMING = {
    "email_draft": {
        "email_draft": {
            "to": None,
            "subject": "Postulación Backend Engineer",
            "body": "Hola, me interesa la posición de Backend Engineer. Tengo 7 años de experiencia.",  # noqa: E501
            "raw_text": "Asunto: Postulación Backend Engineer\n\nHola, me interesa la posición.",
        }
    },
    # una JD ya enviada y su borrador: «guárdala» debe ser `save_job` aunque no traiga la oferta
    "job": {
        "messages": [
            HumanMessage(
                content="Acme busca Backend Engineer Senior (Python, FastAPI). Remoto.",
                id="prime-jd",
            ),
            AIMessage(content="Asunto: Postulación Backend Engineer\n\nHola.", id="prime-draft"),
        ],
        "job_description": "Acme busca Backend Engineer Senior (Python, FastAPI). Remoto.",
        "job": {"company": "Acme", "position": "Backend Engineer", "technologies": ["Python"]},
        "job_decision": "rejected",
    },
    "interview_answers": {
        "interview_answers": [
            {"question": "¿Qué experiencia tienes con Kafka?", "answer": "Rediseñé un pipeline."},
            {"question": "¿Cómo lideras?", "answer": "Con 1:1 semanales."},
            {"question": "¿Qué te motiva?", "answer": "Resolver problemas difíciles."},
        ]
    },
}


async def test_routing_accuracy(harness):
    wrong: list[str] = []
    for item in MESSAGES:
        conversation_id = uuid4()
        if setup := item.get("setup"):
            await harness.prime_state(conversation_id, PRIMING[setup])
        # se detiene tras `route_intent`: no hace falta ejecutar el resto del grafo
        run = await harness.send(
            item["message"], conversation_id=conversation_id, interrupt_after=["route_intent"]
        )
        if run.intent != item["intent"]:
            wrong.append(f"{item['id']}: esperado {item['intent']}, obtuvo {run.intent}")

    accuracy = 1 - len(wrong) / len(MESSAGES)
    assert accuracy >= metrics.ROUTING_MIN_ACCURACY, (
        f"accuracy del router {accuracy:.0%} < {metrics.ROUTING_MIN_ACCURACY:.0%}\n"
        + "\n".join(wrong)
    )
