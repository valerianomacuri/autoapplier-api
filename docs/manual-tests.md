# Pruebas manuales

Pruebas que requieren servicios reales y no corren en CI. Se ejecutan con una **cuenta de Google de pruebas**, nunca con la personal.

## B6 · Gmail API (borrador, envío, adjunto PDF)

### Prerrequisitos (una sola vez)

1. En el proyecto de Google Cloud del cliente OAuth:
   - `gcloud services enable gmail.googleapis.com`
   - Pantalla de consentimiento: añadir el scope `https://www.googleapis.com/auth/gmail.compose` y la cuenta de pruebas como usuario de prueba.
2. `.env` con `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `FERNET_KEY` y `JWT_SECRET`.
3. `docker compose up -d db && uv run alembic upgrade head && uv run fastapi dev src/autoapplier/main.py`.
4. Iniciar sesión **con la cuenta de pruebas** desde el navegador (`GET /api/v1/auth/google/login`) y aceptar el scope de Gmail. Si la cuenta ya había iniciado sesión antes sin ese scope, revocar el acceso en <https://myaccount.google.com/permissions> y repetir (el login pide `prompt=consent` cuando falta el refresh token).
5. Obtener un access token de la API (`POST /api/v1/auth/refresh` con la cookie) y exportarlo: `TOKEN=<accessToken>`.

Las llamadas usan `API=http://localhost:8000/api/v1`.

### 1. Capacidades

```bash
curl -s $API/email/capabilities -H "Authorization: Bearer $TOKEN"
```

**Esperado:** `gmailConnected: true`, `canCreateDraft: true`, `canSend: true`. `supportsAttachments: true`. La respuesta es inmediata: no hay llamada a Google.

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

**Esperado:** el borrador y el correo recibido muestran el PDF adjunto con el nombre original, y se puede abrir/descargar. Probar también un PDF grande (cercano a 20 MB): base64 + MIME agranda el mensaje ~33 % y Gmail limita el total a 25 MB, así que podría responder `502` («Gmail rechazó la solicitud»).

### 5. Errores

| Acción | Esperado |
|---|---|
| Revocar el acceso de la app en <https://myaccount.google.com/permissions> y repetir el paso 3 | `409 GMAIL_NOT_CONNECTED`; `GET /auth/me` → `gmailConnected: false`; volver a iniciar sesión lo restaura |
| Cortar la red del servidor (o bloquear `gmail.googleapis.com`) y repetir el paso 2 | `502 UPSTREAM_ERROR` con `details.retryable: true` tras 2 reintentos |
| Adjuntar un documento de **otro** usuario / un `.docx` / >25 MB | `404` / `415` / `413` |

### 6. Envío y ediciones persistentes en el chat (opcional)

Con una conversación que tenga una tarjeta de email: (a) editar asunto/destinatarios/cuerpo en la tarjeta, esperar ~1 s y recargar: debe mostrar lo editado (`PATCH …/artifacts/email-draft`). (b) Enviar con `conversationId` y `messageId` (el `messageId` del evento `done`). `GET /chat/conversations/{id}/messages` debe traer `artifacts.emailSent` y el `emailDraft` con el texto enviado. El `pendingInterrupt` (si lo había) conserva el **mismo `id`** y sigue resoluble: enviar/editar y guardar la posición funcionan en cualquier orden. Al borrar la conversación, `SELECT count(*) FROM store` baja (se borran sus items). (c) Un `PATCH` tras enviar responde `409 EMAIL_ALREADY_SENT`.

### 7. Guardar una job description enviada antes

1. En una conversación nueva, pegar una job description: aparece el borrador y la tarjeta «¿Guardar esta posición?».
2. **No** responder la tarjeta: escribir otro mensaje (p. ej. «hazlo más corto»). La tarjeta anterior queda como «No guardada».
3. Escribir «guárdala» (o «guarda la job position»). **Esperado:** vuelve a abrirse la tarjeta con empresa, posición y demás campos **rellenos** de esa job description (no vacíos). Guardar → aparece en `/jobs`.
4. Pegar una segunda job description y escribir «guárdala». **Esperado:** la tarjeta lleva los datos de la **segunda**.
5. En una conversación nueva, sin pegar nada, escribir «guárdala». **Esperado:** «No encuentro ninguna job description en esta conversación. Pégala y la guardo.», sin tarjeta.

### Registro

| Fecha | Cuenta de pruebas | Pasos 1–7 | Notas |
|---|---|---|---|
| _pendiente_ | | | Aún no ejecutada con Gmail real |

---

## B10 · Gmail por MCP (listar y enviar el último borrador)

### Prerrequisitos
1. Pantalla de consentimiento: añadir también `https://www.googleapis.com/auth/gmail.readonly`. Volver a conectar la cuenta de pruebas (si Google no devuelve refresh token, revocar el acceso en <https://myaccount.google.com/permissions> y repetir el login).
2. `.env`: `GMAIL_MCP_URL`, `GMAIL_MCP_LIST_TOOL`, `GMAIL_MCP_SEND_TOOL`.
3. **Spike:** llamar a `tools/list` en `GMAIL_MCP_URL` con un access token real y confirmar nombres de herramienta, argumentos y forma de la respuesta; ajustar `gmail_mcp_gateway.py` si difieren.

### Pasos
1. En el chat: «muéstrame mis últimos correos». **Esperado:** tarjeta «Tus últimos correos» con remitente, asunto, fecha y snippet.
2. Sin el scope `gmail.readonly` (cuenta que conectó antes): mismo mensaje. **Esperado:** aviso y botón «Reconectar Gmail».
3. Generar 2–3 borradores en la misma conversación, editar el último en la tarjeta y escribir «envía el email». **Esperado:** tarjeta «¿Permitir que Autoapplier use Gmail?» con el destinatario y el asunto **del último borrador editado**; «Ver detalles» muestra el cuerpo; sin botón «Permitir siempre».
4. Pulsar **Denegar** (o `Esc`). **Esperado:** «Entendido, no envié el correo.» y nada en la carpeta de enviados.
5. Repetir y pulsar **Permitir una vez** (o `⏎`). **Esperado:** el correo llega con las ediciones y el borrador pasa a «Enviado».
6. Con la tarjeta abierta, editar el borrador en otra pestaña y pulsar **Permitir una vez**. **Esperado:** no se envía y aparece una confirmación nueva con el contenido actualizado.
7. Pedir «envía el email» otra vez sin borradores pendientes. **Esperado:** «No hay ningún borrador de email pendiente de enviar…», sin tarjeta.

8. Con un borrador **sin destinatario** (oferta sin email de contacto), pedir «envía el email». **Esperado:** no aparece la tarjeta; el agente dice que falta el destinatario. Añadirlo en la tarjeta del email y repetir: aparece la tarjeta.
9. Si «Permitir una vez» falla, el chat debe mostrar «Gmail rechazó la solicitud: <motivo>». Anotar el motivo y, en el log, `status`/`rpc_code`/`reason` (`gmail mcp: solicitud rechazada`).

### Registro (B10)

| Fecha | Cuenta de pruebas | Pasos 1–7 | Notas |
|---|---|---|---|
| 2026-12-19 | cuenta propia de pruebas | 1, 3–5 (listar y envío) | Envío del último borrador OK tras corregir el protocolo (versión en cabecera y `_meta`, `Mcp-Method`, `Mcp-Name`). Google pidió su propia aprobación (`input_required`) y se respondió `ALLOW_ONCE` con éxito. Pasos 2, 6 y 7 sin verificar; el 4 y la validación previa del 8 vistos en las pruebas |
