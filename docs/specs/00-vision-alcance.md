# 00 · Visión y alcance

## Qué es

Auto-Applier: asistente personal para buscar trabajo. Un agente (OpenAI + LangGraph) que, usando como fuente de conocimiento el CV y documentos de experiencia del usuario (RAG), redacta emails de aplicación y responde preguntas escritas de entrevista; más módulos de seguimiento (posiciones, aplicaciones, entrevistas, dashboard).

## Módulos

| # | Módulo | Descripción |
|---|---|---|
| M1 | **Autenticación** | Login con Google (OAuth 2.0). La API emite JWT propios. RBAC `user`/`admin`. |
| M2 | **Base de conocimiento** | El usuario sube su CV y documentos (proyectos, empresas, experiencia). Se indexan en pgvector. |
| M3 | **Chat con el agente** | UI tipo ChatGPT con token streaming. Funciones: (a) email de aplicación a partir de una job description, (b) responder preguntas escritas de entrevista, (c) extraer datos de la JD y guardarla en la tabla **con confirmación humana** (HITL). |
| M4 | **Envío por Gmail (MCP)** | El email generado aparece en un text box editable. Desde ahí: enviar vía MCP de Gmail, o crear borrador y abrirlo en una pestaña nueva de Gmail. Adjuntar PDF si el MCP lo permite. |
| M5 | **Posiciones (job descriptions)** | Tabla con los campos más importantes de cada JD guardada. Ver, editar, eliminar. |
| M6 | **Contador de aplicaciones** | Registro por día: botón +1 o "añadir N" a una fecha. Lista día a día, editable y eliminable. |
| M7 | **Entrevistas** | CRUD: fecha, hora, tipo, compañía (nueva o de una JD guardada), URL de la JD opcional. Pasadas vs. futuras. |
| M8 | **Dashboard** | Métricas de aplicaciones y entrevistas (ver `02-dominio-y-datos.md` §Métricas). |
| M9 | **Admin (RBAC)** | Un admin puede listar usuarios y cambiar su rol. |

## Capacidades transversales requeridas

LangChain · LangGraph · LangSmith · RAG · Ragas · DeepEval · prompt engineering · context engineering · PostgreSQL+pgvector · FastAPI · SQLAlchemy · Ruff · uv · Human-in-the-Loop · Agentic AI · Guardrails · Security · Reliability · Resilience · Error recovery · MCP · token streaming · JWT · RBAC · Google Auth · arquitectura limpia.

## Fuera de alcance (no implementar)

- Scraping de portales de empleo o aplicar automáticamente en formularios web.
- Entrevistas por voz o en vivo.
- Notificaciones, recordatorios, calendario externo.
- Multi-idioma de la UI (UI en español; el agente responde en el idioma de la JD o de la pregunta).
- Cualquier otra cosa no listada arriba.
