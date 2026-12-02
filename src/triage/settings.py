from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from triage.models import RunMode, Score


class Thresholds(BaseModel):
    model_config = ConfigDict(frozen=True)
    confidence_threshold: Score = 0.85
    create_confidence_threshold: Score | None = None
    duplicate_confidence_threshold: Score | None = None
    suppress_confidence_threshold: Score = 0.95

    @property
    def create(self) -> float:
        value = self.create_confidence_threshold
        return self.confidence_threshold if value is None else value

    @property
    def duplicate(self) -> float:
        value = self.duplicate_confidence_threshold
        return self.confidence_threshold if value is None else value

    @property
    def suppress(self) -> float:
        return max(self.confidence_threshold, self.suppress_confidence_threshold)


class Settings(BaseSettings, Thresholds):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", env_ignore_empty=True, frozen=True
    )

    run_mode: RunMode = RunMode.SHADOW
    grouping_window_seconds: Annotated[int, Field(ge=0, le=300)] = 90
    rules_path: Path = Path("config/rules.yaml")
    duplicate_window_hours: Annotated[int, Field(ge=1, le=168)] = 24
    enable_vector_dedup: bool = False
    llm_mode: Literal["fake", "foundry"] = "fake"
    triage_model_deployment: str = "gpt-6-luna"
    escalation_model_deployment: str = "gpt-6.1-sol"
    enable_escalation_model: bool = True
    triage_reasoning_effort: Literal["low", "medium", "high"] = "low"
    escalation_reasoning_effort: Literal["low", "medium", "high"] = "medium"
    model_budget_seconds: Annotated[float, Field(gt=0, le=45)] = 20
    foundry_project_endpoint: HttpUrl | None = None
    key_vault_url: HttpUrl | None = None
    azure_client_id: str | None = None
    foundry_agent_pins_secret: str = "smart-csr-triage-agent-pins"
    foundry_deployment_sku: Literal["GlobalStandard", "DataZoneStandard"] = "GlobalStandard"

    @field_validator("foundry_project_endpoint", "key_vault_url")
    @classmethod
    def https_without_credentials(cls, url: HttpUrl | None) -> HttpUrl | None:
        if url is not None and (
            url.scheme != "https" or url.username or url.password or url.query or url.fragment
        ):
            raise ValueError("Azure endpoints must use HTTPS without credentials or URL parameters")
        return url
