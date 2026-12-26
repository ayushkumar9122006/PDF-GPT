import io
from dataclasses import replace
from pathlib import Path

import pytest

from pdf_gpt.api import create_app
from pdf_gpt.llm_handler import LLMError
from pdf_gpt.vector_store import VectorStore

PAGES = [
    "The museum opens at nine. " * 12,
    "Tickets cost forty euros. " * 12,
    "Parking is behind the station. " * 12,
]


def upload(client, content, name="guide.pdf"):
    return client.post("/upload", data={"file": (io.BytesIO(content), name)})


@pytest.fixture
def document_id(client, make_pdf):
    return upload(client, make_pdf(PAGES).read_bytes()).json["document_id"]


def stored_files(settings):
    return [path.name for path in Path(settings.upload_folder).iterdir()]


def test_health(client):
    body = client.get("/health").json
    assert body["status"] == "healthy"
    assert body["documents_loaded"] == 0
    assert body["search_mode"] == "semantic"


@pytest.mark.parametrize(("ready", "status"), [(True, "ready"), (False, "not_ready")])
def test_ollama_status(client, llm, monkeypatch, ready, status):
    monkeypatch.setattr(llm, "check_status", lambda: (ready, "why"))
    assert client.get("/ollama-status").json == {
        "status": status,
        "model": "llama3",
        "message": "why",
    }


def test_upload(client, settings, make_pdf):
    response = upload(client, make_pdf(PAGES).read_bytes())
    assert response.status_code == 200
    assert response.json["filename"] == "guide.pdf"
    assert response.json["status"] == "processed"
    assert response.json["chunks"] > 0
    assert stored_files(settings) == [f"{response.json['document_id']}.pdf"]


@pytest.mark.parametrize("name", ["../../evil.pdf", "..\\..\\evil.pdf", "/etc/evil.pdf"])
def test_client_file_name_is_never_used_as_a_path(client, settings, make_pdf, name):
    response = upload(client, make_pdf(PAGES).read_bytes(), name)
    assert response.json["filename"].endswith("evil.pdf")
    assert not set("/\\") & set(response.json["filename"])
    assert stored_files(settings) == [f"{response.json['document_id']}.pdf"]


@pytest.mark.parametrize(
    ("content", "name", "status", "message"),
    [
        (b"%PDF-1.7", "", 400, "No file"),
        (b"%PDF-1.7", "notes.txt", 400, "Only PDF"),
        (b"MZ executable", "fake.pdf", 400, "not a PDF"),
        (b"%PDF-1.7 broken", "broken.pdf", 400, "damaged"),
        (b"%PDF-" + b"x" * 1_100_000, "big.pdf", 413, "Max size: 1MB"),
        (b"%PDF-" + b"x" * 3_000_000, "bigger.pdf", 413, "Max size: 1MB"),
    ],
)
def test_bad_uploads_are_refused_and_leave_no_file(
    client, settings, content, name, status, message
):
    response = upload(client, content, name)
    assert response.status_code == status
    assert message in response.json["error"]
    assert stored_files(settings) == []


def test_upload_without_text_or_file(client, settings, make_pdf):
    response = upload(client, make_pdf([""] * 10).read_bytes())
    assert response.status_code == 400
    assert "OCR" in response.json["error"]
    assert stored_files(settings) == []
    assert client.post("/upload").status_code == 400


