from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DATABASE_URL: str = "postgresql+asyncpg://user:password@localhost:5432/clinic_db"
    REDIS_URL: str = "redis://localhost:6379/0"
    BOT_TOKEN: str = "test_token"
    WEBHOOK_URL: str = ""
    ADMIN_SECRET: str = "change_me"
    CRON_SECRET: str = "change_me"
    WEBHOOK_SECRET: str = "change_me"
    CLINIC_BASE_URL: str = "https://talon.by/policlinic/minsk-19crp/order"
    CLINIC_SLUG: str = "minsk-19crp"

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def fix_database_url(cls, v):
        if v and isinstance(v, str) and v.startswith("postgresql://"):
            return v.replace("postgresql://", "postgresql+psycopg://", 1)
        return v

settings = Settings()
