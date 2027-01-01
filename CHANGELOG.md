# Changelog

## Unreleased

- Added a step-by-step walkthrough with screenshots, notes for macOS and an author section to the README.

## 1.1.0 (2026-12-26)

### Fixed

- Semantic search never ran. The pinned Sentence Transformers version failed to import with current `huggingface_hub` releases, and a matrix shape error made every semantic query fall back to keyword matching.
- Documents were unavailable after a restart, although their data was on disk.
- Deleting a document left its vectors in the FAISS index.
- Text cleaning removed characters such as `é`, `ü`, `£` and `°`.
- Scanned PDFs with several pages were accepted without any usable text, and very short PDFs were indexed with no content.
- Text without punctuation produced a single chunk of unlimited size.
- "Top 5" and "step 3" were treated as questions about pages 5 and 3, and page 5 also matched page 50.
- Settings for the API address, temperature, answer length, embedding model and similarity threshold had no effect, and environment variables did not override `config.toml`.
- Errors from Ollama were returned as answers, and the interface hid backend error messages.
- Rejected uploads stayed on disk, and some invalid requests returned status 500.

### Security

- The Flask debugger is off by default. Streamlit listens on the loopback interface only, and its telemetry is off.
- CORS is off by default (it allowed every website), and unknown `Host` headers are rejected.
- Uploads are stored under generated names. File signatures are checked.
- Metadata is stored as JSON instead of pickle.
- Questions are no longer written to the log, and stored file paths no longer appear in API responses.
- Markdown images in answers are not rendered.

### Added

- Page numbers for every source, `citations` and `retrieval` in chat responses, and `search_mode` in `/health`.
- Document list in the interface, with reopening and deletion.
- Validation of settings, `.env` support, and the settings `TOP_K`, `NUM_CTX`, `OLLAMA_TIMEOUT`, `FLASK_DEBUG` and `CORS_ORIGINS`.
- Automatic rebuild of a missing, damaged or outdated FAISS index.
- Tests, linting, a CI workflow and documentation.
- MIT License.

### Changed

- The code moved from `PDF-GPT-main/` to the repository root and into the `pdf_gpt` package. The start commands are the same.
- Python 3.11 or newer is required. Dependencies were updated.
- Ollama failures return status 502, 503 or 504, and files that are too large return 413 instead of 400.
- `/chat/page` requires `page_number`.
- Checking the Ollama status no longer downloads a missing model.
- The default temperature is 0.2 instead of 0.7, and the Ollama timeout 120 seconds instead of 60.

### Removed

- Settings that had no effect, including rate limiting, metrics, workers and `SECRET_KEY`.
- Unused dependencies: LangChain, ChromaDB, pandas, tiktoken, toml and the Ollama Python package.
- Unused functions for summaries, key points and study questions, which no endpoint called.
- README sections about features that did not exist, and incorrect repository links and badges.

### Upgrading from 1.0

Upload your PDFs again. Data from 1.0 is not read, but not deleted either: old files remain in `PDF-GPT-main/data/`.

## 1.0.0

First published version.
