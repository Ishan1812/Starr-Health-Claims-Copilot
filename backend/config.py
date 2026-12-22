from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = Field(
        "sqlite:///./claims.db", validation_alias=AliasChoices("DATABASE_URL", "POSTGRES_URL")
    )  # POSTGRES_URL is what a database added in the Vercel dashboard sets
    app_id: str = "starr-claims-local"
    app_secret: str = "development-only-change-me"
    eval_hook_enabled: bool = False
    node_env: str = "development"
    vercel: str = ""
    public_base_url: str = ""
    allow_local_files: bool = False  # local testing only: accept http://localhost document URLs

    azure_di_endpoint: str = ""
    azure_di_key: str = ""
    azure_di_api_version: str = "2024-11-30"
    azure_di_model: str = "prebuilt-read"
    ocr_timeout_ms: int = 180_000
    ocr_languages: str = "eng+hin"
    ocr_cost_per_page_inr: float = 0.15

    foundry_base_url: str = ""
    foundry_api_key: str = ""
    foundry_model_deployment: str = ""

    core_url: str = ""
    core_username: str = ""
    core_password: str = ""

    ocr_parallelism: int = 4
    job_lease_seconds: int = 45  # renewed every few seconds while the worker is alive
    job_max_attempts: int = 3
    non_payable_partial_threshold_percent: float = 5.0
    llm_input_cost_per_1k_inr: float = 0.0
    llm_output_cost_per_1k_inr: float = 0.0

    @property
    def is_production(self) -> bool:
        return self.node_env.lower() == "production" or bool(self.vercel)

    @property
    def core_configured(self) -> bool:
        return bool(self.core_url and self.core_username and self.core_password)

    @property
    def azure_ocr_configured(self) -> bool:
        return bool(self.azure_di_endpoint and self.azure_di_key)

    @property
    def foundry_configured(self) -> bool:
        return bool(self.foundry_base_url and self.foundry_api_key and self.foundry_model_deployment)

    @property
    def eval_enabled(self) -> bool:
        return self.eval_hook_enabled or not self.is_production


@lru_cache
def get_settings() -> Settings:
    return Settings()
