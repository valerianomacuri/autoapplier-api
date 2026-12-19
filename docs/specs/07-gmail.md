# 07 · Gmail (enviar, borrador, adjuntos; y buzón por MCP para el agente)

## Decisión: dos vías que conviven

| Vía | Quién la usa | Qué hace | Scope |
|---|---|---|---|
| **Gmail API directa** | la UI (`/email/*`) | crear borrador, enviar con adjuntos PDF, idempotencia | `gmail.compose` |
| **MCP oficial de Gmail** (`gmailmcp.googleapis.com`) | el agente (chat) | **listar correos** y **enviar el último borrador** de la conversación | `gmail.readonly` (listar) y `gmail.compose` (enviar) |

La vía MCP es una funcionalidad aparte y **no sustituye** a la de la UI. Solo ofrece esas dos acciones y el envío exige siempre confirmación humana (ver «Vía del agente: MCP» más abajo).

### Vía de la UI: Gmail API directa

El envío desde la tarjeta del email se hace con la **Gmail API** (`https://gmail.googleapis.com/gmail/v1/users/me/...`) usando el access token OAuth del usuario. Para esa vía se evaluó y descartó el servidor MCP remoto de Google (`gmailmcp.googleapis.com`):

- El envío es **determinista**: lo dispara el usuario desde la UI (modal de confirmación) y ningún agente elige herramientas. El agente no tiene acceso a Gmail (`05-agente-langgraph.md`). MCP aporta descubrimiento y selección de herramientas, que aquí no se usan.
- El MCP de Google exige confirmación propia (`input_required`) y un protocolo HTTP sin sesión (versión 2026-07-28) que el SDK de Python no soporta; implicaba código a mano y aprobar confirmaciones del servidor en nombre del usuario.
- Costaba 4–5 peticiones y 5–8 s por envío; la Gmail API necesita una.

## API usada

| Acción | Llamada | Scope |
|---|---|---|
| Enviar | `POST /gmail/v1/users/me/messages/send` con `{"raw": <MIME base64url>}` → `{id, threadId}` | `gmail.compose` |
| Borrador | `POST /gmail/v1/users/me/drafts` con `{"message": {"raw": <MIME base64url>}}` → `{id, message: {id, threadId}}` | `gmail.compose` |

- Auth: `Authorization: Bearer <access_token de Google del usuario>` (lo entrega `GoogleCredentialsStore`).
- Prerrequisito: habilitar la **Gmail API** (`gcloud services enable gmail.googleapis.com`) y añadir el scope `gmail.compose` en la pantalla de consentimiento.
- El mensaje se construye con `email.message.EmailMessage` (`To`, `Cc`, `Subject`, cuerpo `text/plain` UTF-8, adjuntos PDF). Cabeceras con saltos de línea → `ValidationError` (sin petición).
- El borrador no devuelve URL: se abre con `https://mail.google.com/mail/u/0/#drafts?compose={message_id}`.

## Port y adaptador

```python
# application/ports/email_gateway.py
class EmailGateway(Protocol):
    async def capabilities(self, user_id: UUID) -> GatewayCapabilities: ...
    async def create_draft(self, user_id: UUID, email: OutgoingEmail) -> DraftResult: ...
    async def send(self, user_id: UUID, email: OutgoingEmail) -> SentResult: ...
```

`infrastructure/gmail/gmail_api_gateway.py` (`GmailApiGateway`):

- Capacidades **estáticas** (la API admite borrador, envío y adjuntos); no hay llamada de red.
- Timeout por llamada 30 s; reintentos (máx. 2, backoff 0.5·2ⁿ) en:
  - **borrador**: errores de red, 429 y 5xx;
  - **envío**: solo cuando la petición **no pudo llegar** (error de conexión) o fue rechazada antes de procesarse (429).
- `send` **no** se reintenta si pudo llegar al servidor (timeout, 5xx): error ambiguo `retryable=false` («revisa tu carpeta de enviados»). Se protege con idempotencia.
- 401 → `GoogleTokenRejected` (el caso de uso renueva el token y reintenta una vez). 400/403/404 → `UpstreamError retryable=false`; se registra el `reason` de Google (nunca el contenido del correo ni tokens).

