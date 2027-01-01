# PDF-GPT

**Ask questions about your PDFs and get answers with page references, from a language model running on your own machine.**

[![CI](https://github.com/ayushkumar9122006/PDF-GPT/actions/workflows/ci.yml/badge.svg)](https://github.com/ayushkumar9122006/PDF-GPT/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![Flask](https://img.shields.io/badge/backend-Flask-black)
![Streamlit](https://img.shields.io/badge/frontend-Streamlit-red)
![FAISS](https://img.shields.io/badge/vector%20search-FAISS-blue)
![Ollama](https://img.shields.io/badge/LLM-Ollama-lightgrey)

[Features](#key-features) · [Walkthrough](#walkthrough) · [Architecture](#system-architecture) · [Workflow](#rag-workflow) · [Installation](#installation-and-setup) · [Usage](#usage-guide) · [API](#api-documentation) · [Testing](#testing) · [Limitations](#limitations) · [Contributing](#contributing) · [Author](#author)

## Overview

PDF-GPT is a retrieval-augmented generation (RAG) application. It indexes the text of a PDF, finds the passages that relate to a question, and gives only those passages to a local model to answer from.

A long document does not fit in the context window of a small local model, and a model asked without the document can only answer from its training data. Retrieval addresses both: the model sees a few relevant excerpts, each labelled with its page, and every answer is shown with the text it was based on so you can check it.

Because matching uses embeddings, a question does not have to use the document's words. In the screenshot below, "How much would I pay to join for a year?" finds "Annual membership is priced at 45 euros".

![A question answered with a page reference and its source passage](docs/images/chat.png)

## Key Features

**Document processing**
- Text extraction with PyMuPDF, falling back to pdfplumber when little text is found
- Sentence-aware chunking with overlap, where every chunk belongs to exactly one page
- Clear errors for scanned, damaged and password-protected files

**Retrieval-augmented generation**
- Semantic search with Sentence Transformers and FAISS, limited to the open document
- Page questions such as "Explain page 12" read that page directly
- Keyword search as a fallback if the embedding model cannot be loaded

**AI integration**
- Works with the text models you have installed in Ollama
- Prompt that asks for answers from the excerpts only, page citations, and an explicit statement when the answer is not there

**User interface**
- Upload, open and delete documents, with a separate conversation for each
- Source passages with page numbers and similarity scores under each answer
- Status of the backend, search mode and model on the start page

**Storage and privacy**
- Documents and indexes persist on disk and are available after a restart
- Documents, questions and answers stay on your machine in the default configuration. See [Privacy](#privacy) for the network connections that are made

## Walkthrough

| | |
|---|---|
| **1. Start.** The start page shows whether the backend, semantic search and the model are ready.<br><br>![Start page with system status](docs/images/start-page.png) | **2. Upload.** Choose a PDF and click **Process PDF** to extract and index its text.<br><br>![A chosen PDF, ready to process](docs/images/upload.png) |
| **3. Ask.** The question does not need the document's words. **Sources** shows the passage and its page.<br><br>![Answer with its source passage](docs/images/chat.png) | **4. Ask about a page.** Naming a page restricts the question to it.<br><br>![Explanation of page 3](docs/images/page-question.png) |
| **5. Ask something else.** If the document does not contain the answer, the model is told to say so.<br><br>![The model states that the information is missing](docs/images/not-in-document.png) | **6. Manage.** Documents stay available until you delete them.<br><br>![Confirmation before a document is deleted](docs/images/delete.png) |

The screenshots were taken from the running application with `llama3` and a sample document.

## System Architecture

```mermaid
flowchart LR
    Browser <--> UI["Streamlit frontend<br/>app_front.py"]
    UI <-->|HTTP / JSON| API["Flask backend<br/>pdf_gpt/api.py"]
    API --> PDF["PDF processor<br/>PyMuPDF, pdfplumber"]
    API --> Store["Vector store<br/>Sentence Transformers, FAISS"]
    API --> LLM["LLM handler"]
    LLM <-->|HTTP| Ollama
    Store <--> Disk[("data/vector_db")]
    API --> Uploads[("data/uploads")]
```

The frontend only talks to the backend's REST API, so the API can be used without it. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) covers data flow, persistence and error handling.

## RAG Workflow

A PDF is indexed once. Every question then runs through the answering half of the diagram.

```mermaid
flowchart TD
    subgraph Indexing
        A[PDF upload and validation] --> B[Text extraction per page]
        B --> C[Cleaning]
        C --> D[Chunking within each page]
        D --> E[Embedding]
        E --> F[(FAISS index + metadata)]
    end
    subgraph Answering
        Q[Question] --> P{Names a page?}
        P -->|no| R[Query embedding] --> S[Similarity search]
        P -->|yes| T[Chunks of that page]
        F --> S
        F --> T
        S --> U[Prompt with page-labelled excerpts]
        T --> U
        U --> V[Ollama] --> W[Answer + sources]
    end
```

| Stage | What happens |
|---|---|
| Ingestion | The upload is checked for extension, PDF signature and size, then stored under a generated name |
| Extraction | Text is read page by page. A file without text is rejected with a hint to run OCR |
| Chunking | Sentences are grouped into chunks of up to 1000 characters that share up to 200 |
| Embedding | Chunks are encoded in batches by `all-MiniLM-L6-v2` into normalised 384-dimensional vectors |
| Indexing | Vectors go into an exact inner-product FAISS index, keyed by chunk id |
| Retrieval | The 5 most similar chunks of the document above a cosine similarity of 0.1 are selected |
| Context | Excerpts are labelled with their page. If none qualifies, the first 3 chunks are used and the interface says so |
| Generation | Ollama answers under instructions to use only the excerpts and cite pages |

## Technology Stack

| Component | Technology | Purpose |
|---|---|---|
| Frontend | Streamlit | Web interface |
| Backend | Flask | REST API |
| PDF processing | PyMuPDF, pdfplumber | Text and table extraction |
| Embeddings | Sentence Transformers (`all-MiniLM-L6-v2`) | Semantic representation of text |
| Vector search | FAISS (CPU) | Similarity search |
| LLM | Ollama | Answer generation |
| Quality | pytest, Ruff, GitHub Actions | Tests, linting and formatting |

## Repository Structure

```text
PDF-GPT/
├── app_back.py              Starts the backend
├── app_front.py             Streamlit interface
├── config.toml              Settings
├── pdf_gpt/
│   ├── api.py               Endpoints, validation, error responses
│   ├── chat_utils.py        API client used by the frontend
│   ├── config.py            Loads and validates settings
│   ├── llm_handler.py       Prompt and Ollama client
│   ├── pdf_processor.py     Extraction, cleaning, chunking
│   └── vector_store.py      Embeddings, FAISS index, persistence
├── tests/                   Unit, API, interface and integration tests
├── docs/                    Architecture, API, configuration, development
├── data/                    Uploads and index (created at runtime, not in Git)
├── logs/                    Backend log (not in Git)
├── .streamlit/config.toml   Streamlit address, upload limit, telemetry off
├── .env.example             Template for local overrides
├── LICENSE                  MIT License
└── .github/workflows/ci.yml Lint and test workflow
```

## Prerequisites

- Python 3.11 or newer (tested on 3.11, 3.12 and 3.13)
- [Ollama](https://ollama.com/download) and one installed model
- Internet access for the first run, to download the embedding model (about 90 MB)
- Enough free memory for the model you choose. `llama3` is a download of about 4.7 GB

## Installation and Setup

**1. Get the code**

```bash
git clone https://github.com/ayushkumar9122006/PDF-GPT.git
cd PDF-GPT
```

**2. Create and activate a virtual environment**

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
```

**3. Install the dependencies**

```bash
pip install -r requirements.txt
```

On Linux, PyTorch comes with several gigabytes of GPU libraries by default. To avoid them, run this first:

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
```

**4. Install Ollama and a model**

Install [Ollama](https://ollama.com/download), make sure it is running (`ollama serve`, unless the desktop app already runs it), then:

```bash
ollama pull llama3
```

To use another model, pull it and set `OLLAMA_MODEL` in `config.toml`, for example to `qwen2.5:3b`.

**5. Start the backend**

```bash
python app_back.py
```

**6. Start the frontend in a second terminal**, with the virtual environment activated

```bash
streamlit run app_front.py
```

**7. Open <http://127.0.0.1:8501>.** The start page shows whether the backend and the model are ready.

### Notes for macOS

- macOS often uses port 5000 for AirPlay Receiver. Choose another port for the backend by creating a `.env` file, which the frontend reads too:

  ```bash
  echo "FLASK_PORT=5001" >> .env
  ```

- Recent PyTorch releases support only Macs with Apple silicon, so the dependencies may not install on Intel Macs.

## Configuration

Settings are in [`config.toml`](config.toml). Each can be overridden by an environment variable of the same name, or in a `.env` file (see [`.env.example`](.env.example)). Invalid values stop the backend with an explanation.

| Setting | Default | Meaning |
|---|---|---|
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama address |
| `OLLAMA_MODEL` | `llama3` | Model that writes the answers |
| `OLLAMA_TIMEOUT` | `120` | Seconds to wait for an answer |
| `FLASK_HOST`, `FLASK_PORT` | `127.0.0.1`, `5000` | Backend address |
| `CHUNK_SIZE`, `CHUNK_OVERLAP` | `1000`, `200` | Chunking, in characters |
| `TOP_K` | `5` | Chunks given to the model |
| `SIMILARITY_THRESHOLD` | `0.1` | Minimum similarity for a match |
| `TEMPERATURE` | `0.2` | Randomness of answers |

For example:

```toml
[server]
OLLAMA_MODEL = "qwen2.5:3b"
OLLAMA_TIMEOUT = 300
```

The complete list is in [docs/CONFIGURATION.md](docs/CONFIGURATION.md).

## Usage Guide

1. **Upload.** Choose a PDF in the sidebar and click **Process PDF**. The document opens when it has been indexed.
2. **Ask.** Specific questions work best. Mention a page ("What does page 7 say?") to restrict the question to it.
3. **Check.** Open **Sources** under an answer to see the passages the model was given. Models make mistakes, and small ones make more.
4. **Manage.** Processed documents are listed in the sidebar. Click one to reopen it, or the bin to delete the stored PDF and its index.

Each question is answered on its own: the model does not see earlier messages, so write "What does the *warranty* cover?" rather than "What does *it* cover?".

## API Documentation

| Method | Route | Purpose |
|---|---|---|
| `GET` | `/health` | Backend status and search mode |
| `GET` | `/ollama-status` | Whether the configured model is available |
| `POST` | `/upload` | Upload and index a PDF |
| `POST` | `/chat` | Ask a question |
| `POST` | `/chat/page` | Ask about one page |
| `GET` | `/documents` | List documents |
| `DELETE` | `/documents/<id>` | Delete a document |
| `GET` | `/documents/<id>/debug` | Inspect the first chunks of a document |

```bash
curl -F "file=@report.pdf" http://127.0.0.1:5000/upload
```

```bash
curl http://127.0.0.1:5000/chat \
  -H "Content-Type: application/json" \
  -d '{"document_id": "<id from the upload>", "question": "What are the main findings?"}'
```

Requests, responses and errors are described in [docs/API.md](docs/API.md).

## Testing

```bash
pip install -r requirements-dev.txt
pytest
```

The default suite needs neither Ollama nor the embedding model. It covers configuration, extraction, chunking, the FAISS store and its recovery, prompt construction, Ollama failures, every endpoint and the Streamlit interface. Add `--cov` to measure coverage of `pdf_gpt/`.

One end-to-end test uses the real embedding model and a running Ollama:

```bash
pytest -m integration
```

### What has been checked

These are functional checks on a 4-core Linux machine without a GPU, not benchmarks:

- **Models.** The integration test passes with `llama3` (8B) and `qwen2.5:3b`. On 16 questions about a three-page sample document, six of which the document does not answer, `llama3` got all 16 right and `qwen2.5:3b` got 15.
- **Large files.** A generated 1000-page PDF (3000 chunks) was indexed in about 25 seconds. Retrieving the one page that held the answer took under 0.1 seconds, before the model starts writing.

Windows, macOS and GPU acceleration have not been tested.

## Troubleshooting

| Problem | Solution |
|---|---|
| "Cannot connect to Ollama" | Start it with `ollama serve`, and check `OLLAMA_HOST` |
| "Model ... is not installed" | Run the `ollama pull` command from the message. The tag matters: `llama3` means `llama3:latest` |
| "The model did not answer within ..." | Raise `OLLAMA_TIMEOUT` or use a smaller model. The first question is slowest, as Ollama loads the model |
| "Cannot connect to the backend" | Start `python app_back.py` and wait until it prints its address |
| "No text found in this PDF" | The file is probably a scan. Run OCR first, for example with [OCRmyPDF](https://github.com/ocrmypdf/OCRmyPDF) |
| "Only keyword search is available" | The embedding model could not be downloaded or loaded. Check your connection and `logs/app.log`, then restart the backend. Documents are embedded on the next successful start |
| `ModuleNotFoundError` | Activate the virtual environment and run `pip install -r requirements.txt` |
| "Cannot read ... metadata.json" | The document store is damaged. Restore it, or move `data/vector_db` away and upload the PDFs again. A damaged FAISS index alone is rebuilt automatically |
| Port 5000 or 8501 is in use | Set `FLASK_PORT` in `config.toml`, or `port` in `.streamlit/config.toml`. On macOS, AirPlay Receiver uses port 5000 |
| Out of memory | Use a smaller Ollama model, or reduce `NUM_CTX` together with `TOP_K` and `MAX_TOKENS` |
| Host rejected (HTTP 400) | Add the host name you use to `ALLOWED_HOSTS` |

## Privacy

PDF text, questions and answers are sent only to the Ollama server in `OLLAMA_HOST`, which is your own machine by default. They leave it if you point that setting at another machine or choose a cloud-hosted model in Ollama.

The backend contacts Hugging Face to download the embedding model and to check for updates on later starts; it sends no document data. Set `HF_HUB_OFFLINE=1` after the first run to prevent this. Streamlit's usage statistics are switched off in `.streamlit/config.toml`.

Uploaded PDFs, their text and the index are stored **unencrypted** in `data/` until you delete them. There is no user authentication, so keep both servers on the loopback interface. See [SECURITY.md](SECURITY.md).

## Limitations

- **No OCR.** Scanned pages contain no text to extract. In a partly scanned file, those pages are skipped.
- **Answers can be wrong.** The prompt and the sources make mistakes less likely and easier to spot, but do not rule them out. In our checks a 0.5B model invented answers under the same prompt that a 3B model followed, so avoid very small models.
- **One document at a time.** Questions cannot span several PDFs.
- **Whole-document requests are approximate.** A summary is based on a few chunks, not on the entire file.
- **No conversation memory.** Conversations are also lost when the browser session ends.
- **English works best.** The default embedding model is trained mainly on English and reads about 256 tokens per chunk.
- **Page numbers count from the start of the file** and can differ from the printed ones. A sentence that crosses a page break is split.
- **Built for one user.** It runs on Flask's development server and processes uploads within the request.

## Roadmap

Ideas, none of them implemented:

- Streaming answers
- Follow-up questions that use the conversation
- Questions across several documents
- Optional OCR for scanned pages
- A retrieval evaluation set, to tune chunking and the similarity threshold with data
- Container setup

## Contributing

Bug reports and pull requests are welcome.

1. Fork the repository and create a branch, such as `fix/page-detection`.
2. Install the development tools with `pip install -r requirements-dev.txt`.
3. Make one focused change, with a test if it fixes a bug.
4. Run `ruff check .`, `ruff format .` and `pytest`. GitHub Actions runs the same checks on every pull request.
5. Open a pull request that explains what changed and why.

[CONTRIBUTING.md](CONTRIBUTING.md) has the full guidelines, and [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) explains the tests and debugging.

## Author

Created and maintained by **Ayush Kumar** ([@ayushkumar9122006](https://github.com/ayushkumar9122006)).

## License

PDF-GPT is released under the [MIT License](LICENSE). Its dependencies have their own licenses. In particular, PyMuPDF is available under the AGPL or a commercial license, which matters if you distribute an application that includes it or offer one over a network.

## Acknowledgements

Built with [Ollama](https://ollama.com/), [Sentence Transformers](https://www.sbert.net/), [FAISS](https://github.com/facebookresearch/faiss), [PyMuPDF](https://pymupdf.readthedocs.io/), [pdfplumber](https://github.com/jsvine/pdfplumber), [Flask](https://flask.palletsprojects.com/) and [Streamlit](https://streamlit.io/).
