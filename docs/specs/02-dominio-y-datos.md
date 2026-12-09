# 02 · Dominio y modelo de datos

## Entidades de dominio

### User
| Campo | Tipo | Notas |
|---|---|---|
| id | UUID | |
| email | str | único |
| name | str | |
| avatar_url | str \| None | |
| google_sub | str | único (subject del ID token) |
| role | `Role` (`user` \| `admin`) | default `user`; `admin` si el email está en `ADMIN_EMAILS` en el primer login |
| is_active | bool | |
| created_at | datetime (UTC) | |

### JobPosting (job description guardada)
| Campo | Tipo | Notas |
|---|---|---|
| id | UUID | |
| user_id | UUID | dueño |
| company | str | requerido |
| position | str | título del puesto, requerido |
| technologies | list[str] | normalizadas (trim, sin duplicados, case-insensitive) |
| modality | `Modality` (`remote` \| `hybrid` \| `onsite` \| `unknown`) | |
| location | str \| None | |
| seniority | str \| None | p. ej. Junior/Mid/Senior/Lead |
| salary | `Salary` \| None | VO: `min: Decimal\|None`, `max: Decimal\|None`, `currency: str\|None` (ISO 4217), `period: "year"\|"month"\|"hour"\|None`, `raw: str\|None` |
| contact_email | str \| None | email al que aplicar, si la JD lo trae |
| url | str \| None | URL de la JD |
| raw_description | str | texto original de la JD |
| created_at / updated_at | datetime | |

Invariantes: `company` y `position` no vacíos; si `salary.min` y `salary.max` existen → `min ≤ max`.

### KnowledgeDocument
| Campo | Tipo | Notas |
|---|---|---|
| id, user_id | UUID | |
| filename | str | |
| mime_type | str | `application/pdf`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, `text/markdown`, `text/plain` |
| kind | `cv` \| `projects` \| `experience` \| `other` | lo elige el usuario al subir |
| size_bytes | int | ≤ `MAX_UPLOAD_MB` |
| storage_path | str | ruta interna (nunca se expone) |
| status | `pending` \| `processing` \| `ready` \| `failed` | |
| error_message | str \| None | |
| chunk_count | int | |
| created_at | datetime | |

### DocumentChunk
`id`, `document_id`, `user_id`, `chunk_index`, `content`, `embedding: vector(EMBEDDING_DIM)`, `metadata` (jsonb: `kind`, `filename`, `page`, `section`).

### ApplicationDay (contador de aplicaciones)
| Campo | Tipo | Notas |
|---|---|---|
| id, user_id | UUID | |
| day | date | único por `(user_id, day)` |
| count | int | `≥ 0`; si queda en 0 se puede eliminar |
| updated_at | datetime | |

Reglas: "Añadir N" a una fecha hace *upsert* sumando (`count += N`, `1 ≤ N ≤ 100`). "Editar" fija el valor (`0 ≤ count ≤ 1000`). "Eliminar" borra el día.

### Interview
| Campo | Tipo | Notas |
|---|---|---|
| id, user_id | UUID | |
| company_name | str | texto libre o copiado de la JD |
| job_posting_id | UUID \| None | si se eligió una JD guardada |
| scheduled_at | datetime con zona (timestamptz) | fecha + hora |
| type | `InterviewType` | ver abajo |
| job_url | str \| None | URL de la JD (se autocompleta desde la JD si existe) |
| created_at / updated_at | datetime | |

`InterviewType`: `hr`, `technical_theory`, `live_coding`, `take_home_defense`, `system_design`, `algorithms`, `cultural`.

Etiquetas UI: HR · Teórica técnica · Live coding · Defensa de take-home challenge · System design · Algoritmos · Cultural.

Estado **derivado** (no se guarda): `upcoming` si `scheduled_at > now`, `past` en caso contrario.

### Conversation
`id` (= `thread_id` de LangGraph), `user_id`, `title` (primeras ~60 letras del primer mensaje o generado), `created_at`, `updated_at`. Los mensajes viven en el checkpointer de LangGraph (fuente de verdad); el historial se lee con `graph.aget_state`.

### RefreshToken
`id`, `user_id`, `token_hash` (SHA-256), `expires_at`, `revoked_at`, `replaced_by`, `created_at`.

