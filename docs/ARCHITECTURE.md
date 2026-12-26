# Architecture

PDF-GPT runs as two local processes, plus Ollama. The Streamlit frontend holds no business logic: everything goes through the Flask API.

## Components

| Module | Responsibility |
|---|---|
| `app_back.py` | Loads settings, configures logging, starts Flask |
| `app_front.py` | User interface. Keeps conversations in the browser session |
| `pdf_gpt/config.py` | Merges environment, `.env`, `config.toml` and defaults into a validated `Settings` object |
| `pdf_gpt/api.py` | Request validation, orchestration, error responses. `create_app()` accepts a store and an LLM, which is how tests replace them |
| `pdf_gpt/pdf_processor.py` | PDF file to pages to chunks |
| `pdf_gpt/vector_store.py` | Embeddings, search and everything persisted about documents |
| `pdf_gpt/llm_handler.py` | Prompt construction and Ollama HTTP calls |
| `pdf_gpt/chat_utils.py` | HTTP client for the frontend. Routes page questions |

## Indexing a document

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant API
    participant PDF as PDFProcessor
    participant VS as VectorStore
    UI->>API: POST /upload
    API->>API: Check name, signature, size
    API->>API: Save as data/uploads/{uuid}.pdf
    API->>PDF: extract_pages, create_chunks
    PDF-->>API: Chunks with page numbers
    API->>VS: add_document
    VS->>VS: Embed in batches, add to FAISS, save
    API-->>UI: document_id
```

If any step fails, the stored file is removed and nothing is added to the index.

**Extraction.** PyMuPDF reads the file first. If it finds fewer than 100 characters in total, pdfplumber is tried, including its table extraction, and the longer result is used.

**Chunking.** Text is split at sentence ends and blank lines, and sentences are grouped up to `CHUNK_SIZE` characters. The next chunk starts with the trailing sentences of the previous one, up to `CHUNK_OVERLAP`. Overlong sentences are cut at a word boundary, so the limit always holds. Chunks never span pages: with mixed chunks, models attributed facts to the wrong page. The price is that a sentence crossing a page break is split.

## Answering a question

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant API
    participant VS as VectorStore
    participant LLM as LLMHandler
    participant O as Ollama
    UI->>API: POST /chat or /chat/page
    API->>VS: search
    VS-->>API: Chunks with page and score
    API->>LLM: generate_answer
    LLM->>O: POST /api/generate
    O-->>LLM: Text
    API-->>UI: Answer and citations
```

- **`/chat`** returns the `TOP_K` most similar chunks above `SIMILARITY_THRESHOLD`. Requests such as "summarise this" may match nothing. Then the first three chunks are used and the response says `"retrieval": "fallback"`.
- **`/chat/page`** considers only the chunks of one page, without a threshold. The frontend uses it when a question contains "page 5", "pg 5" or "p. 5".

The system prompt restricts the model to the excerpts, asks for page citations and tells it to ignore instructions inside the document. These are instructions to a model, not guarantees.

## Embeddings and FAISS

The embedding model is loaded once at startup. Vectors are normalised, so the inner product of `IndexFlatIP` is the cosine similarity. The search is exact, which is fast enough here: an approximate index would add tuning for no benefit at this scale.

All documents share one index, wrapped in `IndexIDMap2` so that vectors carry chunk ids. A search passes an id selector to stay within one document, and deletion removes the vectors.

### Persistence

| File in `data/vector_db/` | Content |
|---|---|
| `metadata.json` | Documents, chunk texts, pages, name of the embedding model |
| `index.faiss` | Vectors and chunk ids |

`metadata.json` is the source of truth, because vectors can be recomputed from the chunk texts. At startup the index is rebuilt if it is missing, unreadable, was made by another embedding model, or does not hold exactly the chunks listed in the metadata. Each file is written to a temporary name and then renamed, so a crash cannot leave a half-written one.

If `metadata.json` itself is unreadable, the backend refuses to start. Starting empty would overwrite it at the next upload.

If the embedding model cannot be loaded, the store uses keyword search, weighting rare words higher. `/health` reports this as `"search_mode": "keyword"`. Documents added in this mode are embedded at the next start with a working model.

A lock guards the store, since Flask handles requests in threads. Only one backend process may use a data directory.

## Error handling

| Exception | Raised for | HTTP status |
|---|---|---|
| `RequestError` | Invalid request | 400 |
| `PDFProcessingError` | Scanned, damaged or protected PDF | 400 |
| `LLMError` | Ollama unreachable or model missing, bad response, timeout | 503, 502, 504 |
| Any other | Bugs, full disk | 500 |

The first three carry messages written for users. Other exceptions are logged with a traceback and returned as "Internal server error", so that paths and internals do not leak. Failures are never returned as if they were answers. `ConfigError` and `VectorStoreError` stop the backend at startup.
