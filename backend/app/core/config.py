"""Agent settings, from environment variables or ``backend/.env``."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# This agent's slug. AGENT_SLUG in the environment must match it (the health check says so).
AGENT_SLUG = "tableau-builder"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "staging", "production"] = "development"
    # The agent's own login in DataMondo's (or the local) PostgreSQL. Required to serve requests.
    database_url: SecretStr | None = None
    database_schema: str = "agent_tableau_builder"
    # DataMondo, or the local stand-in.
    platform_base_url: str = "http://127.0.0.1:8090"
    platform_jwks_url: str | None = None
    agent_slug: str = AGENT_SLUG
    # Output budget for one AI answer. Thinking models spend part of it before answering.
    ai_max_output_tokens: int = Field(default=4096, ge=256, le=200_000)
    # How much a thinking model may think before answering ("" sends none).
    ai_thinking_level: Literal["", "minimal", "low", "medium", "high"] = "low"
    port: int = 8120
    # Uploaded files and built workbooks, under org/<org_id>/. Deployed: a Cloud Storage bucket
    # mounted into Cloud Run as a volume; locally: a folder.
    storage_dir: str = "data"
    # Largest upload accepted, in bytes.
    max_upload_bytes: int = Field(default=50 * 1024 * 1024, ge=1024)

    @property
    def storage_root(self) -> Path:
        return Path(self.storage_dir).resolve()

    @property
    def jwks_url(self) -> str:
        return self.platform_jwks_url or (
            self.platform_base_url.rstrip("/") + "/.well-known/agent-jwks.json"
        )

    def problems(self) -> list[str]:
        """Settings mistakes that would break sign-in once deployed; empty when all is well."""
        found = []
        if self.agent_slug != AGENT_SLUG:
            found.append(f"AGENT_SLUG must be {AGENT_SLUG!r}")
        if self.app_env in ("staging", "production"):
            url = self.platform_base_url
            local = any(host in url for host in ("127.0.0.1", "localhost", "0.0.0.0"))
            if not url.startswith("https://") or local or " " in url:
                found.append("PLATFORM_BASE_URL must be DataMondo's https address")
        return found
