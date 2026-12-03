"""App settings — secrets and LLM config always load from backend/.env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ （无论从哪启动 uvicorn，都锚定到这里的 .env）
BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"

# 显式注入到 os.environ，供 LangChain / LangSmith 等读环境变量的库使用
load_dotenv(ENV_FILE, override=False)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    # LLM — 一律从 .env / 环境变量读取，代码里不写死真实 Key
    llm_api_key: SecretStr = Field(default=SecretStr(""), validation_alias="LLM_API_KEY")
    llm_base_url: str = Field(
        default="https://api.openai.com/v1",
        validation_alias="LLM_BASE_URL",
    )
    llm_model: str = Field(default="gpt-4o-mini", validation_alias="LLM_MODEL")

    # true = 强制 Demo；若 .env 已有可用 Key 且设为 false，则走真实 LLM
    demo_mode: bool = Field(default=True, validation_alias="DEMO_MODE")

    max_tool_retries: int = Field(default=3, validation_alias="MAX_TOOL_RETRIES")
    lane_timeout_s: float = Field(default=25, validation_alias="LANE_TIMEOUT_S")
    sqlite_checkpoint_path: str = Field(
        default="./data/checkpoints.db",
        validation_alias="SQLITE_CHECKPOINT_PATH",
    )
    sessions_path: str = Field(
        default="./data/sessions.json",
        validation_alias="SESSIONS_PATH",
    )

    # Langfuse kept in settings for later; currently unused (prefer LangSmith)
    langfuse_public_key: str = Field(default="", validation_alias="LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias="LANGFUSE_SECRET_KEY",
    )
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        validation_alias="LANGFUSE_HOST",
    )
    langfuse_enabled: bool = Field(default=False, validation_alias="LANGFUSE_ENABLED")

    # LangSmith — use LANGSMITH_* from backend/.env
    langsmith_tracing: bool = Field(default=False, validation_alias="LANGSMITH_TRACING")
    langsmith_endpoint: str = Field(
        default="https://api.smith.langchain.com",
        validation_alias="LANGSMITH_ENDPOINT",
    )
    langsmith_api_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias="LANGSMITH_API_KEY",
    )
    langsmith_project: str = Field(default="", validation_alias="LANGSMITH_PROJECT")

    host: str = Field(default="0.0.0.0", validation_alias="HOST")
    port: int = Field(default=8000, validation_alias="PORT")

    @field_validator("sqlite_checkpoint_path", "sessions_path", mode="before")
    @classmethod
    def _resolve_data_path(cls, value: str) -> str:
        path = Path(str(value))
        if not path.is_absolute():
            path = BACKEND_DIR / path
        return str(path)

    @property
    def llm_api_key_value(self) -> str:
        return (self.llm_api_key.get_secret_value() or "").strip()

    @property
    def langfuse_secret_key_value(self) -> str:
        return (self.langfuse_secret_key.get_secret_value() or "").strip()

    @property
    def langsmith_api_key_value(self) -> str:
        return (self.langsmith_api_key.get_secret_value() or "").strip()

    @property
    def langsmith_project_name(self) -> str:
        return self.langsmith_project.strip().strip('"').strip("'")

    @property
    def has_llm_credentials(self) -> bool:
        key = self.llm_api_key_value
        return bool(key) and key not in {"sk-placeholder", "sk-your-key-here"}

    @property
    def langfuse_ready(self) -> bool:
        # Paused — observability currently uses LangSmith only
        return False

    @property
    def langsmith_ready(self) -> bool:
        key = self.langsmith_api_key_value
        return bool(
            self.langsmith_tracing
            and key
            and key not in {"lsv2_pt_xxx", "your-langsmith-key"}
            and self.langsmith_project_name
        )

    @property
    def checkpoint_path(self) -> Path:
        path = Path(self.sqlite_checkpoint_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def env_file_path(self) -> Path:
        return ENV_FILE


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    """Clear cache and re-read backend/.env (useful after editing .env)."""
    get_settings.cache_clear()
    load_dotenv(ENV_FILE, override=True)
    return get_settings()
