# 04 · Contrato de la API (v1)

> Este archivo es el **contrato compartido** con `autoapplier-web`. Copia idéntica en `autoapplier-web/docs/specs/api-contract.md`. Si cambia, actualiza ambos.

Base: `{API_BASE_URL}/api/v1`. JSON en `camelCase` (Pydantic `alias_generator=to_camel`, `populate_by_name=True`). Fechas ISO-8601; `datetime` siempre con zona; `date` como `YYYY-MM-DD`.
Autenticación: `Authorization: Bearer <access_token>` en todo salvo `/auth/google/*`, `/auth/refresh`, `/health/*`.

## Formato de error

```json
{ "error": { "code": "JOB_NOT_FOUND", "message": "Texto legible", "details": {}, "requestId": "..." } }
```

| HTTP | Uso |
|---|---|
| 400 | validación de dominio (`VALIDATION_ERROR`) |
| 401 | `UNAUTHENTICATED`, `TOKEN_EXPIRED` |
| 403 | `FORBIDDEN` (permiso RBAC) |
| 404 | `NOT_FOUND` (incluye recursos de otro usuario) |
| 409 | `CONFLICT`, `GMAIL_NOT_CONNECTED`, `LAST_ADMIN`, `CONVERSATION_BUSY`, `NO_PENDING_INTERRUPT` |
| 413 | `FILE_TOO_LARGE` |
| 415 | `UNSUPPORTED_FILE_TYPE` |
| 422 | validación de request (FastAPI) — se reescribe al formato de arriba |
| 429 | `RATE_LIMITED` |
| 502 | `UPSTREAM_ERROR` (OpenAI/Google) con `details.retryable` |

Listas paginadas: `?limit=50&offset=0` → `{ "items": [...], "total": 123 }`.

## Auth

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/auth/google/login` | 302 a Google |
| GET | `/auth/google/callback` | 302 a `{FRONTEND_URL}/auth/callback` (o `?error=...`) |
| POST | `/auth/refresh` | cookie → `{ accessToken, expiresIn, user }` |
| POST | `/auth/logout` | 204 |
| GET | `/auth/me` | `User` |

`User`: `{ id, email, name, avatarUrl, role: "user"|"admin", gmailConnected: bool }`

## Admin (permiso `admin:users:*`)

| Método | Ruta | Body / Respuesta |
|---|---|---|
| GET | `/admin/users` | paginado de `User & { isActive, createdAt }` |
| PATCH | `/admin/users/{id}` | `{ role?, isActive? }` → `User` |

## Base de conocimiento

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/knowledge/documents` | `multipart/form-data`: `file`, `kind` → `201 KnowledgeDocument` (`status: "pending"`); la ingesta corre en background |
| GET | `/knowledge/documents` | lista |
| GET | `/knowledge/documents/{id}` | detalle (para polling de `status`) |
| DELETE | `/knowledge/documents/{id}` | 204; borra archivo y chunks |

`KnowledgeDocument`: `{ id, filename, mimeType, kind, sizeBytes, status, errorMessage, chunkCount, createdAt }`

## Posiciones (job postings)

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/jobs?q=&modality=&limit=&offset=&sort=createdAt:desc` | `q` busca en company/position/technologies |
| GET | `/jobs/{id}` | detalle (incluye `rawDescription`) |
| PATCH | `/jobs/{id}` | campos editables de `JobPosting` |
| DELETE | `/jobs/{id}` | 204 |
| GET | `/jobs/companies` | `string[]` únicos (para el selector de entrevistas) |

> La **creación** de posiciones ocurre solo desde el chat, tras la confirmación HITL.

`JobPosting`: `{ id, company, position, technologies: string[], modality: "remote"|"hybrid"|"onsite"|"unknown", location, seniority, salary: { min, max, currency, period, raw } | null, contactEmail, url, rawDescription, createdAt, updatedAt }`

## Aplicaciones (contador diario)

| Método | Ruta | Body / Respuesta |
|---|---|---|
| GET | `/applications/days?from=&to=` | `ApplicationDay[]` orden desc |
| POST | `/applications/days/add` | `{ day: "YYYY-MM-DD", amount: 1..100 }` → `ApplicationDay` (suma) |
| PUT | `/applications/days/{day}` | `{ count: 0..1000 }` → `ApplicationDay` (fija) |
| DELETE | `/applications/days/{day}` | 204 |

`ApplicationDay`: `{ day, count, updatedAt }`

## Entrevistas

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/interviews?status=upcoming|past|all&type=` | `upcoming` asc por fecha; `past` desc |
| POST | `/interviews` | `{ companyName, jobPostingId?, scheduledAt, type, jobUrl? }` |
| PATCH | `/interviews/{id}` | parcial |
| DELETE | `/interviews/{id}` | 204 |

