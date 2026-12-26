"""Application settings.

Values are resolved in this order: environment variable, ``config.toml``,
built-in default. A ``.env`` file in the project root is loaded into the
environment without overriding variables that are already set.
"""

import logging
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class ConfigError(ValueError):
    """The configuration file or an environment variable is invalid."""


@dataclass(frozen=True)
class Settings:
    """Validated settings. Each field is the lower-case name of its config key."""

    # [server]
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "llama3"
    ollama_timeout: int = 120
    flask_host: str = "127.0.0.1"
    flask_port: int = 5000
    flask_debug: bool = False
    # [storage]
    upload_folder: str = "data/uploads"
    vector_db_path: str = "data/vector_db"
    max_file_size: int = 50
    chunk_size: int = 1000
    chunk_overlap: int = 200
    # [database]
    embedding_model: str = "all-MiniLM-L6-v2"
    similarity_threshold: float = 0.1
    top_k: int = 5
    # [ai]
    temperature: float = 0.2
    max_tokens: int = 1000
    num_ctx: int = 4096
    # [security]
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1")
    cors_origins: tuple[str, ...] = ()
    # [logging]
    log_level: str = "INFO"
    log_file: str = "logs/app.log"

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_size * 1024 * 1024


def load_settings(
    config_file: str | Path = PROJECT_ROOT / "config.toml",
    env: Mapping[str, str] | None = None,
) -> Settings:
    """Load and validate settings.

    Relative paths are resolved against the directory holding ``config_file``,
    so the application behaves the same from any working directory.

    Raises:
        ConfigError: if the file cannot be parsed or a value is not usable.
    """
    config_file = Path(config_file)
    if env is None:
        load_dotenv(config_file.parent / ".env")
        env = os.environ

    file_values = _read_toml(config_file)
    known = {field.name.upper(): field for field in fields(Settings)}
    for key in sorted(file_values.keys() - known.keys()):
        logger.warning("Ignoring unknown setting %s in %s", key, config_file)

    values = {}
    for key, field in known.items():
        if env.get(key):
            values[field.name] = _convert(key, env[key], field.default)
        elif key in file_values:
            values[field.name] = _convert(key, file_values[key], field.default)

    settings = Settings(**values)
    settings = replace(
        settings,
        ollama_host=_normalise_ollama_host(settings.ollama_host),
        log_level=settings.log_level.upper(),
        **{
            name: str(config_file.parent.resolve() / getattr(settings, name))
            for name in ("upload_folder", "vector_db_path", "log_file")
        },
    )
    _validate(settings)
    return settings


def _read_toml(path: Path) -> dict[str, Any]:
    """Return the settings of every section as one flat mapping."""
    if not path.exists():
        logger.warning("%s not found, using defaults and environment variables", path)
        return {}
    try:
        with path.open("rb") as file:
            sections = tomllib.load(file)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ConfigError(f"{path} is not valid TOML: {error}") from error

    flat: dict[str, Any] = {}
    for name, value in sections.items():
        if isinstance(value, dict):
            flat.update(value)
        else:
            flat[name] = value
    return flat


def _convert(key: str, value: Any, default: Any) -> Any:
    """Convert a TOML or environment value to the type of the default."""
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True
        if text in ("false", "0", "no", "off"):
            return False
        raise ConfigError(f"{key} must be true or false, got {value!r}")

    if isinstance(default, tuple):
        items = value.split(",") if isinstance(value, str) else value
        if not isinstance(items, list):
            raise ConfigError(f"{key} must be a list, got {value!r}")
        return tuple(str(item).strip() for item in items if str(item).strip())

    if isinstance(default, (int, float)):
        kind = type(default)
        try:
            if isinstance(value, bool):
                raise ValueError
            # Going through str rejects 1.5 where a whole number is expected.
            return kind(str(value))
        except ValueError:
            noun = "a whole number" if kind is int else "a number"
            raise ConfigError(f"{key} must be {noun}, got {value!r}") from None

    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{key} must be a non-empty string, got {value!r}")
    return value.strip()


def _normalise_ollama_host(host: str) -> str:
    """Turn the forms Ollama itself accepts for OLLAMA_HOST into a client URL.

    The same variable configures the Ollama server, where values such as
    ``0.0.0.0`` or ``127.0.0.1:11434`` are common.
    """
    try:
        if "://" not in host:
            host = f"http://{host}"
            if urlsplit(host).port is None:
                host = f"{host.rstrip('/')}:11434"
        parts = urlsplit(host)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError
        if parts.hostname == "0.0.0.0":  # noqa: S104 (rewritten, not bound to)
            host = host.replace(parts.hostname, "127.0.0.1", 1)
    except ValueError:
        raise ConfigError(
            f"OLLAMA_HOST must look like http://localhost:11434, got {host!r}"
        ) from None
    return host.rstrip("/")


def _validate(s: Settings) -> None:
    checks = [
        (1 <= s.flask_port <= 65535, "FLASK_PORT must be between 1 and 65535"),
        (s.ollama_timeout > 0, "OLLAMA_TIMEOUT must be positive"),
        (s.max_file_size > 0, "MAX_FILE_SIZE must be positive"),
        (s.chunk_size >= 100, "CHUNK_SIZE must be at least 100"),
        (
            0 <= s.chunk_overlap <= s.chunk_size // 2,
            "CHUNK_OVERLAP must be between 0 and half of CHUNK_SIZE",
        ),
        (
            -1 <= s.similarity_threshold <= 1,
            "SIMILARITY_THRESHOLD must be between -1 and 1",
        ),
        (s.top_k > 0, "TOP_K must be positive"),
        (0 <= s.temperature <= 2, "TEMPERATURE must be between 0 and 2"),
        (s.max_tokens > 0, "MAX_TOKENS must be positive"),
        (s.num_ctx > s.max_tokens, "NUM_CTX must be larger than MAX_TOKENS"),
        (s.log_level in LOG_LEVELS, f"LOG_LEVEL must be one of {', '.join(LOG_LEVELS)}"),
        (bool(s.allowed_hosts), "ALLOWED_HOSTS must not be empty"),
    ]
    problems = [message for ok, message in checks if not ok]
    if problems:
        raise ConfigError("; ".join(problems))
