# Pruebas manuales

Pruebas que requieren servicios reales y no corren en CI. Se ejecutan con una **cuenta de Google de pruebas**, nunca con la personal.

## B6 · Gmail vía MCP (borrador, envío, adjunto PDF)

### Prerrequisitos (una sola vez)

1. En el proyecto de Google Cloud del cliente OAuth:
   - `gcloud services enable gmail.googleapis.com gmailmcp.googleapis.com`
   - Pantalla de consentimiento: añadir el scope `https://www.googleapis.com/auth/gmail.compose` y la cuenta de pruebas como usuario de prueba.
2. `.env` con `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `FERNET_KEY`, `JWT_SECRET` y `GMAIL_MCP_URL=https://gmailmcp.googleapis.com/mcp/v1`.
3. `docker compose up -d db && uv run alembic upgrade head && uv run fastapi dev src/autoapplier/main.py`.
4. Iniciar sesión **con la cuenta de pruebas** desde el navegador (`GET /api/v1/auth/google/login`) y aceptar el scope de Gmail. Si la cuenta ya había iniciado sesión antes sin ese scope, revocar el acceso en <https://myaccount.google.com/permissions> y repetir (el login pide `prompt=consent` cuando falta el refresh token).
5. Obtener un access token de la API (`POST /api/v1/auth/refresh` con la cookie) y exportarlo: `TOKEN=<accessToken>`.

Las llamadas usan `API=http://localhost:8000/api/v1`.

### 1. Capacidades

```bash
curl -s $API/email/capabilities -H "Authorization: Bearer $TOKEN"
```

**Esperado:** `gmailConnected: true`, `canCreateDraft: true`, `canSend: true`. `supportsAttachments` refleja el `inputSchema` real de `create_draft` (si es `false`, saltar el paso 4).

### 2. Borrador se abre con `viewUrl`

```bash
curl -s -X POST $API/email/drafts -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"to":["<cuenta-de-pruebas>@gmail.com"],"subject":"Prueba B6 borrador","body":"Hola, este es un borrador de prueba."}'
```

**Esperado:** `200` con `{ "draftId": "...", "viewUrl": "https://mail.google.com/..." }`. Abrir `viewUrl` en el navegador → Gmail muestra el borrador con ese asunto y cuerpo, y aparece en la carpeta *Borradores*.

### 3. Envío llega + idempotencia

```bash
KEY=$(uuidgen)
curl -s -X POST $API/email/send -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: $KEY" \
  -H "Content-Type: application/json" \
  -d '{"to":["<cuenta-de-pruebas>@gmail.com"],"subject":"Prueba B6 envío","body":"Hola, este es un envío de prueba."}'
# repetir exactamente el mismo comando (misma $KEY)
```

**Esperado:**
- El correo llega a la bandeja de entrada (y queda en *Enviados*).
- La primera respuesta es `200 { "messageId": "...", "threadId": "..." }`; la repetición devuelve **los mismos ids** y **no** llega un segundo correo.
- Sin el header `Idempotency-Key` → `400 VALIDATION_ERROR`.

### 4. PDF adjunto visible

1. Subir un PDF: `curl -s -X POST $API/knowledge/documents -H "Authorization: Bearer $TOKEN" -F kind=cv -F "file=@cv.pdf;type=application/pdf"` y esperar a `status: "ready"` (`GET /knowledge/documents/{id}`).
2. Repetir el paso 2 (borrador) y el paso 3 (envío con **otra** `Idempotency-Key`) añadiendo `"attachmentDocumentIds": ["<id>"]`.

**Esperado:** el borrador y el correo recibido muestran el PDF adjunto con el nombre original, y se puede abrir/descargar. Si el envío con adjunto responde `400` ("no admite adjuntos") es que `send_message` no declara `attachments` en su esquema: adjuntar solo vía borrador.

### 5. Errores

| Acción | Esperado |
|---|---|
| Revocar el acceso de la app en <https://myaccount.google.com/permissions> y repetir el paso 3 | `409 GMAIL_NOT_CONNECTED`; `GET /auth/me` → `gmailConnected: false`; volver a iniciar sesión lo restaura |
| `GMAIL_MCP_URL` apuntando a un puerto cerrado y repetir el paso 2 | `502 UPSTREAM_ERROR` con `details.retryable: true` tras 2 reintentos |
| Adjuntar un documento de **otro** usuario / un `.docx` / >25 MB | `404` / `415` / `413` |

### 6. Marca de enviado en el chat (opcional)

Con una conversación que tenga una tarjeta de email, enviar con `conversationId` y `messageId` (el `messageId` del evento `done`). `GET /chat/conversations/{id}/messages` debe traer `artifacts.emailSent` en ese mensaje, y el `pendingInterrupt` (si lo había) sigue resoluble con el `id` que devuelve ese GET.

### Registro

| Fecha | Cuenta de pruebas | Pasos 1–6 | Notas |
|---|---|---|---|
| _pendiente_ | | | Aún no ejecutada con Gmail real |
