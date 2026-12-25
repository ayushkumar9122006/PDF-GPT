"""Persistent document store with FAISS semantic search.

All documents share one inner-product index over normalised vectors, so scores
are cosine similarities. Vectors carry explicit chunk ids, which lets a search
be limited to one document and lets deletion remove the vectors themselves.

``metadata.json`` is the source of truth. ``index.faiss`` can always be rebuilt
from the chunk texts in it, and is whenever the two disagree.
"""

import json
import logging
import math
import os
import re
import threading
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import faiss
import numpy as np

from pdf_gpt.pdf_processor import Chunk

logger = logging.getLogger(__name__)

FORMAT_VERSION = 1


class VectorStoreError(RuntimeError):
    """The stored data cannot be read."""


@dataclass(frozen=True)
class SearchResult:
    text: str
    page: int
    score: float | None = None  # None when chunks were not selected by ranking


def load_encoder(model_name: str) -> Any | None:
    """Load the embedding model, or return None so keyword search is used."""
    try:
        # Imported here because it pulls in PyTorch, which takes seconds.
        from sentence_transformers import SentenceTransformer

        encoder = SentenceTransformer(model_name)
    except Exception:  # missing package, no network on first run, bad name, ...
        logger.exception(
            "Embedding model %r could not be loaded: FALLING BACK TO KEYWORD SEARCH", model_name
        )
        return None
    logger.info("Loaded embedding model %s", model_name)
    return encoder


