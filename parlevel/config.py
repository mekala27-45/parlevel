"""Settings read from the environment, with the defaults the build uses."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    project_id: str = field(default_factory=lambda: _env("PARLEVEL_PROJECT", "parlevel-local"))
    region: str = field(default_factory=lambda: _env("PARLEVEL_REGION", "us-central1"))
    bq_dataset: str = field(default_factory=lambda: _env("PARLEVEL_BQ_DATASET", "parlevel"))
    bq_location: str = field(default_factory=lambda: _env("PARLEVEL_BQ_LOCATION", "US"))
    spanner_instance: str = field(default_factory=lambda: _env("PARLEVEL_SPANNER_INSTANCE", "parlevel-trial"))
    spanner_database: str = field(default_factory=lambda: _env("PARLEVEL_SPANNER_DATABASE", "parlevel"))
    toolbox_url: str = field(default_factory=lambda: _env("PARLEVEL_TOOLBOX_URL", ""))
    model_flash: str = field(default_factory=lambda: _env("PARLEVEL_MODEL_FLASH", "gemini-3.8-flash"))
    model_lite: str = field(default_factory=lambda: _env("PARLEVEL_MODEL_LITE", "gemini-3.5-flash-lite"))
    # Models a session may ask for instead of the defaults, for the model comparison.
    model_choices: tuple[str, ...] = ("gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite")
    embedding_endpoint: str = field(
        default_factory=lambda: _env("PARLEVEL_EMBEDDING_ENDPOINT", "gemini-embedding-001")
    )
    # Tokens one run may spend across every model call before it is stopped.
    token_budget: int = field(default_factory=lambda: _env_int("PARLEVEL_TOKEN_BUDGET", 60_000))
    # Model calls one run may make before it is stopped.
    max_model_calls: int = field(default_factory=lambda: _env_int("PARLEVEL_MAX_MODEL_CALLS", 24))
    # Every BigQuery job we start sets this ceiling. 2 GiB by default.
    max_bytes_billed: int = field(default_factory=lambda: _env_int("PARLEVEL_MAX_BYTES_BILLED", 2 * 1024**3))
    max_cases_per_line: int = field(default_factory=lambda: _env_int("PARLEVEL_MAX_CASES_PER_LINE", 400))

    @property
    def dataset_ref(self) -> str:
        return f"{self.project_id}.{self.bq_dataset}"


def settings() -> Settings:
    return Settings()
