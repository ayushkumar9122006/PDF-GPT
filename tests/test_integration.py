"""End-to-end check with the real embedding model and a running Ollama.

    pytest -m integration

Uses the model from config.toml or OLLAMA_MODEL. Asserts on retrieval and on
the pipeline completing, not on wording, which depends on the model.
"""

import io
from dataclasses import replace

import pytest

from pdf_gpt.api import create_app
from pdf_gpt.config import load_settings

pytestmark = pytest.mark.integration

PAGES = [
    "The observatory was founded in 1911 by Clara Lindqvist. " * 25,
    "Annual membership is priced at 45 euros for adults. " * 25,
    "The main telescope has a mirror 2.4 metres across. " * 25,
]


def test_upload_and_ask(settings, make_pdf):
    configured = load_settings()
    client = create_app(
        replace(
            settings,
            ollama_host=configured.ollama_host,
            ollama_model=configured.ollama_model,
            embedding_model=configured.embedding_model,
        )
    ).test_client()
    assert client.get("/health").json["search_mode"] == "semantic"
    status = client.get("/ollama-status").json
    assert status["status"] == "ready", status["message"]

    file = (io.BytesIO(make_pdf(PAGES).read_bytes()), "observatory.pdf")
    document_id = client.post("/upload", data={"file": file}).json["document_id"]

    # Shares no content word with the passage, so keyword search cannot find it.
    question = "How much would I pay to join for a year?"
    response = client.post("/chat", json={"document_id": document_id, "question": question})
    assert response.status_code == 200, response.json
    best = response.json["citations"][0]
    assert best["page"] == 2
    assert "45 euros" in best["text"]
    assert response.json["answer"]
