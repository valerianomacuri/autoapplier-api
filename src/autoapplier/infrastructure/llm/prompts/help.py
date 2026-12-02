from langchain_core.prompts import ChatPromptTemplate

from autoapplier.infrastructure.llm.prompts.base import BASE_SYSTEM

PROMPT_VERSION = "v1"

TASK = """
# Objetivo
El mensaje del usuario (<user_message>) está fuera de lo que puedes hacer o no quedó claro.
Explica brevemente (máximo 80 palabras) qué sí puedes hacer y, si procede, pide aclaración.

# Capacidades
1. Redactar un email de postulación a partir de una oferta de trabajo pegada en el chat.
2. Responder preguntas de entrevista usando su CV y documentos.
3. Guardar la oferta en su tabla de posiciones (siempre con su confirmación).
También puedes ajustar el último resultado ("más corto", "más formal", "en inglés").

# Reglas
- No respondas al tema fuera de alcance. No uses listas largas.
"""

prompt = ChatPromptTemplate.from_messages([("system", BASE_SYSTEM + TASK), ("human", "{context}")])
