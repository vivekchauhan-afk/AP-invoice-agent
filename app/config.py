"""Application configuration and default AP business rules."""

from pathlib import Path
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime settings loaded from environment / .env."""

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"          # extraction (accuracy matters most)
    groq_fallback_model: str = "openai/gpt-oss-20b"  # used automatically when the primary is rate-limited
    groq_explain_model: str = "openai/gpt-oss-20b"   # plain-English explanation (separate token bucket)
    groq_guard_model: str = "openai/gpt-oss-safeguard-20b"  # prompt-injection classifier
    groq_reasoning_effort: str = "medium"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    database_path: str = "data/ap_ledger.db"
    # Authentication — two demo accounts are created on startup. Override the passwords in .env.
    demo_clerk_password: str = "clerk-demo-2026"
    # The ONE admin account (Admin portal). There is no admin sign-up; any other admin account is removed on startup.
    admin_username: str = "admin"
    admin_password: str = "admin-demo-2026"
    admin_display_name: str = "AP Admin"
    session_secret: str = ""          # empty → a random secret is generated once and kept in data/.session_secret
    session_hours: int = 12

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def db_full_path(self) -> Path:
        path = Path(self.database_path)
        if not path.is_absolute():
            path = BASE_DIR / path
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def uploads_dir(self) -> Path:
        path = BASE_DIR / "uploads"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def samples_dir(self) -> Path:
        path = BASE_DIR / "samples"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def data_dir(self) -> Path:
        path = BASE_DIR / "data"
        path.mkdir(parents=True, exist_ok=True)
        return path


