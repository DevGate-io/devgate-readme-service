from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LlmConfig:
    kind: str
    base_url: str
    model: str
    api_key: str | None = None
    provider_id: str | None = None
    provider_name: str | None = None


@dataclass(frozen=True, slots=True)
class LlmResponse:
    content: str
    cached: bool
