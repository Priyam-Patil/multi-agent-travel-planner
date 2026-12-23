from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)
    app_env: str = "development"
    demo_mode: bool = True
    frontend_origins: str = "http://localhost:3000"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    supabase_url: HttpUrl | None = None
    supabase_anon_key: str | None = None
    request_timeout_seconds: int = Field(default=30, ge=1, le=60)
    provider_timeout_seconds: int = Field(default=8, ge=1, le=30)


settings = Settings()
