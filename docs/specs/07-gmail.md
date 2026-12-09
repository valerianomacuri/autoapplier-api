# 07 · Gmail (enviar, borrador, adjuntos)

## Decisión: Gmail API directa, sin MCP

El envío se hace con la **Gmail API** (`https://gmail.googleapis.com/gmail/v1/users/me/...`) usando el access token OAuth del usuario. Se evaluó y descartó el servidor MCP remoto de Google (`gmailmcp.googleapis.com`):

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

## Pruebas

- Unit: `FakeEmailGateway`; validación de adjuntos ajenos (404), no-PDF (415), tamaño (413).
- Gateway (`tests/integration/test_gmail_api_gateway.py`, `httpx.MockTransport`, sin red): MIME decodificado (To/Cc/Subject/cuerpo/PDF), tildes y nombres de adjunto no ASCII, borrador con URL, 401/403/400, reintentos de borrador, envío ambiguo sin reintento, errores de conexión reintentados, 429, inyección de cabeceras.
- Idempotencia: dos `POST /email/send` con la misma key → el gateway recibe una sola llamada.
- Prueba manual documentada en `docs/manual-tests.md` contra Gmail real con una cuenta de pruebas.
