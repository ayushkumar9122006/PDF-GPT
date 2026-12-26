import re
import zlib
from pathlib import Path

import numpy as np
import pymupdf
import pytest

from pdf_gpt.api import create_app
from pdf_gpt.config import Settings
from pdf_gpt.llm_handler import LLMHandler
from pdf_gpt.vector_store import VectorStore


class FakeEncoder:
    """Deterministic bag-of-words embeddings: shared words mean similar vectors."""

    dimension = 512

    def __init__(self):
        self.encoded: list[str] = []

    def encode(self, texts, normalize_embeddings, show_progress_bar):
        assert normalize_embeddings
        self.encoded.extend(texts)
        vectors = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for row, text in zip(vectors, texts, strict=True):
            for word in re.findall(r"\w+", text.lower()):
                row[zlib.crc32(word.encode()) % self.dimension] += 1
        return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


class FakeLLM(LLMHandler):
    """Records what it was asked instead of calling Ollama."""

    def __init__(self):
        super().__init__()
        self.calls = []

    def generate_answer(self, question, excerpts):
        self.calls.append((question, excerpts))
        return "An answer."


@pytest.fixture
def make_pdf(tmp_path):
    def make(pages: list[str], name: str = "sample.pdf", **save_options) -> Path:
        path = tmp_path / name
        with pymupdf.open() as document:
            for text in pages:
                page = document.new_page()
                page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=11)
            document.save(path, **save_options)
        return path

    return make


@pytest.fixture
def encoder():
    return FakeEncoder()


@pytest.fixture
def settings(tmp_path):
    return Settings(
        upload_folder=str(tmp_path / "uploads"),
        vector_db_path=str(tmp_path / "vector_db"),
        log_file=str(tmp_path / "logs" / "app.log"),
        max_file_size=1,
    )


@pytest.fixture
def llm():
    return FakeLLM()


@pytest.fixture
def store(settings, encoder):
    return VectorStore(settings.vector_db_path, encoder)


@pytest.fixture
def client(settings, store, llm):
    return create_app(settings, store, llm).test_client()
