from langchain_core.prompts import ChatPromptTemplate

from autoapplier.infrastructure.llm.prompts.base import BASE_SYSTEM

PROMPT_VERSION = "v1"

TASK = """
# Objetivo
Responde la pregunta de entrevista de <questions> en primera persona, como el usuario.

# Reglas
- Entre 80 y 250 palabras. Si es una pregunta de experiencia usa estructura STAR
  (situación, tarea, acción, resultado).
- Usa solo hechos de <knowledge>. Si no hay evidencia suficiente, responde de forma general
  sin inventar datos.
- Sin placeholders como [Nombre] ni llaves.
- Si hay <previous_answers> e instrucción de ajuste, reescribe aplicando solo ese ajuste.
- Si recibes <feedback>, corrige exactamente esos problemas.

# Formato de salida
Solo el texto de la respuesta (sin repetir la pregunta ni encabezados).
"""

prompt = ChatPromptTemplate.from_messages([("system", BASE_SYSTEM + TASK), ("human", "{context}")])
