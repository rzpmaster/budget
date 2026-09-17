from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    seed_demo_data: bool = False
    secure_cookies: bool = False
    app_name: str = "予算 API"
    database_url: str = "sqlite:///./yusuan.db"
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
