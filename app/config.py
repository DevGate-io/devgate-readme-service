from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: str = "development"
    log_level: str = "INFO"
    # json: one object per line (Loki/promtail); text: human readable for local runs
    log_format: str = "json"

    postgres_username: str = "postgres"
    postgres_password: str = "postgres"
    postgres_db: str = "devgate_readme"
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    jwt_secret_base64: str = ""
    readme_service_token_ttl_s: int = 3600

    rabbitmq_username: str = "guest"
    rabbitmq_password: str = "guest"
    rabbitmq_host: str = "localhost"
    rabbitmq_port: int = 5672

    scm_exchange: str = "scm.events"
    scm_routing_key: str = "scm.push"
    scm_queue: str = "readme.scm.push"

    catalog_service_url: str = "http://localhost:8092"
    integration_service_url: str = "http://localhost:8083"
    user_service_url: str = "http://localhost:8092"
    upstream_timeout_s: int = 30

    llm_default_provider: str = "ollama"
    llm_ollama_base_url: str = "http://localhost:11434"
    llm_ollama_model: str = "qwen2.5-coder:7b-instruct-q4_K_M"
    llm_api_base_url: str = "https://api.openai.com"
    llm_api_model: str = "gpt-4o-mini"
    llm_api_key: str = ""
    llm_timeout_s: int = 120
    llm_max_output_tokens: int = 4096
    llm_temperature: float = 0.2

    readme_credentials_key: str = ""
    readme_context_max_files: int = 40
    readme_context_max_bytes: int = 262_144
    readme_token_budget: int = 8_000
    readme_min_length: int = 200
    readme_max_length: int = 50_000
    readme_default_branch: str = "main"
    readme_commit_author_name: str = "DevGate"
    readme_commit_author_email: str = "devgate@devgate.local"
    readme_task_time_limit_s: int = 600
    readme_task_soft_time_limit_s: int = 540

    @property
    def postgres_dsn(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_username}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def amqp_url(self) -> str:
        return (
            f"amqp://{self.rabbitmq_username}:{self.rabbitmq_password}"
            f"@{self.rabbitmq_host}:{self.rabbitmq_port}//"
        )


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