class VectorStore:
    """Stores documents and finds the chunks relevant to a question."""

    def __init__(
        self,
        db_path: str,
        encoder: Any | None,
        model_name: str = "all-MiniLM-L6-v2",
        similarity_threshold: float = 0.1,
    ):
        self.encoder = encoder
        self.model_name = model_name
        self.similarity_threshold = similarity_threshold
        self._dir = Path(db_path)
        self._metadata_path = self._dir / "metadata.json"
        self._index_path = self._dir / "index.faiss"
        self._lock = threading.RLock()  # Flask serves requests from several threads

        self._documents: dict[str, dict[str, Any]] = {}
        self._chunks: dict[int, Chunk] = {}
        self._next_chunk_id = 0
        self._index: faiss.Index | None = None
        self._index_model: str | None = None  # model that produced the saved index

        self._dir.mkdir(parents=True, exist_ok=True)
        self._load()

    @property
    def search_mode(self) -> str:
        return "semantic" if self.encoder is not None else "keyword"

    # --- Documents -----------------------------------------------------------

    def add_document(self, document_id: str, chunks: list[Chunk], **info: Any) -> dict[str, Any]:
        """Embed, index and save a document. Nothing is kept if any step fails."""
        if not chunks:
            raise ValueError("a document needs at least one chunk")
        vectors = self._encode([chunk.text for chunk in chunks]) if self.encoder else None

        with self._lock:
            if document_id in self._documents:
                raise ValueError(f"document {document_id} already exists")
            ids = list(range(self._next_chunk_id, self._next_chunk_id + len(chunks)))
            document = {"id": document_id, **info, "chunk_count": len(chunks), "chunk_ids": ids}
            try:
                self._next_chunk_id += len(chunks)
                self._chunks.update(zip(ids, chunks, strict=True))
                self._documents[document_id] = document
                if vectors is not None:
                    self._index.add_with_ids(vectors, np.array(ids, dtype=np.int64))
                self._save()
            except Exception:
                self._forget(document_id)
                raise
        return _public(document)

    def delete_document(self, document_id: str) -> bool:
        """Remove a document, its chunks and its vectors."""
        with self._lock:
            if document_id not in self._documents:
                return False
            self._forget(document_id)
            self._save()
        return True

    def get_document(self, document_id: str) -> dict[str, Any] | None:
        with self._lock:
            document = self._documents.get(document_id)
            return _public(document) if document else None

    def list_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            return [_public(document) for document in self._documents.values()]

    def _forget(self, document_id: str) -> None:
        ids = self._documents.pop(document_id, {}).get("chunk_ids", [])
        for chunk_id in ids:
            self._chunks.pop(chunk_id, None)
        if self._index is not None and ids:
            self._index.remove_ids(np.array(ids, dtype=np.int64))

    # --- Search --------------------------------------------------------------

    def search(
        self, document_id: str, query: str, top_k: int = 5, page: int | None = None
    ) -> list[SearchResult]:
        """Return up to ``top_k`` relevant chunks of one document, best first.

        With ``page``, only chunks of that page are considered,
        the similarity threshold does not apply, and the result is in reading order.
        """
        query_vector = self._encode([query]) if self.encoder else None

        with self._lock:
            if document_id not in self._documents:
                return []
            ids = self._documents[document_id]["chunk_ids"]
            if page is not None:
                ids = [i for i in ids if self._chunks[i].page == page]
                if len(ids) <= top_k:
                    return [self._result(i) for i in ids]

            if query_vector is not None:
                ranked = self._rank_by_similarity(ids, query_vector, top_k)
                threshold = self.similarity_threshold
            else:
                ranked = self._rank_by_keywords(ids, query, top_k)
                threshold = 0.0

            if page is not None:
                return [self._result(i, score) for i, score in sorted(ranked)]
            return [self._result(i, score) for i, score in ranked if score > threshold]

    def first_chunks(self, document_id: str, count: int) -> list[SearchResult]:
        """Return the opening chunks, for questions that match nothing in particular."""
        with self._lock:
            document = self._documents.get(document_id, {})
            return [self._result(i) for i in document.get("chunk_ids", [])[:count]]

    def _result(self, chunk_id: int, score: float | None = None) -> SearchResult:
        chunk = self._chunks[chunk_id]
        return SearchResult(chunk.text, chunk.page, score)

    def _rank_by_similarity(
        self, ids: list[int], query_vector: np.ndarray, top_k: int
    ) -> list[tuple[int, float]]:
        selector = faiss.IDSelectorBatch(np.array(ids, dtype=np.int64))
        scores, found = self._index.search(
            query_vector, min(top_k, len(ids)), params=faiss.SearchParameters(sel=selector)
        )
        pairs = zip(found[0].tolist(), scores[0].tolist(), strict=True)
        return [(chunk_id, score) for chunk_id, score in pairs if chunk_id != -1]

    def _rank_by_keywords(self, ids: list[int], query: str, top_k: int) -> list[tuple[int, float]]:
        """Score chunks by the share of query words they contain.

        Words are weighted by rarity, so that "the" counts for almost nothing.
        """
        words = {i: _words(self._chunks[i].text) for i in ids}
        frequency = Counter(word for chunk_words in words.values() for word in chunk_words)
        weights = {
            word: math.log(1 + len(ids) / frequency[word])
            for word in _words(query) & set(frequency)
        }
        total = sum(weights.values()) or 1.0
        scores = [
            (i, sum(weight for word, weight in weights.items() if word in words[i]) / total)
            for i in ids
        ]
        return sorted(scores, key=lambda pair: (-pair[1], pair[0]))[:top_k]

    # --- Embeddings ----------------------------------------------------------

    def _encode(self, texts: list[str]) -> np.ndarray:
        vectors = self.encoder.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vectors, dtype=np.float32)

    def _rebuild_index(self) -> None:
        dimension = self._encode(["dimension probe"]).shape[1]
        self._index = faiss.IndexIDMap2(faiss.IndexFlatIP(dimension))
        self._index_model = self.model_name
        if self._chunks:
            logger.info("Re-embedding %d stored chunks", len(self._chunks))
            vectors = self._encode([chunk.text for chunk in self._chunks.values()])
            self._index.add_with_ids(vectors, np.array(list(self._chunks), dtype=np.int64))

    # --- Persistence ---------------------------------------------------------

    def _save(self) -> None:
        """Write both files, each atomically. A crash in between is repaired on load."""
        if self._index is not None:
            temporary = self._index_path.with_suffix(".tmp")
            faiss.write_index(self._index, str(temporary))
            os.replace(temporary, self._index_path)

        data = {
            "version": FORMAT_VERSION,
            "embedding_model": self._index_model,
            "next_chunk_id": self._next_chunk_id,
            "documents": self._documents,
            "chunks": {chunk_id: asdict(chunk) for chunk_id, chunk in self._chunks.items()},
        }
        temporary = self._metadata_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, self._metadata_path)

    def _load(self) -> None:
        if self._metadata_path.exists():
            self._load_metadata()
        elif (self._dir / "metadata.pkl").exists():
            logger.warning(
                "%s holds data from PDF-GPT 1.0, which is not read. "
                "The files were left in place; upload the PDFs again.",
                self._dir,
            )

        if self.encoder is None:
            return  # keyword mode: the index on disk is checked again next time
        self._index = self._load_index()
        if self._index is None:
            self._rebuild_index()
            if self._chunks:
                self._save()

    def _load_metadata(self) -> None:
        try:
            data = json.loads(self._metadata_path.read_text(encoding="utf-8"))
            if data["version"] != FORMAT_VERSION:
                raise ValueError(f"unsupported version {data['version']}")
            self._documents = data["documents"]
            self._chunks = {int(i): Chunk(**chunk) for i, chunk in data["chunks"].items()}
            self._next_chunk_id = data["next_chunk_id"]
            self._index_model = data["embedding_model"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            # Starting empty would overwrite the file on the next upload.
            raise VectorStoreError(
                f"Cannot read {self._metadata_path}: {error}. Restore it from a backup, "
                f"or move {self._dir} away to start with an empty store."
            ) from error
        logger.info("Loaded %d documents, %d chunks", len(self._documents), len(self._chunks))

    def _load_index(self) -> faiss.Index | None:
        """Return the saved index if it matches the metadata and the model."""
        if not self._index_path.exists() or self._index_model != self.model_name:
            return None
        try:
            index = faiss.read_index(str(self._index_path))
            ids = set(faiss.vector_to_array(index.id_map).tolist())
        except (RuntimeError, AttributeError) as error:
            logger.warning("Rebuilding unreadable FAISS index: %s", error)
            return None
        if ids != set(self._chunks):
            logger.warning("Rebuilding FAISS index: it does not match the stored chunks")
            return None
        return index


def _public(document: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in document.items() if key != "chunk_ids"}


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))
