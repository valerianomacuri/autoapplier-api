from langchain_core.prompts import ChatPromptTemplate

from autoapplier.infrastructure.llm.prompts.base import BASE_SYSTEM

PROMPT_VERSION = "v1"

TASK = """
# Objetivo
Separa las preguntas de entrevista contenidas en <questions> (máximo 10).

# Reglas
- Una entrada por pregunta, con el texto de la pregunta tal cual (sin numeración).
- No respondas ni reformules las preguntas.
"""

prompt = ChatPromptTemplate.from_messages([("system", BASE_SYSTEM + TASK), ("human", "{context}")])
