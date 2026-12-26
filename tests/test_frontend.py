"""Runs the Streamlit script in-process against a stubbed backend."""

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from pdf_gpt.chat_utils import BackendClient, BackendError
from pdf_gpt.config import PROJECT_ROOT

DOCUMENT = {"id": "d1", "filename": "guide.pdf"}


@pytest.fixture
def backend(monkeypatch):
    stubs = {
        "health": lambda self: {"search_mode": "semantic"},
        "ollama_status": lambda self: {"status": "ready", "message": "Model is ready."},
        "list_documents": lambda self: [DOCUMENT],
        "ask": lambda self, document_id, question: {
            "answer": "Forty euros.",
            "retrieval": "semantic",
            "citations": [{"text": "Tickets cost 40.", "page": 2, "score": 0.7}],
        },
    }
    for name, stub in stubs.items():
        monkeypatch.setattr(BackendClient, name, stub)
    st.cache_resource.clear()
    return monkeypatch


def run_app():
    return AppTest.from_file(str(PROJECT_ROOT / "app_front.py"), default_timeout=20).run()


def test_start_page_shows_status(backend):
    app = run_app()
    assert not app.exception
    assert [item.value for item in app.success] == [
        "Backend is running with semantic search.",
        "Model is ready.",
    ]


def test_backend_down(backend):
    def fail(self):
        raise BackendError("Cannot connect")

    backend.setattr(BackendClient, "health", fail)
    backend.setattr(BackendClient, "list_documents", fail)
    app = run_app()
    assert not app.exception
    assert {item.value for item in app.error} == {"Cannot connect"}


def test_open_document_and_ask(backend):
    app = run_app()
    app.button(key="open-d1").click().run()
    app.chat_input[0].set_value("What do tickets cost?").run()
    assert not app.exception
    assert [message.name for message in app.chat_message] == ["user", "assistant"]
    assert "Forty euros." in [item.value for item in app.markdown]
    assert "Page 2 · relevance 0.70" in [item.value for item in app.caption]


def test_failed_answer_is_shown_as_an_error(backend):
    def fail(self, document_id, question):
        raise BackendError("Cannot connect to Ollama")

    backend.setattr(BackendClient, "ask", fail)
    app = run_app()
    app.button(key="open-d1").click().run()
    app.chat_input[0].set_value("Hello?").run()
    assert not app.exception
    assert [item.value for item in app.error] == ["Cannot connect to Ollama"]


def test_delete_needs_confirmation(backend):
    deleted = []
    backend.setattr(BackendClient, "delete", lambda self, document_id: deleted.append(document_id))
    app = run_app()
    app.button(key="delete-d1").click().run()
    assert deleted == []
    app.button(key="confirm-delete").click().run()
    assert not app.exception
    assert deleted == ["d1"]
