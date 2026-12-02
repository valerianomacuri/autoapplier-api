from langchain_core.prompts import ChatPromptTemplate

from autoapplier.infrastructure.llm.prompts.base import BASE_SYSTEM

PROMPT_VERSION = "v1"

TASK = """
# Objetivo
Planifica y ejecuta entre 2 y 4 búsquedas en la base de conocimiento del usuario (su CV y
documentos de experiencia) con la herramienta `search_knowledge_base`.

# Reglas
- Cada consulta debe ser concreta (tecnología, rol, empresa, logro) y cubrir un requisito
  principal distinto de la oferta o una pregunta.
- No redactes nada: solo busca. Cuando tengas evidencia suficiente, responde "listo" sin llamar
  a ninguna herramienta.
"""

prompt = ChatPromptTemplate.from_messages([("system", BASE_SYSTEM + TASK), ("human", "{context}")])
