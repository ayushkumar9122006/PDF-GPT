"""Flask REST API. Endpoints are documented in docs/API.md."""

import logging
import uuid
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from flask import Flask, Response, jsonify, request
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from pdf_gpt.config import Settings
from pdf_gpt.llm_handler import LLMError, LLMHandler
from pdf_gpt.pdf_processor import PDFProcessingError, PDFProcessor
from pdf_gpt.vector_store import SearchResult, VectorStore, load_encoder

logger = logging.getLogger(__name__)

MAX_QUESTION_LENGTH = 2000
EXCERPT_LENGTH = 300
FALLBACK_CHUNKS = 3
MULTIPART_OVERHEAD = 1024 * 1024


class RequestError(ValueError):
    """The request is not valid. The message is returned to the client."""


def create_app(
    settings: Settings, store: VectorStore | None = None, llm: LLMHandler | None = None
) -> Flask:
    """Build the application. Tests pass their own ``store`` and ``llm``."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = settings.max_file_bytes + MULTIPART_OVERHEAD
    # Rejecting unknown Host headers stops web pages from reaching this
    # unauthenticated API through DNS rebinding.
    app.config["TRUSTED_HOSTS"] = list(settings.allowed_hosts)
    if settings.cors_origins:
        CORS(app, origins=list(settings.cors_origins))

    processor = PDFProcessor(settings.chunk_size, settings.chunk_overlap)
    if llm is None:
        llm = LLMHandler(
            settings.ollama_host,
            settings.ollama_model,
            settings.ollama_timeout,
            settings.temperature,
            settings.max_tokens,
            settings.num_ctx,
        )
    if store is None:
        store = VectorStore(
            settings.vector_db_path,
            load_encoder(settings.embedding_model),
            settings.embedding_model,
            settings.similarity_threshold,
        )
    uploads = Path(settings.upload_folder)
    uploads.mkdir(parents=True, exist_ok=True)

    @app.get("/health")
    def health() -> Response:
        return jsonify(
            status="healthy",
            timestamp=_now(),
            documents_loaded=len(store.list_documents()),
            search_mode=store.search_mode,
        )

    @app.get("/ollama-status")
    def ollama_status() -> Response:
        ready, message = llm.check_status()
        return jsonify(status="ready" if ready else "not_ready", model=llm.model, message=message)

    @app.post("/upload")
    def upload() -> Response:
        file = request.files.get("file")
        if file is None:
            raise RequestError("No file provided")
        # Only for display: the client's name never becomes part of a path.
        filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        if not filename:
            raise RequestError("No file selected")
        if not filename.lower().endswith(".pdf"):
            raise RequestError("Only PDF files are allowed")
        if b"%PDF-" not in file.stream.read(1024):
            raise RequestError("This file is not a PDF")
        file.stream.seek(0)

        document_id = str(uuid.uuid4())
        path = uploads / f"{document_id}.pdf"
        try:
            file.save(path)
            if path.stat().st_size > settings.max_file_bytes:
                return _too_large()
            pages = processor.extract_pages(str(path))
            document = store.add_document(
                document_id,
                processor.create_chunks(pages),
                filename=filename,
                upload_time=_now(),
                pages_with_text=len(pages),
                text_length=sum(len(page.text) for page in pages),
            )
        finally:
            if store.get_document(document_id) is None:
                path.unlink(missing_ok=True)

        logger.info("Processed document %s", document_id)
        return jsonify(
            document_id=document_id,
            filename=filename,
            chunks=document["chunk_count"],
            status="processed",
        )

    @app.post("/chat")
    def chat() -> Response:
        document_id, question, _ = _read_question()
        if store.get_document(document_id) is None:
            return _not_found()

        results = store.search(document_id, question, settings.top_k)
        retrieval = store.search_mode
        if not results:
            # Requests such as "summarise this" resemble no particular chunk.
            results = store.first_chunks(document_id, FALLBACK_CHUNKS)
            retrieval = "fallback"
        return _answer(document_id, question, results, retrieval)

    @app.post("/chat/page")
    def chat_page() -> Response:
        document_id, question, page_number = _read_question()
        if store.get_document(document_id) is None:
            return _not_found()
        if page_number is None:
            raise RequestError("page_number is required")

        results = store.search(document_id, question, settings.top_k, page=page_number)
        if not results:
            return jsonify(
                answer=f"Page {page_number} does not exist or has no extractable text.",
                sources=[],
                citations=[],
                retrieval="page",
                document_id=document_id,
                page_number=page_number,
            )
        return _answer(document_id, question, results, "page", page_number=page_number)

    def _answer(
        document_id: str, question: str, results: list[SearchResult], retrieval: str, **extra: Any
    ) -> Response:
        logger.info("Answering from %d chunks (%s)", len(results), retrieval)
        answer = llm.generate_answer(question, results)
        citations = [
            {
                "text": result.text,
                "page": result.page,
                "score": None if result.score is None else round(result.score, 3),
            }
            for result in results
        ]
        return jsonify(
            answer=answer,
            sources=[_excerpt(result.text) for result in results],
            citations=citations,
            retrieval=retrieval,
            document_id=document_id,
            **extra,
        )

    @app.get("/documents")
    def list_documents() -> Response:
        documents = store.list_documents()
        return jsonify(documents=documents, count=len(documents))

    @app.delete("/documents/<document_id>")
    def delete_document(document_id: str) -> Response:
        if not store.delete_document(document_id):
            return _not_found()
        (uploads / f"{document_id}.pdf").unlink(missing_ok=True)
        return jsonify(message="Document deleted successfully")

    @app.get("/documents/<document_id>/debug")
    def debug_document(document_id: str) -> Response:
        document = store.get_document(document_id)
        if document is None:
            return _not_found()
        samples = store.first_chunks(document_id, FALLBACK_CHUNKS)
        return jsonify(
            document_info=document, sample_chunks=[_excerpt(sample.text) for sample in samples]
        )

    @app.errorhandler(RequestError)
    @app.errorhandler(PDFProcessingError)
    def bad_request(error: Exception) -> tuple[Response, int]:
        return jsonify(error=str(error)), 400

    @app.errorhandler(LLMError)
    def llm_failed(error: LLMError) -> tuple[Response, int]:
        return jsonify(error=str(error)), error.status_code

    @app.errorhandler(413)
    def too_large(_: HTTPException) -> tuple[Response, int]:
        return _too_large()

    @app.errorhandler(HTTPException)
    def http_error(error: HTTPException) -> tuple[Response, int]:
        return jsonify(error=error.description), error.code or 500

    @app.errorhandler(Exception)
    def unexpected_error(error: Exception) -> tuple[Response, int]:
        logger.error("Unhandled error in %s %s", request.method, request.path, exc_info=error)
        return jsonify(error="Internal server error"), 500

    def _too_large() -> tuple[Response, int]:
        return jsonify(error=f"File too large. Max size: {settings.max_file_size}MB"), 413

    return app


def _not_found() -> tuple[Response, int]:
    return jsonify(error="Document not found"), 404


def _read_question() -> tuple[str, str, int | None]:
    """Validate the JSON body shared by both chat endpoints."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise RequestError("A JSON object is required")
    document_id, question = data.get("document_id"), data.get("question")
    if not isinstance(document_id, str) or not isinstance(question, str) or not question.strip():
        raise RequestError("document_id and question are required")
    if len(question) > MAX_QUESTION_LENGTH:
        raise RequestError(f"The question is longer than {MAX_QUESTION_LENGTH} characters")
    page = data.get("page_number")
    if page is not None and (type(page) is not int or page < 1):
        raise RequestError("page_number must be a positive whole number")
    return document_id, question.strip(), page


def _excerpt(text: str) -> str:
    return text if len(text) <= EXCERPT_LENGTH else text[:EXCERPT_LENGTH].rstrip() + "..."


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def configure_logging(settings: Settings) -> None:
    """Log to the console and to a rotating file."""
    Path(settings.log_file).parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            RotatingFileHandler(
                settings.log_file, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
            ),
        ],
    )
