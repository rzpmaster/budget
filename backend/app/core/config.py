from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import SecretStr


class Settings(BaseSettings):
    database_url: str = "sqlite:///./budget.db"
    default_rules_enabled: bool = True
    default_rules_path: str | None = None
    secure_cookies: bool = False
    mailbox_encryption_key: SecretStr | None = None
    updater_url: str | None = None
    updater_token: SecretStr | None = None
    allowed_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
