# REST API

Base URL: `http://127.0.0.1:5000`. There is no authentication.

Errors have a matching HTTP status and the form `{"error": "Document not found"}`. Any endpoint can return `400` for a `Host` header that is not in `ALLOWED_HOSTS`, and `500` for an unexpected error.

## `GET /health`

```json
{
  "status": "healthy",
  "timestamp": "2026-01-01T12:00:00+00:00",
  "documents_loaded": 2,
  "search_mode": "semantic"
}
```

`search_mode` is `keyword` if the embedding model could not be loaded.

## `GET /ollama-status`

Always `200`. `status` is `ready` or `not_ready`, and `message` says what to do. Models are never downloaded automatically.

```json
{
  "status": "not_ready",
  "model": "llama3",
  "message": "Model llama3 is not installed. Run: ollama pull llama3"
}
```

## `POST /upload`

`multipart/form-data` with the PDF in the field `file`. Responds once the document is indexed.

```json
{
  "document_id": "22daf7cf-f336-43d5-ba86-8aaad347111d",
  "filename": "report.pdf",
  "chunks": 42,
  "status": "processed"
}
```

| Status | Reason |
|---|---|
| `400` | No file, not a PDF, damaged, password protected, or without text |
| `413` | Larger than `MAX_FILE_SIZE` |

## `POST /chat`

```json
{
  "document_id": "22daf7cf-f336-43d5-ba86-8aaad347111d",
  "question": "How much is the annual membership?"
}
```

`question` may have up to 2000 characters. Response:

```json
{
  "answer": "Annual membership costs 45 euros for adults (page 2).",
  "sources": ["Membership and tickets\nAnnual membership is priced at..."],
  "citations": [
    {
      "text": "Membership and tickets\nAnnual membership is priced at 45 euros for adults.",
      "page": 2,
      "score": 0.57
    }
  ],
  "retrieval": "semantic",
  "document_id": "22daf7cf-f336-43d5-ba86-8aaad347111d"
}
```

- `citations` are the chunks given to the model, best first. `sources` holds the same texts cut to 300 characters.
- `score` is the cosine similarity, or a keyword score between 0 and 1 in keyword mode. It is `null` for chunks that were not ranked.
- `retrieval` is `semantic`, `keyword`, or `fallback` if nothing matched and the start of the document was used.

| Status | Reason |
|---|---|
| `400` | Not a JSON object, or a missing, mistyped or too long field |
| `404` | Unknown document |
| `502` | Ollama failed or returned nothing usable |
| `503` | Ollama is unreachable, or the model is not installed |
| `504` | No answer within `OLLAMA_TIMEOUT` |

## `POST /chat/page`

Like `/chat`, with a required `page_number`, counted from 1 at the start of the file.

```json
{
  "document_id": "22daf7cf-f336-43d5-ba86-8aaad347111d",
  "question": "Explain this page",
  "page_number": 3
}
```

The response also contains `page_number`, and `retrieval` is `page`. Citations are in reading order. If the page does not exist or has no text, the status is `200`, `answer` says so and `citations` is empty. Errors are the same as for `/chat`.

## `GET /documents`

```json
{
  "count": 1,
  "documents": [
    {
      "id": "22daf7cf-f336-43d5-ba86-8aaad347111d",
      "filename": "report.pdf",
      "upload_time": "2026-01-01T12:00:00+00:00",
      "pages_with_text": 12,
      "chunk_count": 42,
      "text_length": 31250
    }
  ]
}
```

## `DELETE /documents/<document_id>`

Deletes the stored PDF, its text and its vectors. Returns `{"message": "Document deleted successfully"}`, or `404`.

## `GET /documents/<document_id>/debug`

Returns `document_info`, as in the list above, and `sample_chunks`, the start of the first three chunks. Useful for checking what was extracted. `404` for an unknown document.
