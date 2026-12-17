"""Application configuration backed by EncryptedConfigStore + process env vars (no static .env)."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Literal, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from feynman_agent.secret_store import (
    EncryptedConfigStore,
    EncryptionMode,
    PassphraseRequiredError,
    SecretStoreError,
)

logger = logging.getLogger(__name__)

def detect_home_dir() -> Path:
    """Resolve app home directory cleanly across source checkouts and portable bundles."""
    env_home = os.environ.get("FEYNMAN_HOME")
    if env_home and env_home.strip():
        return Path(env_home.strip()).resolve()

    here = Path(__file__).resolve()
    # Editable / source tree: <repo>/src/feynman_agent/config.py
    if len(here.parents) > 2 and (here.parents[2] / "pyproject.toml").exists():
        return here.parents[2]
    # Portable Windows bundle: <bundle>/runtime/Lib/site-packages/feynman_agent/config.py
    if len(here.parents) > 4 and (here.parents[4] / "Start-Feynman.bat").exists():
        return here.parents[4]
    return Path.cwd().resolve()


PROJECT_ROOT = detect_home_dir()


def resolve_data_dir(raw_data_dir: Optional[str | Path] = None) -> Path:
    """Resolve DATA_DIR anchored to home dir for MCP/CWD & portable stability."""
    val = raw_data_dir or os.environ.get("DATA_DIR") or "./data"
    path = Path(val)
    if not path.is_absolute():
        return (detect_home_dir() / path).resolve()
    return path.resolve()


def get_secret_store(data_dir: Optional[str | Path] = None) -> EncryptedConfigStore:
    """Return the EncryptedConfigStore anchored under DATA_DIR/secrets.enc.json."""
    base = resolve_data_dir(data_dir)
    return EncryptedConfigStore(base / "secrets.enc.json")


class Settings(BaseSettings):
    """Runtime settings for Feynman Agent (no static .env file dependency)."""

    model_config = SettingsConfigDict(
        env_file=None,
        extra="ignore",
        populate_by_name=True,
    )

    # OpenAI-compatible chat LLM configuration
    llm_base_url: str = Field(
        default="https://api.deepseek.com/v1",
        alias="LLM_BASE_URL",
    )
    llm_api_key: str = Field(
        default="",
        alias="LLM_API_KEY",
    )
    llm_model: str = Field(
        default="deepseek-chat",
        alias="LLM_MODEL",
    )
    llm_temperature: float = Field(
        default=0.2,
        ge=0.0,
        le=2.0,
        alias="LLM_TEMPERATURE",
    )
    llm_timeout: float = Field(
        default=60.0,
        gt=0.0,
        alias="LLM_TIMEOUT",
    )
    llm_max_retries: int = Field(
        default=3,
        ge=1,
        le=6,
        alias="LLM_MAX_RETRIES",
    )

    # Embedding configuration
    embedding_provider: Literal["local_fastembed", "openai_compatible"] = Field(
        default="local_fastembed",
        alias="EMBEDDING_PROVIDER",
    )
    embedding_model: str = Field(
        default="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        alias="EMBEDDING_MODEL",
    )
    embedding_local_path: Optional[Path] = Field(
        default=None,
        alias="EMBEDDING_LOCAL_PATH",
    )
    embedding_base_url: Optional[str] = Field(
        default=None,
        alias="EMBEDDING_BASE_URL",
    )
    embedding_api_key: Optional[str] = Field(
        default=None,
        alias="EMBEDDING_API_KEY",
    )
    hf_endpoint: Optional[str] = Field(
        default=None,
        alias="HF_ENDPOINT",
    )

    # RAG parameters
    chunk_size: int = Field(default=900, ge=200, le=4000, alias="CHUNK_SIZE")
    chunk_overlap: int = Field(default=120, ge=0, le=1000, alias="CHUNK_OVERLAP")
    retrieval_top_k: int = Field(default=4, ge=1, le=20, alias="RETRIEVAL_TOP_K")
    retrieval_min_score: float = Field(
        default=0.35,
        ge=0.0,
        le=1.0,
        alias="RETRIEVAL_MIN_SCORE",
    )

    # Optional standalone web search (disabled automatically in MCP mode so host handles web)
    web_search_enabled: bool = Field(default=False, alias="WEB_SEARCH_ENABLED")
    web_search_provider: Literal[
        "auto",
        "tavily",
        "bocha",
        "arxiv",
        "wikipedia",
        "duckduckgo",
    ] = Field(default="auto", alias="WEB_SEARCH_PROVIDER")
    web_search_max_results: int = Field(
        default=4,
        ge=1,
        le=10,
        alias="WEB_SEARCH_MAX_RESULTS",
    )
    web_search_timeout: float = Field(
        default=10.0,
        gt=0.0,
        alias="WEB_SEARCH_TIMEOUT",
    )
    web_search_proxy: Optional[str] = Field(default=None, alias="WEB_SEARCH_PROXY")
    tavily_api_key: Optional[str] = Field(default=None, alias="TAVILY_API_KEY")
    bocha_api_key: Optional[str] = Field(default=None, alias="BOCHA_API_KEY")

    # Storage paths
    data_dir: Path = Field(default=Path("./data"), alias="DATA_DIR")

    @field_validator("data_dir", mode="after")
    @classmethod
    def _anchor_data_dir(cls, value: Path) -> Path:
        if not value.is_absolute():
            return (detect_home_dir() / value).resolve()
        return value.resolve()

    @field_validator("embedding_local_path", mode="after")
    @classmethod
    def _anchor_embedding_local_path(cls, value: Optional[Path]) -> Optional[Path]:
        if value is None:
            return None
        if not value.is_absolute():
            return (detect_home_dir() / value).resolve()
        return value.resolve()

    @property
    def models_dir(self) -> Path:
        return detect_home_dir() / "models"

    @property
    def chroma_dir(self) -> Path:
        return self.data_dir / "chroma"

    @property
    def sessions_dir(self) -> Path:
        return self.data_dir / "sessions"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def secret_store_path(self) -> Path:
        return self.data_dir / "secrets.enc.json"

    def ensure_data_dirs(self) -> None:
        """Create local storage directories and apply safe runtime env vars."""
        self.chroma_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
        os.environ.setdefault("CHROMA_TELEMETRY", "False")
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        if self.hf_endpoint:
            os.environ.setdefault("HF_ENDPOINT", self.hf_endpoint)
        if os.environ.get("HF_ENDPOINT"):
            os.environ.setdefault("HF_HUB_DISABLE_XET", "1")


def _load_encrypted_overrides(
    data_dir: Optional[str | Path] = None,
    *,
    passphrase: Optional[str] = None,
) -> Dict[str, Any]:
    """Load encrypted config values; process env vars always take precedence if set."""
    store = get_secret_store(data_dir)
    if not store.exists():
        return {}
    try:
        stored = store.load(passphrase=passphrase)
    except PassphraseRequiredError:
        logger.info("Encrypted config store requires passphrase unlock.")
        return {}
    except SecretStoreError as exc:
        logger.warning("Could not decrypt local config store: %s", exc)
        return {}

    # Do not overwrite explicit process environment variables
    merged: Dict[str, Any] = {}
    for field_name, value in stored.items():
        env_key = field_name.upper()
        if os.environ.get(env_key):
            continue
        merged[field_name] = value
    return merged


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings hydrated from EncryptedConfigStore + process env vars."""
    encrypted = _load_encrypted_overrides()
    settings = Settings(**encrypted)
    settings.ensure_data_dirs()
    return settings


def reload_settings(
    *,
    passphrase: Optional[str] = None,
    **overrides: object,
) -> Settings:
    """Clear cache and reload Settings from EncryptedConfigStore + overrides."""
    get_settings.cache_clear()
    target_data_dir = overrides.get("DATA_DIR") or overrides.get("data_dir")
    encrypted = _load_encrypted_overrides(
        target_data_dir if isinstance(target_data_dir, (str, Path)) else None,
        passphrase=passphrase,
    )
    combined: Dict[str, Any] = {**encrypted, **overrides}
    settings = Settings(**combined)
    settings.ensure_data_dirs()
    return settings


def save_encrypted_settings(
    updates: Dict[str, Any],
    *,
    passphrase: Optional[str] = None,
    clear_fields: Optional[set[str]] = None,
    data_dir: Optional[str | Path] = None,
) -> tuple[Settings, EncryptionMode]:
    """Persist settings into EncryptedConfigStore and immediately refresh runtime Settings."""
    store = get_secret_store(data_dir)
    mode = store.update(updates, passphrase=passphrase, clear_fields=clear_fields)
    if passphrase:
        os.environ["FEYNMAN_PASSPHRASE"] = passphrase
    settings = reload_settings(passphrase=passphrase)
    return settings, mode
