"""LLM settings. Override with environment variables (RESOLVER_LLM_*) or a local .env file.

The API key is read from ANTHROPIC_API_KEY (environment or .env). .env is gitignored.
"""

from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class LLMSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RESOLVER_LLM_", env_file=ROOT / ".env", extra="ignore"
    )

    model: str = "claude-haiku-5-5"
    effort: str = "low"  # short structured extraction: low effort is plenty
    timeout_s: float = 30.0
    max_retries: int = 2
    # Hard caps in USD. Prepaid credit is $5; stop well before it.
    budget_total_usd: float = 4.00
    budget_per_run_usd: float = 1.00
    cache_dir: Path = ROOT / ".cache" / "llm"
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