def test_upload_hides_internal_errors(client, settings, store, make_pdf, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("/secret/path")

    monkeypatch.setattr(store, "add_document", fail)
    response = upload(client, make_pdf(PAGES).read_bytes())
    assert response.status_code == 500
    assert response.json == {"error": "Internal server error"}
    assert stored_files(settings) == []


def test_chat_answers_from_relevant_text(client, llm, document_id):
    body = {"document_id": document_id, "question": "What do tickets cost?"}
    response = client.post("/chat", json=body)
    assert response.status_code == 200
    assert response.json["answer"] == "An answer."
    assert response.json["retrieval"] == "semantic"
    best = response.json["citations"][0]
    assert best["page"] == 2
    assert best["score"] > 0.1
    assert "forty euros" in best["text"]
    assert best["text"].startswith(response.json["sources"][0].removesuffix("..."))
    question, excerpts = llm.calls[0]
    assert question == "What do tickets cost?"
    assert "forty euros" in excerpts[0].text


def test_chat_falls_back_to_the_opening(client, document_id):
    body = {"document_id": document_id, "question": "Zusammenfassung?"}
    response = client.post("/chat", json=body).json
    assert response["retrieval"] == "fallback"
    assert response["citations"][0]["page"] == 1
    assert response["citations"][0]["score"] is None


def test_page_chat(client, llm, document_id):
    body = {"document_id": document_id, "question": "Explain page 3", "page_number": 3}
    response = client.post("/chat/page", json=body).json
    assert response["page_number"] == 3
    assert response["citations"]
    assert all(c["page"] == 3 for c in response["citations"])

    response = client.post("/chat/page", json={**body, "page_number": 30})
    assert response.status_code == 200
    assert "does not exist" in response.json["answer"]
    assert len(llm.calls) == 1


@pytest.mark.parametrize("path", ["/chat", "/chat/page"])
@pytest.mark.parametrize(
    "body",
    [None, [], {}, {"document_id": "x"}, {"document_id": "x", "question": "  "}]
    + [{"document_id": 1, "question": "?"}, {"document_id": "x", "question": "?" * 2001}]
    + [{"document_id": "x", "question": "?", "page_number": page} for page in ("3", 0, True)],
)
def test_invalid_questions(client, path, body):
    assert client.post(path, json=body).status_code == 400


def test_non_json_body(client):
    assert client.post("/chat", data="question").status_code == 400


def test_page_number_is_required_for_page_chat(client, document_id):
    body = {"document_id": document_id, "question": "?"}
    assert client.post("/chat/page", json=body).status_code == 400


def test_unknown_document(client):
    body = {"document_id": "missing", "question": "?", "page_number": 1}
    assert client.post("/chat", json=body).status_code == 404
    assert client.post("/chat/page", json=body).status_code == 404
    assert client.get("/documents/missing/debug").status_code == 404
    assert client.delete("/documents/missing").status_code == 404


def test_llm_failure_is_an_error_not_an_answer(client, llm, document_id, monkeypatch):
    def fail(question, excerpts):
        raise LLMError("Cannot connect to Ollama", 503)

    monkeypatch.setattr(llm, "generate_answer", fail)
    response = client.post("/chat", json={"document_id": document_id, "question": "tickets"})
    assert response.status_code == 503
    assert response.json == {"error": "Cannot connect to Ollama"}


def test_list_debug_and_delete(client, settings, document_id):
    listing = client.get("/documents").json
    assert listing["count"] == 1
    assert listing["documents"][0]["id"] == document_id
    assert listing["documents"][0]["pages_with_text"] == 3

    debug = client.get(f"/documents/{document_id}/debug").json
    assert debug["document_info"]["filename"] == "guide.pdf"
    assert "museum" in debug["sample_chunks"][0]

    assert client.delete(f"/documents/{document_id}").status_code == 200
    assert client.get("/documents").json["count"] == 0
    assert stored_files(settings) == []


def test_documents_survive_a_restart(settings, encoder, llm, document_id):
    store = VectorStore(settings.vector_db_path, encoder)
    client = create_app(settings, store, llm).test_client()
    response = client.post("/chat", json={"document_id": document_id, "question": "tickets"})
    assert response.status_code == 200


def test_unknown_host_header_is_rejected(client):
    assert client.get("/documents", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/documents", headers={"Host": "127.0.0.1:5000"}).status_code == 200


def test_cors_is_off_unless_configured(client, settings, store, llm):
    headers = {"Origin": "http://app.example"}
    allow = "Access-Control-Allow-Origin"
    assert allow not in client.get("/documents", headers=headers).headers

    configured = replace(settings, cors_origins=("http://app.example",))
    client = create_app(configured, store, llm).test_client()
    assert client.get("/documents", headers=headers).headers[allow] == "http://app.example"
    other = client.get("/documents", headers={"Origin": "http://evil.example"})
    assert allow not in other.headers


def test_errors_are_json(client):
    response = client.get("/nowhere")
    assert response.status_code == 404
    assert "error" in response.json
