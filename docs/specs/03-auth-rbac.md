# 03 · Autenticación (Google OAuth + JWT) y RBAC

## Flujo de login (Authorization Code + PKCE, del lado del backend)

```
Frontend                       API                                   Google
   │  click "Continuar con Google"                                     │
   │──► GET /api/v1/auth/google/login ─────────────────────────────────│
   │                              genera state + code_verifier,        │
   │                              los guarda en cookie firmada (5 min) │
   │◄── 302 accounts.google.com (scope, state, code_challenge,         │
   │        access_type=offline, include_granted_scopes=true)          │
   │──────────────────────────────── consentimiento ──────────────────►│
   │◄── 302 /api/v1/auth/google/callback?code&state ───────────────────│
   │                              valida state, canjea code,            │
   │                              verifica id_token (aud, iss, exp),    │
   │                              upsert User, guarda refresh_token     │
   │                              de Google cifrado (Fernet),           │
   │                              crea refresh token propio (cookie)    │
   │◄── 302 {FRONTEND_URL}/auth/callback                                │
   │──► POST /api/v1/auth/refresh (cookie) → { access_token, user }     │
```

- **Scopes de Google:** `openid email profile https://www.googleapis.com/auth/gmail.compose https://www.googleapis.com/auth/gmail.readonly`.
  `gmail.compose` permite crear borradores y enviar (Gmail API y MCP). `gmail.readonly` permite que el agente liste correos por el MCP; los usuarios que conectaron Gmail antes no lo tienen y deben volver a conectar (`409 GMAIL_NOT_CONNECTED` con `details.reason = "missing_scope"`). Los scopes concedidos se guardan en `GoogleCredential.scopes`.
- `prompt=consent` solo si el usuario aún no tiene `GoogleCredential` (para obtener `refresh_token`).
- Si Google no devuelve `refresh_token` y no existe uno guardado → el usuario puede usar la app, pero las funciones de Gmail devuelven `409 GMAIL_NOT_CONNECTED` y la UI ofrece "Reconectar Gmail" (repite el login con `prompt=consent`).

## Tokens propios

| Token | Formato | Dónde vive | TTL |
|---|---|---|---|
| Access | JWT HS256. Claims: `sub` (user id), `role`, `email`, `iat`, `exp`, `jti`, `typ="access"`, `iss="autoapplier-api"` | Memoria del frontend; header `Authorization: Bearer` | 15 min |
| Refresh | Opaco (32 bytes aleatorios, url-safe); se guarda **hash** SHA-256 en `refresh_tokens` | Cookie `aa_refresh`: `HttpOnly`, `Secure` (no en dev), `SameSite=Lax`, `Path=/api/v1/auth` | 7 días |

- **Rotación:** cada `POST /auth/refresh` revoca el refresh actual y emite uno nuevo (`replaced_by`). Si llega un refresh **ya revocado** → se revocan todos los refresh del usuario (detección de reutilización) y `401`.
- `POST /auth/logout` revoca el refresh actual y borra la cookie.
- Verificación del access token en `get_current_user`: firma, `exp`, `typ`, `iss`; usuario existe y `is_active`. El `role` se relee de DB (el claim es solo informativo para la UI), para que un cambio de rol aplique de inmediato.

## RBAC

| Rol | Permisos |
|---|---|
| `user` | CRUD de **sus propios** recursos: documentos, conversaciones, posiciones, aplicaciones, entrevistas; dashboard propio; Gmail propio. |
| `admin` | Todo lo de `user` + `admin:users:read`, `admin:users:write` (listar usuarios, cambiar rol, activar/desactivar). |

Implementación:

- `domain/value_objects/role.py`: `Role` enum + mapa `ROLE_PERMISSIONS: dict[Role, frozenset[Permission]]`.
- `infrastructure/http/dependencies.py`: `require_permission(Permission.ADMIN_USERS_READ)` como dependencia.
- Propiedad de recursos: los casos de uso reciben `current_user_id` y los repositorios **siempre** filtran por `user_id`. Recurso de otro usuario → `404` (no `403`, para no revelar existencia).
- Un admin no puede quitarse su propio rol admin si es el último admin (`409 LAST_ADMIN`).

## Acceso de Google para Gmail

`GoogleCredentialsStore` (port) → `get_access_token(user_id)`: descifra el refresh token, pide un access token a Google (cache en memoria por usuario hasta `exp - 60s`), y lo devuelve. Si Google responde `invalid_grant` → borra la credencial y lanza `GmailNotConnected`.

## Pruebas mínimas

- Unit: emisión/verificación JWT (expirado, firma inválida, `typ` incorrecto).
- Integración: rotación de refresh, reutilización detectada, `require_permission` (403 para `user` en `/admin/*`), aislamiento entre dos usuarios en cada recurso.
- El callback de Google se prueba con un `GoogleIdentityProvider` falso.
