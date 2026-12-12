from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
import secrets


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+psycopg://forecast:forecast@localhost:5432/transaction_forecast"
    secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(48), min_length=32)
    access_token_minutes: int = 60
    frontend_origins: str = "http://localhost:5173"
    demo_mode: bool = True
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = ""

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.frontend_origins.split(",") if origin.strip()]


settings = Settings()
