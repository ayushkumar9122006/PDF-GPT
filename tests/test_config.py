import tomllib
from dataclasses import fields

import pytest

from pdf_gpt.config import PROJECT_ROOT, ConfigError, Settings, load_settings


@pytest.fixture
def load(tmp_path):
    def load(toml: str = "", **env: str) -> Settings:
        path = tmp_path / "config.toml"
        path.write_text(toml, encoding="utf-8")
        return load_settings(path, env)

    return load


def test_shipped_config_lists_every_setting_at_its_default():
    sections = tomllib.loads((PROJECT_ROOT / "config.toml").read_text(encoding="utf-8"))
    shipped = {
        key.lower(): value for section in sections.values() for key, value in section.items()
    }
    defaults = {
        field.name: list(field.default) if isinstance(field.default, tuple) else field.default
        for field in fields(Settings)
    }
    assert shipped == defaults


def test_environment_overrides_file_and_file_overrides_default(load):
    toml = '[server]\nOLLAMA_MODEL = "mistral"\nFLASK_PORT = 6000'
    settings = load(toml, OLLAMA_MODEL="phi3", CORS_ORIGINS="http://a, http://b")
    assert settings.ollama_model == "phi3"
    assert settings.flask_port == 6000
    assert settings.top_k == 5
    assert settings.cors_origins == ("http://a", "http://b")


def test_missing_file_uses_defaults(tmp_path):
    assert load_settings(tmp_path / "none.toml", {}).ollama_model == "llama3"


def test_dotenv_file_is_loaded(tmp_path, monkeypatch):
    monkeypatch.setenv("OLLAMA_MODEL", "x")  # so that monkeypatch restores it
    monkeypatch.delenv("OLLAMA_MODEL")
    (tmp_path / ".env").write_text("OLLAMA_MODEL=from-dotenv", encoding="utf-8")
    assert load_settings(tmp_path / "config.toml").ollama_model == "from-dotenv"


def test_paths_are_relative_to_the_config_file(load, tmp_path):
    assert load().upload_folder == str(tmp_path / "data" / "uploads")


def test_unknown_setting_is_reported(load, caplog):
    load("[features]\nENABLE_METRICS = true")
    assert "ENABLE_METRICS" in caplog.text


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("http://localhost:11434/", "http://localhost:11434"),
        ("0.0.0.0", "http://127.0.0.1:11434"),
        ("127.0.0.1:9000", "http://127.0.0.1:9000"),
        ("https://ollama.example.com", "https://ollama.example.com"),
    ],
)
def test_ollama_host_forms(load, given, expected):
    assert load(OLLAMA_HOST=given).ollama_host == expected


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        ("CHUNK_SIZE = ", "not valid TOML"),
        ('CHUNK_SIZE = "big"', "CHUNK_SIZE must be a whole number"),
        ("CHUNK_SIZE = 1000.5", "CHUNK_SIZE must be a whole number"),
        ("CHUNK_OVERLAP = 900", "CHUNK_OVERLAP must be"),
        ("FLASK_PORT = 99999", "FLASK_PORT must be"),
        ('FLASK_DEBUG = "maybe"', "FLASK_DEBUG must be true or false"),
        ('LOG_LEVEL = "LOUD"', "LOG_LEVEL must be"),
        ("OLLAMA_MODEL = 3", "OLLAMA_MODEL must be a non-empty string"),
        ('OLLAMA_HOST = "ftp://x"', "OLLAMA_HOST must look like"),
        ("NUM_CTX = 500", "NUM_CTX must be larger"),
    ],
)
def test_invalid_values_are_explained(load, toml, message):
    with pytest.raises(ConfigError, match=message):
        load(toml)
