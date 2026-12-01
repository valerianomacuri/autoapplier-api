# 06 · RAG (base de conocimiento con pgvector)

## Ingesta

```
POST /knowledge/documents (multipart)
  └─ UploadDocument (use case): valida tipo/tamaño → FileStorage.save → KnowledgeDocument(status=pending)
       └─ BackgroundTasks → IngestDocument(document_id)
            status=processing
            1. DocumentParser.parse(path, mime) → list[Section(text, page, heading)]
            2. Chunker.split(sections) → list[Chunk]
            3. Embedder.embed_documents([c.content]) en lotes de 64
            4. VectorStore.replace_document_chunks(document_id, chunks)   # transacción
            status=ready, chunk_count=n     (cualquier excepción → status=failed, error_message)
```

| Paso | Implementación (`infrastructure/rag/`) |
|---|---|
| Validación | extensión + `mime_type` declarado + firma de archivo (PDF empieza por `%PDF`, DOCX es zip con `word/document.xml`); ≤ `MAX_UPLOAD_MB`; nombre saneado; se guarda como `{user_id}/{document_id}{ext}` |
| Parsing | PDF: `pypdf` por página. DOCX: `python-docx` por párrafo, usando estilos `Heading*` como `section`. MD/TXT: por encabezados `#`. PDF sin texto extraíble → `failed` con mensaje "PDF escaneado sin texto" |
| Chunking | `RecursiveCharacterTextSplitter.from_tiktoken_encoder(chunk_size=500, chunk_overlap=80)`; cada chunk se prefija con contexto: `"[{kind}] {filename} › {section}\n"` (mejora la recuperación de fragmentos cortos) |
| Embeddings | `OpenAIEmbeddings(model=OPENAI_EMBEDDING_MODEL)` (dim = `EMBEDDING_DIM`, 1536 por defecto) |
| Almacén | tabla `document_chunks` con `Vector(EMBEDDING_DIM)` (`pgvector.sqlalchemy`); índice **HNSW** `vector_cosine_ops` |

Reintento: la ingesta reintenta embeddings ante errores transitorios (ya cubierto por `max_retries` del cliente). Re-subir el mismo archivo crea un documento nuevo (no hay deduplicación: fuera de alcance).

## Recuperación

`PgVectorStore.search(user_id, query_embedding, k, kinds)`:

```sql
SELECT id, document_id, content, metadata, 1 - (embedding <=> :q) AS score
FROM document_chunks
WHERE user_id = :user_id AND (:kinds IS NULL OR metadata->>'kind' = ANY(:kinds))
ORDER BY embedding <=> :q
LIMIT :k_fetch;          -- k_fetch = k * 3
```

Después, en Python:
1. Filtrar `score < MIN_SCORE` (0.25, configurable).
2. **MMR** (λ = 0.7) sobre los `k_fetch` para diversidad → `k` resultados.
3. Devolver `RetrievedChunk{id, content, source: "{filename}#p{page}", kind, score}`.

`infrastructure/rag/retriever.py` expone además un `BaseRetriever` de LangChain (`KnowledgeRetriever`) que envuelve lo anterior, usado por la tool `search_knowledge_base` y por las evaluaciones de Ragas (mismo camino de código que producción).

## Reglas

- **Aislamiento:** toda búsqueda filtra por `user_id` en SQL. Test de integración: dos usuarios con CV distintos; las búsquedas del usuario A nunca devuelven chunks de B.
- Sin documentos `ready` → la tool devuelve lista vacía y el agente avisa: "Sube tu CV en Documentos para personalizar el email" (el email se genera igual, genérico y sin inventar experiencia).
- Borrar un documento borra sus chunks (`ON DELETE CASCADE`) y el archivo.

## Criterios de aceptación

- Subir un PDF de CV → pasa a `ready` en < 30 s con `chunkCount > 0`.
- Búsqueda "experiencia con FastAPI" devuelve chunks del CV con `score` decreciente y fuentes con página.
- PDF escaneado → `failed` con mensaje claro.
- Ragas (`09-evaluaciones-observabilidad.md`) supera umbrales en el golden set.