## Casos de uso

### `GetEmailCapabilities`
`gmailConnected` (existe `GoogleCredential` válida) · `canCreateDraft` / `canSend` · `supportsAttachments` · `maxAttachmentMb = 25`.

### `CreateGmailDraft` y `SendGmailEmail`
1. Validar `EmailRequest` (destinatarios `EmailStr`, 1–5; asunto 1–200; cuerpo 1–20 000).
2. Guardrail de salida sobre asunto/cuerpo (`08-…`): sin secretos, sin placeholders `[...]`.
3. Adjuntos: cada `attachmentDocumentId` debe ser un `KnowledgeDocument` **del usuario**, `mime_type = application/pdf`, `status = ready`; total ≤ 25 MB → leer de `FileStorage` y codificar base64.
4. `SendGmailEmail` exige header `Idempotency-Key`. Se guarda `(user_id, key) → resultado` en DB 24 h (tabla `idempotency_keys`: `user_id`, `key`, `response_json`, `created_at`); una repetición devuelve la respuesta guardada sin reenviar.
5. Errores: sin credencial → `409 GMAIL_NOT_CONNECTED`; 401 de Google → reintentar una vez con token renovado, luego `409 GMAIL_NOT_CONNECTED`; otros → `502 UPSTREAM_ERROR {retryable}`.
6. Log de auditoría (sin cuerpo): `user_id`, acción, nº destinatarios, nº adjuntos, resultado.
7. Solo `SendGmailEmail`, con `conversationId` + `messageId` (el mensaje debe existir y tener `emailDraft`): guarda en el Store la marca `emailSent` con la instantánea enviada (ver `04-api.md`). Un fallo aquí no revierte el envío. Las ediciones previas al envío se guardan con `PATCH /chat/conversations/{id}/messages/{messageId}/artifacts/email-draft`.

> **Tamaño:** el límite de 25 MB se aplica a los PDF; base64 + MIME añade ~33 %, y Gmail limita el mensaje completo a 25 MB. Un adjunto cercano al límite puede ser rechazado por Gmail (400/413). Verificar en la prueba manual.

## Flujo en la UI (resumen; detalle en el frontend)

```
Email generado → tarjeta editable (Para, Asunto, Cuerpo, [Adjuntar PDF])
   ├─ "Enviar con Gmail"         → modal de confirmación → POST /email/send (Idempotency-Key)
   └─ "Abrir borrador en Gmail"  → POST /email/drafts → window.open(viewUrl, "_blank")
```

## Vía del agente: MCP oficial de Gmail

El agente (`05-agente-langgraph.md`) tiene dos intenciones nuevas que usan el MCP de Gmail. El cliente es `GmailMcpGateway` (`infrastructure/gmail/gmail_mcp_gateway.py`): JSON-RPC `tools/call` por HTTP con `httpx` contra `GMAIL_MCP_URL` (por defecto `https://gmailmcp.googleapis.com/mcp/v1`) con el access token del usuario (`GoogleCredentialsStore`). Se escribe a mano porque el SDK de Python de MCP no soporta el protocolo sin sesión del servidor. Acepta respuestas JSON y SSE, y lee el resultado de `structuredContent` o del JSON dentro de `content[].text`.

| Acción | Intent | Herramienta MCP (configurable) | Confirmación |
|---|---|---|---|
| Listar correos | `list_emails` | `GMAIL_MCP_LIST_TOOL` (por defecto `search_threads`) | no (solo lectura) |
| Enviar el último borrador | `send_email` | `GMAIL_MCP_SEND_TOOL` (por defecto `send_message`) | **sí**, siempre |