`Interview`: `{ id, companyName, jobPostingId, scheduledAt, type, jobUrl, status: "upcoming"|"past", createdAt, updatedAt }`
Si llega `jobPostingId` y no `jobUrl`, el backend copia `url` de la JD; si no llega `companyName`, copia `company`.

## Dashboard

| Método | Ruta |
|---|---|
| GET | `/dashboard/summary?tz=America/Lima` |
| GET | `/dashboard/series?metric=applications|interviews&granularity=day|week|month&range=7|30|90|180|365&tz=` |

Formas exactas en `02-dominio-y-datos.md` §Métricas.

## Chat

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/chat/conversations` | `{}` → `Conversation` |
| GET | `/chat/conversations` | lista (desc por `updatedAt`) |
| PATCH | `/chat/conversations/{id}` | `{ title }` |
| DELETE | `/chat/conversations/{id}` | 204 (borra también el thread del checkpointer) |
| GET | `/chat/conversations/{id}/messages` | historial + interrupción pendiente |
| POST | `/chat/conversations/{id}/messages` | **SSE**. Body `{ content: string }` |
| POST | `/chat/conversations/{id}/resume` | **SSE**. Body `{ interruptId, decision: "approve"|"reject", edits?: Partial<JobPostingInput>, contentHash?: string }` (`contentHash`: solo `confirm_send_email`; huella del contenido que el usuario vio al aprobar) |

`GET .../messages` → `{ messages: ChatMessage[], pendingInterrupt: Interrupt | null }`
`ChatMessage`: `{ id, role: "user"|"assistant", content, createdAt, artifacts?: { emailDraft?: EmailDraft, emailSent?: { at: string, gmailMessageId: string }, interviewAnswers?: InterviewAnswer[], savedJobId?: string, emails?: MailboxEmail[], gmailConnect?: { reason: "not_connected" | "missing_scope" } }, error?: { code: string, retryable: boolean } }`

`error` solo aparece en el mensaje del asistente que el runner añade al thread cuando un run falla (`content` = el mismo `message` del evento SSE `error`). La UI lo usa para mostrar el botón **Reintentar**.

### Protocolo SSE

`Content-Type: text/event-stream`. Cada evento: `event: <tipo>\ndata: <json>\n\n`. Heartbeat `: ping` cada 15 s.

| Evento | `data` | Cuándo |
|---|---|---|
| `run_started` | `{ runId, conversationId }` | inicio |
| `status` | `{ step: "guardrails"|"routing"|"extracting_job"|"retrieving"|"drafting_email"|"answering"|"validating"|"saving", label }` | al entrar a cada nodo (la UI muestra "Buscando en tu CV…") |
| `token` | `{ messageId, delta }` | tokens del mensaje visible del asistente |
| `email_draft` | `EmailDraft` | email final validado |
| `interview_answers` | `InterviewAnswer[]` | respuestas finales validadas |
| `interrupt` | `Interrupt` | el grafo se pausó esperando decisión humana |
| `job_saved` | `{ jobId }` | tras aprobar el guardado |
| `emails` | `{ emails: MailboxEmail[] }` | el agente listó correos (`list_emails`) |
| `email_sent` | `{ messageId, gmailMessageId }` | tras aprobar y enviar el último borrador por el MCP de Gmail (`messageId` = mensaje del borrador) |
| `error` | `{ code, message, retryable }` | error del run (siempre seguido de `done`). `code`: `UPSTREAM_ERROR` (OpenAI caído tras los reintentos), `LLM_OUTPUT_INVALID` (salida inutilizable tras el reintento con feedback), `AGENT_ERROR` (resto; `retryable=false` si se excedió el límite de pasos). El `message` nunca incluye detalles internos |
| `done` | `{ messageId }` | fin del run (siempre el último evento salvo desconexión) |

```ts
EmailDraft = { to: string[]; subject: string; body: string; jobPreview: { company: string; position: string } | null }
InterviewAnswer = { question: string; answer: string }
Interrupt =
  | { id: string; type: "confirm_save_job"; payload: { job: JobPostingInput; duplicateOf: string | null } }
  | { id: string; type: "confirm_send_email"; payload: { messageId: string; to: string[]; cc: string[]; subject: string; body: string; attachments: string[]; contentHash: string; gmailConnected: boolean } }
