"""Environment-driven settings. No secrets are hardcoded."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WORKBENCH_",
        env_file=".env",
        extra="ignore",
    )

    app_name: str = "AI Workbench"
    environment: str = "development"
    host: str = "127.0.0.1"
    port: int = 8000
    api_prefix: str = "/api"
    log_level: str = "INFO"
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # External endpoints reserved for later phases.
    ollama_base_url: str = "http://127.0.0.1:11434"
    litellm_base_url: str = "http://127.0.0.1:4000"
    database_url: str = "sqlite:///./data/workbench.db"

    # Model management (P1).
    ollama_launchd_label: str = "com.wlp.ollama"
    ollama_plist_path: str = "~/Library/LaunchAgents/com.wlp.ollama.plist"
    ollama_timeout_seconds: float = 15.0
    model_keep_alive: str = "5m"
    large_model_threshold_gb: float = 4.0
    service_action_wait_seconds: float = 20.0

    # Auth (P1). Empty token disables auth (local single-user default).
    auth_token: str = ""

    # Gateway (P1).
    gateway_config_path: str = "config/gateway.yaml"
    gateway_timeout_seconds: float = 120.0

    # Orchestrator (P2).
    run_max_subtasks: int = 6
    run_max_tool_rounds: int = 2
    run_token_budget: int = 60000
    run_timeout_seconds: float = 600.0
    worker_concurrency: int = 2
    approval_timeout_seconds: float = 300.0

    # Integrations (P3). Empty list denies all outbound HTTP tools.
    tool_allowed_hosts: list[str] = []

    # Static frontend hosting (used by the Docker image; dev uses Vite).
    frontend_dist: str = "frontend/dist"

    def sqlite_path(self) -> Path:
        """Resolve the SQLite file path from database_url (relative to CWD)."""
        prefix = "sqlite:///"
        if not self.database_url.startswith(prefix):
            raise ValueError(f"Only sqlite:/// URLs are supported, got {self.database_url!r}")
        return Path(self.database_url[len(prefix) :]).expanduser()


@lru_cache
def get_settings() -> Settings:
    return Settings()