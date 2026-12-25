"""PDF-GPT web interface: streamlit run app_front.py"""

import os

import streamlit as st

from pdf_gpt.chat_utils import BackendClient, BackendError, disable_images
from pdf_gpt.config import ConfigError, load_settings


@st.cache_resource
def get_client() -> BackendClient:
    settings = load_settings()
    url = os.getenv("BACKEND_URL") or f"http://127.0.0.1:{settings.flask_port}"
    # Wait longer than the backend waits for Ollama, to receive its error message.
    return BackendClient(url, chat_timeout=settings.ollama_timeout + 30)


def open_document(document: dict | None) -> None:
    """Switch to a document, or to the start page. Each has its own conversation."""
    st.session_state.document = document


def show_upload(client: BackendClient) -> None:
    st.header("Upload a PDF")
    uploaded = st.file_uploader("PDF file", type="pdf", label_visibility="collapsed")
    if uploaded and st.button("Process PDF", type="primary", width="stretch"):
        try:
            with st.spinner("Extracting and indexing text. Large files can take minutes."):
                result = client.upload(uploaded.name, uploaded.getvalue())
        except BackendError as error:
            st.error(str(error))
        else:
            open_document({"id": result["document_id"], "filename": result["filename"]})
            st.rerun()


def show_library(client: BackendClient) -> None:
    st.header("Your documents")
    try:
        documents = client.list_documents()
    except BackendError as error:
        st.error(str(error))
        return
    if not documents:
        st.caption("Nothing here yet. Processed PDFs stay available after a restart.")

    current = st.session_state.get("document")
    for document in documents:
        name, delete = st.columns([5, 1], vertical_alignment="center")
        name.button(
            document["filename"],
            key=f"open-{document['id']}",
            type="primary" if current and current["id"] == document["id"] else "secondary",
            width="stretch",
            on_click=open_document,
            args=(document,),
        )
        if delete.button(
            "", icon=":material/delete:", key=f"delete-{document['id']}", help="Delete"
        ):
            confirm_delete(client, document)


@st.dialog("Delete document")
def confirm_delete(client: BackendClient, document: dict) -> None:
    st.write("This deletes the uploaded copy and its index:")
    st.text(document["filename"])
    if not st.button("Delete", key="confirm-delete", type="primary"):
        return
    try:
        client.delete(document["id"])
    except BackendError as error:
        st.error(str(error))
        return
    st.session_state.conversations.pop(document["id"], None)
    if (st.session_state.get("document") or {}).get("id") == document["id"]:
        open_document(None)
    st.rerun()


def show_start_page(client: BackendClient) -> None:
    st.markdown(
        """
Upload a PDF in the sidebar, or open one you processed earlier, then ask about it:

- *What are the main conclusions?*
- *What does the author say about pricing?*
- *Explain page 12 in simple terms.*

PDF-GPT finds the passages related to your question and lets a local language
model answer from them. Check important answers against the sources shown below them.
"""
    )
    st.subheader("System status")
    backend, ollama = st.columns(2)
    try:
        health = client.health()
    except BackendError as error:
        backend.error(str(error))
        return
    if health["search_mode"] == "semantic":
        backend.success("Backend is running with semantic search.")
    else:
        backend.warning(
            "The embedding model could not be loaded, so only keyword search is available. "
            "See the backend log."
        )
    try:
        status = client.ollama_status()
        (ollama.success if status["status"] == "ready" else ollama.warning)(status["message"])
    except BackendError as error:
        ollama.error(str(error))


def show_message(message: dict) -> None:
    with st.chat_message(message["role"]):
        if message.get("failed"):
            st.error(message["content"])
            return
        st.markdown(disable_images(message["content"]))
        if message.get("retrieval") == "fallback":
            st.caption("No passage matched closely. This answer uses the start of the document.")
        if message.get("citations"):
            with st.expander("Sources"):
                for citation in message["citations"]:
                    page = f"Page {citation['page']}"
                    score = citation["score"]
                    st.caption(page if score is None else f"{page} · relevance {score:.2f}")
                    st.text(citation["text"])


def show_chat(client: BackendClient, document: dict) -> None:
    st.subheader(document["filename"])
    messages = st.session_state.conversations.setdefault(document["id"], [])
    if not messages:
        st.caption("Ask anything about this document. Each question is answered on its own.")
    for message in messages:
        show_message(message)

    question = st.chat_input("Ask a question about this document", max_chars=2000)
    if not question:
        return
    messages.append({"role": "user", "content": question})
    show_message(messages[-1])
    try:
        with st.spinner("Searching the document and writing an answer..."):
            result = client.ask(document["id"], question)
    except BackendError as error:
        messages.append({"role": "assistant", "content": str(error), "failed": True})
    else:
        messages.append(
            {
                "role": "assistant",
                "content": result["answer"],
                "citations": result["citations"],
                "retrieval": result["retrieval"],
            }
        )
    show_message(messages[-1])


def main() -> None:
    st.set_page_config(page_title="PDF-GPT", page_icon="📄", layout="wide")
    st.title("PDF-GPT")
    try:
        client = get_client()
    except ConfigError as error:
        st.error(f"Invalid configuration: {error}")
        st.stop()
    st.session_state.setdefault("conversations", {})

    with st.sidebar:
        show_upload(client)
        show_library(client)

    document = st.session_state.get("document")
    if document:
        show_chat(client, document)
    else:
        show_start_page(client)


if __name__ == "__main__":
    main()
