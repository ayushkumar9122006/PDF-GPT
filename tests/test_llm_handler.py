from unittest.mock import Mock

import pytest
import requests

from pdf_gpt.llm_handler import LLMError, LLMHandler
from pdf_gpt.vector_store import SearchResult

EXCERPTS = [SearchResult("The fee is 40 euros.", 2, 0.8), SearchResult("Pay by May.", 3)]


def reply(status=200, body=None):
    response = Mock(status_code=status, ok=status < 400, text="details")
    response.json.return_value = body
    response.raise_for_status.side_effect = None if status < 400 else requests.HTTPError()
    return response


@pytest.fixture
def post(monkeypatch):
    mock = Mock(return_value=reply(body={"response": " 40 euros (page 2). "}))
    monkeypatch.setattr(requests, "post", mock)
    return mock


def test_answer_is_requested_with_context_and_settings(post):
    llm = LLMHandler("http://h", "m", timeout=7, temperature=0.1, max_tokens=50, num_ctx=2048)
    assert llm.generate_answer("How much?", EXCERPTS) == "40 euros (page 2)."
    assert post.call_args.args == ("http://h/api/generate",)
    assert post.call_args.kwargs["timeout"] == 7
    payload = post.call_args.kwargs["json"]
    assert payload["options"] == {"temperature": 0.1, "num_predict": 50, "num_ctx": 2048}
    assert "Use only facts stated in the excerpts" in payload["system"]
    assert "[Excerpt 1, page 2]\nThe fee is 40 euros." in payload["prompt"]
    assert "[Excerpt 2, page 3]\nPay by May." in payload["prompt"]
    assert "QUESTION: How much?" in payload["prompt"]


@pytest.mark.parametrize(
    ("outcome", "status", "message"),
    [
        (requests.ConnectionError(), 503, "ollama serve"),
        (requests.ReadTimeout(), 504, "OLLAMA_TIMEOUT"),
        (reply(404), 503, "ollama pull llama3"),
        (reply(500), 502, "backend log"),
        (reply(200, {"unexpected": 1}), 502, "unexpected response"),
        (reply(200, {"response": "  "}), 502, "empty answer"),
    ],
)
def test_failures_become_llm_errors(post, outcome, status, message):
    post.side_effect = [outcome]
    with pytest.raises(LLMError, match=message) as caught:
        LLMHandler().generate_answer("?", EXCERPTS)
    assert caught.value.status_code == status


@pytest.mark.parametrize(
    ("model", "installed", "ready"),
    [
        ("llama3", ["llama3:latest"], True),
        ("llama3:8b", ["llama3:8b"], True),
        ("llama3", ["llama3:8b"], False),
        ("llama3", [], False),
    ],
)
def test_status_checks_the_model_without_downloading_it(post, monkeypatch, model, installed, ready):
    tags = {"models": [{"name": name} for name in installed]}
    monkeypatch.setattr(requests, "get", Mock(return_value=reply(body=tags)))
    assert LLMHandler(model=model).check_status()[0] is ready
    post.assert_not_called()


def test_status_when_ollama_is_down(monkeypatch):
    monkeypatch.setattr(requests, "get", Mock(side_effect=requests.ConnectionError()))
    ready, message = LLMHandler().check_status()
    assert not ready
    assert "ollama serve" in message
