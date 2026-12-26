import json

import faiss
import pytest

from pdf_gpt import vector_store
from pdf_gpt.pdf_processor import Chunk
from pdf_gpt.vector_store import VectorStore, VectorStoreError, load_encoder

FRUIT = [
    Chunk("apples grow on trees", 1),
    Chunk("bananas are yellow", 2),
    Chunk("cherries are red", 2),
    Chunk("dates are sweet", 3),
]
CARS = [Chunk("apples painted on cars", 1), Chunk("engines burn fuel", 2)]


def index_ids(store):
    return faiss.vector_to_array(store._index.id_map).tolist()


def test_semantic_search_ranks_by_similarity(store):
    store.add_document("fruit", FRUIT)
    results = store.search("fruit", "yellow bananas")
    assert results[0].text == "bananas are yellow"
    assert results[0].score == pytest.approx(0.816, abs=0.01)


def test_search_uses_the_index_instead_of_embedding_chunks_again(store, encoder):
    store.add_document("fruit", FRUIT)
    encoder.encoded.clear()
    store.search("fruit", "red cherries")
    assert encoder.encoded == ["red cherries"]


def test_search_is_limited_to_one_document(store):
    store.add_document("fruit", FRUIT)
    store.add_document("cars", CARS)
    assert [r.text for r in store.search("cars", "apples")] == ["apples painted on cars"]


def test_top_k_and_threshold(store):
    store.add_document("fruit", FRUIT)
    assert len(store.search("fruit", "are", top_k=1)) == 1
    assert store.search("fruit", "zeppelin") == []


def test_page_search_is_limited_to_the_page(store):
    store.add_document("fruit", FRUIT)
    assert [r.text for r in store.search("fruit", "?", page=3)] == ["dates are sweet"]
    assert len(store.search("fruit", "?", page=2)) == 2
    assert store.search("fruit", "?", page=20) == []
    assert [r.text for r in store.search("fruit", "red", top_k=1, page=2)] == ["cherries are red"]


def test_unknown_and_empty_store(store):
    assert store.search("missing", "anything") == []
    assert store.first_chunks("missing", 3) == []
    assert store.list_documents() == []


def test_delete_removes_vectors_and_keeps_other_documents(store):
    store.add_document("fruit", FRUIT)
    store.add_document("cars", CARS)
    assert store.delete_document("fruit")
    assert not store.delete_document("fruit")
    assert index_ids(store) == [4, 5]
    assert store.search("cars", "engines")[0].text == "engines burn fuel"


def test_reload_restores_everything_without_embedding_again(store, encoder, settings):
    store.add_document("fruit", FRUIT, filename="früit.pdf")
    encoder.encoded.clear()
    reloaded = VectorStore(settings.vector_db_path, encoder)
    assert encoder.encoded == []
    assert reloaded.get_document("fruit")["filename"] == "früit.pdf"
    assert reloaded.search("fruit", "yellow")[0].text == "bananas are yellow"
    reloaded.add_document("cars", CARS)
    assert index_ids(reloaded) == [0, 1, 2, 3, 4, 5]


@pytest.mark.parametrize("damage", ["missing", "corrupt", "stale", "other model"])
def test_index_is_rebuilt_when_it_does_not_match(store, encoder, settings, damage):
    store.add_document("fruit", FRUIT)
    path, model = store._index_path, store.model_name
    if damage == "missing":
        path.unlink()
    elif damage == "corrupt":
        path.write_bytes(b"garbage")
    elif damage == "stale":
        old = path.read_bytes()
        store.add_document("cars", CARS)
        path.write_bytes(old)
    else:
        model = "another-model"
    encoder.encoded.clear()
    reloaded = VectorStore(settings.vector_db_path, encoder, model)
    assert encoder.encoded
    assert index_ids(reloaded) == list(reloaded._chunks)
    assert reloaded.search("fruit", "yellow")[0].text == "bananas are yellow"


def test_unreadable_metadata_is_an_error_and_is_preserved(store, encoder, settings):
    store.add_document("fruit", FRUIT)
    store._metadata_path.write_text("{", encoding="utf-8")
    with pytest.raises(VectorStoreError, match="Restore"):
        VectorStore(settings.vector_db_path, encoder)
    assert store._metadata_path.read_text(encoding="utf-8") == "{"


def test_failed_save_leaves_no_trace(store, monkeypatch):
    def fail():
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save", fail)
    with pytest.raises(OSError, match="disk full"):
        store.add_document("fruit", FRUIT)
    assert store.list_documents() == []
    assert index_ids(store) == []


def test_document_needs_chunks_and_a_new_id(store):
    with pytest.raises(ValueError, match="at least one chunk"):
        store.add_document("empty", [])
    store.add_document("fruit", FRUIT)
    with pytest.raises(ValueError, match="already exists"):
        store.add_document("fruit", FRUIT)
    assert len(store.search("fruit", "are")) == 3


def test_keyword_search_without_a_model_then_upgrade(settings, encoder):
    store = VectorStore(settings.vector_db_path, encoder=None)
    assert store.search_mode == "keyword"
    store.add_document("fruit", FRUIT)
    assert store.search("fruit", "are bananas good?")[0].text == "bananas are yellow"
    assert store.search("fruit", "zeppelin") == []

    upgraded = VectorStore(settings.vector_db_path, encoder)
    assert upgraded.search_mode == "semantic"
    assert index_ids(upgraded) == [0, 1, 2, 3]


def test_version_1_data_is_reported_and_left_alone(settings, encoder, tmp_path, caplog):
    folder = tmp_path / "vector_db"
    folder.mkdir()
    (folder / "metadata.pkl").write_bytes(b"old")
    (folder / "faiss.index").write_bytes(b"old")
    VectorStore(settings.vector_db_path, encoder).add_document("fruit", FRUIT)
    assert "1.0" in caplog.text
    assert (folder / "metadata.pkl").read_bytes() == b"old"
    assert (folder / "faiss.index").read_bytes() == b"old"


def test_metadata_is_plain_json(store):
    store.add_document("fruit", FRUIT)
    data = json.loads(store._metadata_path.read_text(encoding="utf-8"))
    assert data["chunks"]["1"] == {"text": "bananas are yellow", "page": 2}


def test_load_encoder_failure_returns_none(monkeypatch, caplog):
    import sentence_transformers

    def fail(name):
        raise OSError("offline")

    monkeypatch.setattr(sentence_transformers, "SentenceTransformer", fail)
    assert load_encoder("any") is None
    assert "KEYWORD SEARCH" in caplog.text
    assert vector_store.logger.name in {record.name for record in caplog.records}
