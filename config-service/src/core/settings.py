"""Application settings loaded from environment variables."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/self_learning_agents"
    encryption_key: str = ""
    host: str = "0.0.0.0"
    port: int = 8001
    debug: bool = False

    web_ui_url: str = "http://localhost:3000"

    notion_oauth_client_id: str = ""
    notion_oauth_client_secret: str = ""
    github_app_id: str = ""
    github_app_private_key: str = ""
    github_oauth_client_id: str = ""
    github_oauth_client_secret: str = ""
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""

    model_config = {"env_prefix": "", "case_sensitive": False}


settings = Settings()
