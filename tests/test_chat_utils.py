from unittest.mock import Mock

import pytest
import requests

from pdf_gpt.chat_utils import BackendClient, BackendError, disable_images, find_page_number


@pytest.mark.parametrize(
    ("question", "page"),
    [
        ("What is on page 25?", 25),
        ("Explain Page 5", 5),
        ("See p. 7", 7),
        ("pg 3 please", 3),
        ("List the top 5 findings", None),
        ("Explain step 3", None),
        ("What does the p53 gene do?", None),
        ("page 0", None),
        ("How many pages are there?", None),
    ],
)
def test_find_page_number(question, page):
    assert find_page_number(question) == page


@pytest.fixture
def send(monkeypatch):
    mock = Mock(return_value=Mock(ok=True, json=Mock(return_value={"answer": "a"})))
    monkeypatch.setattr(requests, "request", mock)
    return mock


def test_ask_chooses_the_endpoint(send):
    client = BackendClient("http://b/", chat_timeout=9)
    client.ask("d", "Who wrote it?")
    assert send.call_args.args == ("POST", "http://b/chat")
    assert send.call_args.kwargs["timeout"] == 9
    client.ask("d", "Explain page 4")
    assert send.call_args.args == ("POST", "http://b/chat/page")
    assert send.call_args.kwargs["json"]["page_number"] == 4


def test_backend_message_reaches_the_user(send):
    send.return_value = Mock(ok=False, json=Mock(return_value={"error": "Too large"}))
    with pytest.raises(BackendError, match="Too large"):
        BackendClient("http://b", 9).upload("a.pdf", b"")


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (requests.ConnectionError(), "app_back.py"),
        (requests.ReadTimeout(), "too long"),
        (requests.JSONDecodeError("bad", "", 0), "Unexpected response"),
    ],
)
def test_connection_problems_are_explained(send, error, message):
    send.side_effect = error
    with pytest.raises(BackendError, match=message):
        BackendClient("http://b", 9).health()


def test_images_in_answers_are_not_rendered():
    assert "![" not in disable_images("Hi ![x](http://evil.example/?q=secret)")
