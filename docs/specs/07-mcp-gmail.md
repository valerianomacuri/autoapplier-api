# 07 · MCP de Gmail (enviar, borrador, adjuntos)

## Servidor

Servidor MCP **remoto oficial de Google**:

| | |
|---|---|
| URL | `https://gmailmcp.googleapis.com/mcp/v1` (`GMAIL_MCP_URL`) |
| Transporte | HTTP (streamable HTTP) |
| Auth | `Authorization: Bearer <access_token de Google del usuario>` con scope `gmail.compose` |
| Prerrequisito | En Google Cloud: habilitar la *Gmail MCP API* (`gcloud services enable gmailmcp.googleapis.com`) además de la Gmail API, y añadir el scope en la pantalla de consentimiento |
| Tools usadas | `create_draft`, `send_message` (solo estas dos; el resto del servidor no se expone) |

Datos de `create_draft` según la documentación de Google: campos `to`, `cc`, `bcc` (arrays), `subject`, `body` (texto plano), `htmlBody`, `attachments[]` con `{content: base64, filename, mimeType}`; adjuntos combinados ≤ 25 MB; devuelve un Draft con `id`, `threadId` y **`viewUrl`** (link web para abrir el borrador en Gmail).

> **No confíes en el esquema escrito aquí:** al iniciar, el gateway llama `tools/list` y lee el `inputSchema` real de `create_draft` y `send_message`. Las capacidades (`supportsAttachments`, etc.) se derivan de ese esquema. Si `send_message` no acepta `attachments`, `supportsAttachments` para envío es `false` y la UI solo permite adjuntar vía borrador.

## Port y adaptador

```python
# application/ports/email_gateway.py
class EmailGateway(Protocol):
    async def capabilities(self, user_id: UUID) -> EmailCapabilities: ...
    async def create_draft(self, user_id: UUID, email: OutgoingEmail) -> DraftResult: ...   # draft_id, view_url
    async def send(self, user_id: UUID, email: OutgoingEmail) -> SentResult: ...            # message_id, thread_id
```

`infrastructure/mcp/gmail_gateway.py`:

```python
async def _client(self, user_id) -> MultiServerMCPClient:
    token = await self._google_creds.get_access_token(user_id)
    return MultiServerMCPClient({
        "gmail": {"transport": "streamable_http", "url": settings.gmail_mcp_url,
                  "headers": {"Authorization": f"Bearer {token}"}}
    })
```

- Cliente por request/usuario (el token es por usuario). Las tools se obtienen con `await client.get_tools()` y se invocan con `tool.ainvoke(args)`; se filtra por nombre (`create_draft`, `send_message`).
- El esquema de tools se cachea en memoria 1 h (es igual para todos los usuarios).
- Timeout por llamada 30 s; reintentos (máx. 2, backoff exponencial) **solo** en `create_draft` y en errores de conexión antes de que la petición llegue al servidor. `send` **no** se reintenta automáticamente (riesgo de doble envío): se protege con idempotencia.
- Respuesta del tool: parsear el JSON devuelto; si no trae `viewUrl`, construir `https://mail.google.com/mail/u/0/#drafts?compose={message_id}` como respaldo.

## Casos de uso

### `GetEmailCapabilities`
`gmailConnected` (existe `GoogleCredential` válida) · `canCreateDraft` / `canSend` (las tools existen) · `supportsAttachments` (el esquema tiene `attachments`) · `maxAttachmentMb = 25`.

### `CreateGmailDraft` y `SendGmailEmail`
1. Validar `EmailRequest` (destinatarios `EmailStr`, 1–5; asunto 1–200; cuerpo 1–20 000).
2. Guardrail de salida sobre asunto/cuerpo (`08-…`): sin secretos, sin placeholders `[...]`.
3. Adjuntos: cada `attachmentDocumentId` debe ser un `KnowledgeDocument` **del usuario**, `mime_type = application/pdf`, `status = ready`; total ≤ 25 MB → leer de `FileStorage` y codificar base64.
4. `SendGmailEmail` exige header `Idempotency-Key`. Se guarda `(user_id, key) → resultado` en DB 24 h (tabla `idempotency_keys`: `user_id`, `key`, `response_json`, `created_at`); una repetición devuelve la respuesta guardada sin reenviar.
5. Errores: sin credencial → `409 GMAIL_NOT_CONNECTED`; 401 de Google → reintentar una vez con token renovado, luego `409 GMAIL_NOT_CONNECTED`; otros → `502 UPSTREAM_ERROR {retryable}`.
6. Log de auditoría (sin cuerpo): `user_id`, acción, nº destinatarios, nº adjuntos, resultado.

## Flujo en la UI (resumen; detalle en el frontend)

```
Email generado → tarjeta editable (Para, Asunto, Cuerpo, [Adjuntar PDF si supportsAttachments])
   ├─ "Enviar con Gmail"         → modal de confirmación → POST /email/send (Idempotency-Key)
   └─ "Abrir borrador en Gmail"  → POST /email/drafts → window.open(viewUrl, "_blank")
```

## Pruebas

- Unit: `FakeEmailGateway`; validación de adjuntos ajenos (404), no-PDF (415), tamaño (413).
- Integración del adaptador con un servidor MCP **falso** local (FastMCP o un stub HTTP) que expone `create_draft`/`send_message` con y sin `attachments` → verifica la detección de capacidades.
- Idempotencia: dos `POST /email/send` con la misma key → el stub recibe una sola llamada.
- Prueba manual documentada en `docs/manual-tests.md` contra Gmail real con una cuenta de pruebas.