MailboxEmail = { id: string; threadId: string | null; from: string; subject: string; date: string; snippet: string }
JobPostingInput = Omit<JobPosting, "id" | "createdAt" | "updatedAt">
```

Reglas: un solo run activo por conversación (`409 CONVERSATION_BUSY`). Si hay un `pendingInterrupt` y el usuario envía un mensaje nuevo, el interrupt se resuelve como `reject` automáticamente antes de procesar el mensaje.

Límite de uso: `POST .../messages` y `POST .../resume` comparten un límite de 20/min por usuario (`429 RATE_LIMITED`, cabecera `Retry-After` y `error.details.retryAfterS`); `POST /email/send`, 10/min.

**Reintentar:** la UI reenvía el último mensaje del usuario (`POST .../messages` con el mismo `content`). Si el último mensaje del thread es un mensaje con `error` y el contenido coincide con el último mensaje del usuario, el runner elimina el error (y ese mensaje del usuario, que el run vuelve a añadir) antes de procesar. Si el usuario escribe algo distinto, el error se conserva en el historial.

## Email (Gmail API)

| Método | Ruta | Body / Respuesta |
|---|---|---|
| GET | `/email/capabilities` | `{ gmailConnected, canSend, canCreateDraft, supportsAttachments, maxAttachmentMb, canListEmails }` (`canListEmails`: Gmail conectado con el scope `gmail.readonly`) |
| POST | `/email/drafts` | `EmailRequest` → `{ draftId, viewUrl }` (la UI abre `viewUrl` en pestaña nueva) |
| POST | `/email/send` | `EmailRequest` + header `Idempotency-Key: <uuid>` → `{ messageId, threadId }` |

`EmailRequest`: `{ to: string[] (1..5, emails válidos), cc?: string[], subject: string (1..200), body: string (1..20000), attachmentDocumentIds?: string[] (solo KnowledgeDocument propios con mimeType PDF), conversationId?: string, messageId?: string }`

Si `/email/send` recibe `conversationId` + `messageId`, tras enviar guarda en el **LangGraph Store** (`AsyncPostgresStore`, fuera del grafo: no crea checkpoints ni toca el thread) la marca `emailSent: { at, gmailMessageId }` junto con la instantánea del contenido enviado. `GET /chat/conversations/{id}/messages` los mezcla en `artifacts` del mensaje (`emailDraft` = lo enviado, `emailSent`), así que al recargar la tarjeta aparece enviada y con el texto enviado. Reenviar el mismo mensaje sobrescribe la marca. Si el guardado falla, el envío sigue siendo válido (solo se registra un warning).

`PATCH /chat/conversations/{id}/messages/{messageId}/artifacts/email-draft` — body `{ to: string[] (≤5), subject: string (≤200), body: string (≤20000) }` (sin validación estricta de emails: es autoguardado mientras el usuario escribe) → `204`. Guarda las ediciones en el Store y `GET /messages` las mezcla sobre `artifacts.emailDraft` (conserva `jobPreview`), así que persisten al recargar. Errores: `404 MESSAGE_NOT_FOUND` (mensaje sin borrador) / `404 CONVERSATION_NOT_FOUND`, `409 EMAIL_ALREADY_SENT` (ya enviado: solo lectura), `409 CONVERSATION_BUSY` (run activo).

**Enviar el email, editar el borrador y guardar la posición son acciones independientes** y funcionan en cualquier orden: editar/enviar escribe en el Store, no en el thread, así que el `pendingInterrupt` conserva siempre su `id`.

## Health

`GET /health/live` → 200 siempre. `GET /health/ready` → 200 si DB y extensión `vector` responden; si no, 503.
