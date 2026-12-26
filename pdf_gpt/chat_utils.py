"""Client for the backend API, used by the Streamlit frontend."""

import re
from typing import Any

import requests

UPLOAD_TIMEOUT = 900  # large files are embedded before the backend responds


class BackendError(RuntimeError):
    """The backend failed or is unreachable. The message is meant for the user."""


class BackendClient:
    def __init__(self, base_url: str, chat_timeout: int):
        self.base_url = base_url.rstrip("/")
        self.chat_timeout = chat_timeout

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health", timeout=3)

    def ollama_status(self) -> dict[str, Any]:
        return self._request("GET", "/ollama-status", timeout=5)

    def list_documents(self) -> list[dict[str, Any]]:
        return self._request("GET", "/documents", timeout=5)["documents"]

    def upload(self, filename: str, content: bytes) -> dict[str, Any]:
        files = {"file": (filename, content, "application/pdf")}
        return self._request("POST", "/upload", files=files, timeout=UPLOAD_TIMEOUT)

    def delete(self, document_id: str) -> None:
        self._request("DELETE", f"/documents/{document_id}", timeout=30)

    def ask(self, document_id: str, question: str) -> dict[str, Any]:
        """Ask a question, using page lookup when it names a page."""
        body: dict[str, Any] = {"document_id": document_id, "question": question}
        path = "/chat"
        page_number = find_page_number(question)
        if page_number is not None:
            path = "/chat/page"
            body["page_number"] = page_number
        return self._request("POST", path, json=body, timeout=self.chat_timeout)

    def _request(self, method: str, path: str, *, timeout: float, **kwargs: Any) -> dict[str, Any]:
        try:
            response = requests.request(method, f"{self.base_url}{path}", timeout=timeout, **kwargs)
            body = response.json()
        except requests.Timeout as error:
            raise BackendError("The backend took too long to respond.") from error
        except requests.ConnectionError as error:
            raise BackendError(
                "Cannot connect to the backend. Start it with: python app_back.py"
            ) from error
        except requests.RequestException as error:  # includes invalid JSON
            raise BackendError(
                f"Unexpected response from {self.base_url}. Is another program using that port?"
            ) from error
        if not response.ok:
            raise BackendError(body.get("error", f"Backend error {response.status_code}"))
        return body


def find_page_number(question: str) -> int | None:
    """Return the page a question asks about, such as "page 12", "p. 12" or "pg 12"."""
    match = re.search(r"\b(?:page|pg\.?|p\.)\s*(\d+)\b", question, re.IGNORECASE)
    return int(match.group(1)) if match and int(match.group(1)) > 0 else None


def disable_images(markdown: str) -> str:
    """Stop Markdown images in model output from being loaded.

    A malicious PDF can instruct the model to emit an image whose URL carries
    document text, which the browser would send off as soon as it is rendered.
    """
    return markdown.replace("![", "!\\[")