> **Verificado en la documentación oficial** ([referencia del MCP de Gmail](https://developers.google.com/workspace/gmail/api/reference/mcp)): `send_message` existe solo en `/mcp/v1` y acepta `to`/`cc`/`bcc` (arrays), `subject`, `body` (texto plano, sin Markdown), `htmlBody`, `attachments` (`{filename, mimeType, content}` en base64) y `draftId`; `search_threads` acepta `query`, `pageSize` (máx. 50) y `view`. **Protocolo sin sesión** ([aprobaciones](https://developers.google.com/workspace/guides/mcp-elicitation), texto literal): no hay `initialize`; cada `POST` a `/mcp/v1` lleva la cabecera `MCP-Protocol-Version: 2026-07-28` **y** `params._meta` con `io.modelcontextprotocol/protocolVersion` (mismo valor: si falta o no coincide el servidor responde 400 «Unsupported protocol version», `-32600`, comprobado con Gmail real) e `io.modelcontextprotocol/clientCapabilities = {"elicitation": {"form": {}}}` (el servidor no recuerda capacidades entre peticiones). Además, las cabeceras estándar deben reflejar el cuerpo ([transporte Streamable HTTP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http.md)): `Mcp-Method` (= `method`, aquí `tools/call`) y `Mcp-Name` (= `params.name`, el nombre de la herramienta; en base64 `=?base64?…?=` si no es ASCII imprimible). Si falta alguna o no coincide: 400 `Header mismatch` (-32020, comprobado con Gmail real). También se envía `_meta.io.modelcontextprotocol/clientInfo` (opcional según la especificación). El adaptador lo añade a toda petición (`GMAIL_MCP_PROTOCOL_VERSION`; vacío = ni cabecera ni versión en `_meta`). **Aprobación propia verificada con Gmail real (2026-12-19):** al enviar, el servidor respondió `input_required` y la respuesta `ALLOW_ONCE` con `requestState` (ver abajo) fue aceptada.

**Errores del MCP.** El motivo del rechazo se lee del cuerpo (`error.message`, o el texto de `content[]` si `isError`), se **enmascaran las direcciones de email** y se recorta a 200 caracteres. Ese motivo se registra (`status`, `rpc_code`, `reason`; nunca el cuerpo ni los argumentos) y se muestra en el chat: «Gmail rechazó la solicitud: …». `MissingRequiredClientCapability` (-32021) tiene mensaje propio («Gmail exige una confirmación propia que este cliente no soporta»). Si el servidor adjunta `error.data.supported` (p. ej. en «Unsupported protocol version») se añade «(versiones soportadas: …)» al motivo.

**Aprobación propia de Google (`input_required`).** Si `send_message` responde `resultType: "input_required"`, el adaptador reenvía **una sola vez** `tools/call` con `requestState` e `inputResponses.approval_choice = ALLOW_ONCE`. Solo se llega ahí tras el «Permitir una vez» del usuario en nuestra tarjeta (acción explícita). Una segunda petición de aprobación es un error, sin bucles.

### Listar correos (`ListEmails`)
- Requiere Gmail conectado **y** el scope `gmail.readonly`. Si falta: `GMAIL_NOT_CONNECTED` con `details.reason = "missing_scope"` (el usuario debe volver a conectar su cuenta; los que conectaron antes de esta función no tienen el scope).
- La consulta (`mail_query`) la deduce el router a partir del mensaje; se recorta a 200 caracteres y `max_results ≤ 20` (10 por defecto).
- Devuelve solo metadatos y snippet (`EmailSummary`: id, hilo, remitente, asunto, fecha, snippet), nunca cuerpos. El resultado se emite como evento SSE `emails` y se guarda como artifact `emails` del mensaje.
- Los correos son **entrada no confiable** (inyección de prompt): no se pasan al LLM; solo se muestran en la UI.
- Auditoría (`email_audit`, acción `list`): sin consulta ni contenido.

### Enviar el último borrador (`LoadLastDraft` + `SendLastDraft`)
1. **Validación previa.** Antes de abrir la tarjeta, `confirm_send_email` valida el borrador (destinatarios 1–5, asunto, cuerpo, guardrail de salida; `validate_email_content`). Si no es enviable (p. ej. sin destinatario) **no se pide permiso**: el agente explica qué corregir en la tarjeta del email. `send_last_draft` repite la validación como red de seguridad.
2. **«Último borrador»** = el `emailDraft` más reciente de la conversación que aún no tenga `emailSent`, con las ediciones guardadas en el Store (`latest_email_draft` sobre `merge_stored_artifacts`). Si hay 5 borradores se elige el último; si el usuario lo editó, se envía editado. Sin borrador → mensaje «No hay ningún borrador de email pendiente de enviar» y no se abre ninguna tarjeta.
2. **Confirmación humana** (`confirm_send_email`, `interrupt()`): el grafo se pausa con `{messageId, to, cc, subject, body, attachments, contentHash, gmailConnected}`. El LLM **no** interviene en el contenido: ni destinatarios ni cuerpo salen de él.
3. **Aprobar** (`decision: "approve"` + `contentHash`): el nodo vuelve a leer el borrador; si su huella no coincide con la que vio el usuario (se editó mientras confirmaba, o el cliente no la envió), **no envía** y abre una confirmación nueva con el contenido actual. **Rechazar** o escribir otro mensaje: no se envía nada («Entendido, no envié el correo.»).
4. `SendLastDraft`: valida con `EmailPreparer` (asunto, cuerpo, destinatarios, guardrail de salida), idempotencia con clave `agent:` + sha256(conversación, mensaje, contenido) por 24 h, envía por MCP con `call_with_token_retry`, audita (`send_mcp`) y guarda `emailSent` en el Store. Un fallo al guardar la marca no revierte el envío.
5. El nodo de envío **no** tiene `RetryPolicy`, y el gateway no reintenta un envío que pudo llegar al servidor (error ambiguo `retryable=false`).
6. Errores: Gmail desconectado → mensaje con botón «Conectar Gmail» (artifact `gmailConnect`); otros → «No pude enviar el correo: …» en el chat.

### Interfaz
Tarjeta «¿Permitir que Autoapplier use Gmail?» (`GmailPermissionCard`): cabecera «Gmail», descripción con destinatario y asunto, «Ver detalles» (cuerpo), «Los datos compartidos incluyen: datos de contacto», y los botones **Denegar** (`Esc`) y **Permitir una vez** (`⏎`). No hay «Permitir siempre».

### Configuración
`GMAIL_MCP_URL`, `GMAIL_MCP_LIST_TOOL`, `GMAIL_MCP_SEND_TOOL` (`.env.example`). Pantalla de consentimiento de Google: añadir también el scope `gmail.readonly` (restringido: puede requerir verificación de la app).

## Pruebas

- Unit: `FakeEmailGateway`; validación de adjuntos ajenos (404), no-PDF (415), tamaño (413).
- Gateway (`tests/integration/test_gmail_api_gateway.py`, `httpx.MockTransport`, sin red): MIME decodificado (To/Cc/Subject/cuerpo/PDF), tildes y nombres de adjunto no ASCII, borrador con URL, 401/403/400, reintentos de borrador, envío ambiguo sin reintento, errores de conexión reintentados, 429, inyección de cabeceras.
- Idempotencia: dos `POST /email/send` con la misma key → el gateway recibe una sola llamada.
- Prueba manual documentada en `docs/manual-tests.md` contra Gmail real con una cuenta de pruebas.
- Vía MCP: `tests/integration/test_gmail_mcp_gateway.py` (`httpx.MockTransport`: listar, enviar, SSE, 401, reintentos solo en listar, timeout de envío ambiguo, `isError`, motivo del 400 enmascarado, cabecera de protocolo, `input_required` respondido una vez, -32021, adjuntos, nombres configurables) y `tests/integration/test_chat_mailbox.py` (listar con y sin scope, confirmar/denegar, falta de huella, el último de varios borradores, edición durante la confirmación, sin borrador, borrador ya enviado, fallo y reintento, aislamiento entre usuarios) con `FakeMailboxGateway`.