### GoogleCredential
`user_id` (PK), `refresh_token_encrypted` (Fernet), `scopes`, `updated_at`. Se usa para obtener access tokens de Google y llamar a la Gmail API.

## Esquema SQL (resumen; implementar con modelos ORM + Alembic)

```sql
CREATE EXTENSION IF NOT EXISTS vector;

users(id uuid pk, email text unique not null, name text, avatar_url text,
      google_sub text unique not null, role text not null default 'user',
      is_active bool not null default true, created_at timestamptz not null)

job_postings(id uuid pk, user_id uuid fk users on delete cascade, company text not null,
      position text not null, technologies text[] not null default '{}', modality text not null,
      location text, seniority text, salary_min numeric, salary_max numeric,
      salary_currency text, salary_period text, salary_raw text, contact_email text,
      url text, raw_description text not null, created_at timestamptz, updated_at timestamptz)
  index (user_id, created_at desc)

knowledge_documents(...)                         index (user_id)
document_chunks(id uuid pk, document_id fk on delete cascade, user_id uuid not null,
      chunk_index int, content text, embedding vector(1536), metadata jsonb)
  index hnsw (embedding vector_cosine_ops); index (user_id)

application_days(id uuid pk, user_id fk, day date not null, count int not null check (count >= 0),
      updated_at timestamptz, unique(user_id, day))

interviews(id uuid pk, user_id fk, company_name text not null, job_posting_id uuid fk null
      on delete set null, scheduled_at timestamptz not null, type text not null, job_url text,
      created_at timestamptz, updated_at timestamptz)
  index (user_id, scheduled_at)

conversations(id uuid pk, user_id fk, title text, created_at, updated_at)
refresh_tokens(...), google_credentials(...)
idempotency_keys(user_id uuid, key text, response_json jsonb, created_at timestamptz,
      primary key (user_id, key))           -- envío de emails; se purgan > 24 h
-- Tablas de LangGraph (no están en nuestros modelos; Alembic las ignora): las crean
-- AsyncPostgresSaver.setup() (checkpoints*) y AsyncPostgresStore.setup() (`store`, `store_migrations`)
-- en el lifespan. No hay tabla de «emails enviados»: el borrador editado y la marca de envío viven
-- en el Store, namespace (user_id, conversation_id, message_id), claves `emailDraft`/`emailSent`.
```

## Métricas del dashboard

Todas las métricas se calculan en la **zona horaria del usuario** (parámetro `tz`, IANA, p. ej. `America/Lima`). Semana = ISO (lunes–domingo). "Últimos N días" incluye hoy.

### Resumen (`GET /dashboard/summary?tz=`)
| Clave | Definición |
|---|---|
| `applications.total` | Σ `count` de todos los días |
| `applications.today` | `count` de hoy |
| `applications.last_7d` / `last_30d` / `last_90d` | Σ en la ventana |
| `applications.this_week` / `this_month` | Σ semana ISO actual / mes calendario actual |
| `applications.avg_per_day_7d` / `_30d` | suma ventana ÷ N días (2 decimales) |
| `interviews.total` | número de entrevistas |
| `interviews.this_week` | `scheduled_at` dentro de la semana ISO actual |
| `interviews.last_7d` / `last_30d` | `scheduled_at` en la ventana pasada (hasta ahora) |
| `interviews.upcoming_count` | `scheduled_at > now` |
| `interviews.next` | la próxima (`id`, `company_name`, `type`, `scheduled_at`) o `null` |
| `interviews.by_type` | `{type: count}` para los 7 tipos (incluye ceros) |

### Series (`GET /dashboard/series`)
Parámetros: `metric=applications|interviews`, `granularity=day|week|month`, `range=7|30|90|180|365` (días), `tz`.
Devuelve buckets contiguos **rellenando con 0** los huecos: `[{ "bucket": "2026-11-24", "value": 3 }]` (para `week` el bucket es el lunes; para `month` `YYYY-MM-01`).

Combinaciones que usa la UI: aplicaciones por día (7/30/90), por semana (30/90), por mes (90/365); entrevistas por semana (30/90), por mes (90/365), por día (7/30).

Implementación: consultas SQL agregadas con `generate_series` + `date_trunc` en la zona del usuario (`AT TIME ZONE :tz`). Tests unitarios con fechas fijas (inyectar `Clock`).
