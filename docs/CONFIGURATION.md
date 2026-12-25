# Configuration

Values are taken from the first of these that defines them:

1. Environment variable
2. `.env` file in the project root (copy `.env.example`)
3. `config.toml`
4. Built-in default, equal to the values in the shipped `config.toml`

Environment variables have the name of the setting, without the section: `OLLAMA_MODEL=mistral python app_back.py`. Lists are comma-separated. Restart the backend after a change, and the frontend after changing `FLASK_PORT` or `OLLAMA_TIMEOUT`.

Invalid values stop the backend with a message. Unknown settings are ignored with a warning. Relative paths start at the project root.

## Settings

| Setting | Default | Description |
|---|---|---|
| **`[server]`** | | |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama address. Forms used by Ollama itself, such as `127.0.0.1:11434`, are accepted |
| `OLLAMA_MODEL` | `llama3` | Model name as shown by `ollama list` |
| `OLLAMA_TIMEOUT` | `120` | Seconds to wait for an answer |
| `FLASK_HOST` | `127.0.0.1` | Interface the backend listens on. Read [SECURITY.md](../SECURITY.md) before changing it |
| `FLASK_PORT` | `5000` | Backend port |
| `FLASK_DEBUG` | `false` | Flask debugger, which can execute code. Never enable it on a reachable interface |
| **`[storage]`** | | |
| `UPLOAD_FOLDER` | `data/uploads` | Uploaded PDFs |
| `VECTOR_DB_PATH` | `data/vector_db` | Index and extracted text |
| `MAX_FILE_SIZE` | `50` | Upload limit in MB. Also change `maxUploadSize` in `.streamlit/config.toml` |
| `CHUNK_SIZE` | `1000` | Maximum chunk length in characters, at least 100 |
| `CHUNK_OVERLAP` | `200` | Characters shared by neighbouring chunks, at most half of `CHUNK_SIZE` |
| **`[database]`** | | |
| `EMBEDDING_MODEL` | `all-MiniLM-L6-v2` | Sentence Transformers model. After a change, stored documents are re-embedded at startup |
| `SIMILARITY_THRESHOLD` | `0.1` | Minimum cosine similarity. Raise it to drop weak matches |
| `TOP_K` | `5` | Chunks given to the model |
| **`[ai]`** | | |
| `TEMPERATURE` | `0.2` | From 0 (most predictable) to 2 |
| `MAX_TOKENS` | `1000` | Maximum answer length |
| `NUM_CTX` | `4096` | Context window requested from Ollama. Uses more memory when raised |
| **`[security]`** | | |
| `ALLOWED_HOSTS` | `["localhost", "127.0.0.1"]` | Accepted `Host` headers |
| `CORS_ORIGINS` | `[]` | Web origins allowed to call the API from a browser. The Streamlit frontend does not need this |
| **`[logging]`** | | |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `LOG_FILE` | `logs/app.log` | Rotated at 10 MB, keeping five old files |

`CHUNK_SIZE` and `CHUNK_OVERLAP` apply to new uploads. Delete and upload a document again to re-chunk it.

`NUM_CTX` must hold the excerpts, the question and the answer. As a rough guide for English, a token is four characters: 5 chunks of 1000 characters are about 1250 tokens, plus `MAX_TOKENS`. Raise `NUM_CTX` when you raise `TOP_K` or `CHUNK_SIZE`.

`all-MiniLM-L6-v2` ignores text beyond 256 tokens per chunk. With a larger `CHUNK_SIZE`, the end of each chunk is not searchable unless you also choose a model with a longer input.

## Variables outside `config.toml`

| Variable | Read by | Purpose |
|---|---|---|
| `BACKEND_URL` | Frontend | Backend address. Default: `http://127.0.0.1:` and `FLASK_PORT` |
| `HF_HUB_OFFLINE` | Hugging Face library | `1` prevents update checks once the embedding model is downloaded |

The frontend's address, port, upload limit and telemetry are set in `.streamlit/config.toml`.
