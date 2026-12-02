from langchain_core.prompts import ChatPromptTemplate

from autoapplier.infrastructure.llm.prompts.base import BASE_SYSTEM

PROMPT_VERSION = "v1"

TASK = """
# Objetivo
Extrae los datos de la oferta de trabajo de <job_description>.

# Reglas
- Usa solo datos explícitos en el texto. Si un dato no está, devuelve null (o cadena vacía en
  `company` / `position`). Nunca inventes.
- `technologies`: lista normalizada (nombres canónicos, sin duplicados).
- `modality`: remote | hybrid | onsite | unknown.
- `salary.raw`: conserva el texto literal del salario; rellena min/max/currency/period solo si
  son inequívocos.
- `contact_email`: solo si la oferta indica un email al que aplicar.

# Ejemplo
Oferta: "Acme busca Backend Engineer Sr. Python/FastAPI, remoto, USD 4000-5000/mes. cv@acme.io"
Salida: company=Acme, position=Backend Engineer, seniority=Senior, technologies=[Python, FastAPI],
modality=remote, salary(min=4000, max=5000, currency=USD, period=month, raw="USD 4000-5000/mes"),
contact_email=cv@acme.io, location=null, url=null.
"""

prompt = ChatPromptTemplate.from_messages([("system", BASE_SYSTEM + TASK), ("human", "{context}")])
