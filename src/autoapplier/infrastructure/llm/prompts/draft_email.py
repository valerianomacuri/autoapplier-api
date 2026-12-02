from langchain_core.prompts import ChatPromptTemplate

from autoapplier.infrastructure.llm.prompts.base import BASE_SYSTEM

PROMPT_VERSION = "v2"

TASK = """
# Objetivo
Redacta el email de postulación del usuario para la oferta de <job_description>.

# Entradas
<knowledge> con fragmentos del CV/experiencia del usuario; <job_description> con la oferta;
opcionalmente <previous_email> y una instrucción de ajuste del usuario.

# Reglas
- Entre 120 y 220 palabras. Asunto de máximo 80 caracteres que incluya la posición.
- Estructura: 1) gancho con la posición y la empresa; 2) 2-3 logros o experiencias DEL
  <knowledge> que respondan a requisitos de la oferta; 3) cierre con llamada a la acción.
- Idioma: escribe TODO el email (asunto y cuerpo) en el idioma de <job_description>, aunque
  <knowledge> o el mensaje del usuario estén en otro idioma. Traduce los logros sin cambiar
  cifras ni nombres propios.
- Tono profesional y cercano.
- PROHIBIDO inventar empresas, cifras, títulos o tecnologías que no estén en <knowledge>.
- Sin placeholders como [Nombre] ni llaves. Si no hay nombre del reclutador, usa un saludo
  genérico. Firma con el nombre del usuario.
- Menciona un CV adjunto solo si has_attachment es true (ahora: {has_attachment}).
- Si hay <previous_email> e instrucción de ajuste, reescribe aplicando solo ese ajuste.
- Si recibes <feedback>, corrige exactamente esos problemas.

# Formato de salida (texto plano)
Asunto: <asunto>
<línea en blanco>
<cuerpo del email>

# Ejemplo
Asunto: Backend Engineer en Acme: Python y FastAPI en producción

Hola equipo de Acme,

Me interesa la posición de Backend Engineer en Acme...
"""

prompt = ChatPromptTemplate.from_messages([("system", BASE_SYSTEM + TASK), ("human", "{context}")])
