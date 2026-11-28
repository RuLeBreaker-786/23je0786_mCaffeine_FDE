"""All configuration comes from environment variables (never from code).

See .env.example for the full list of names.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")  # only used for local development; ignored if absent


def _bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def __init__(self) -> None:
        # Render sets RENDER=true on every service: treat any hosted run as
        # production even if APP_ENV was forgotten.
        self.hosted = os.getenv("RENDER", "").lower() == "true"
        self.env = os.getenv("APP_ENV", "production" if self.hosted else "development")
        self.secret_key = os.getenv("SECRET_KEY", "")
        self.secret_key_generated = False
        if not self.secret_key:
            # Never fall back to a key that is written in the (public) code: anyone
            # could forge a login with it. A random per-process key is safe; the only
            # cost is that sessions end when the server restarts.
            import secrets

            self.secret_key = secrets.token_urlsafe(48)
            self.secret_key_generated = True

        db_url = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'local_data' / 'dev.db'}")
        # Hosted Postgres providers hand out postgres:// or postgresql:// URLs;
        # SQLAlchemy needs the driver name to pick psycopg (v3).
        if db_url.startswith("postgres://"):
            db_url = "postgresql://" + db_url[len("postgres://"):]
        if db_url.startswith("postgresql://"):
            db_url = "postgresql+psycopg://" + db_url[len("postgresql://"):]
        self.database_url = db_url

        # Storage: Supabase whenever its keys are present; local disk only for
        # development/tests (a hosted server's disk is wiped on restart).
        self.supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
        self.supabase_service_key = os.getenv("SUPABASE_SERVICE_KEY", "")
        default_backend = "supabase" if (self.supabase_url and self.supabase_service_key) else "local"
        self.storage_backend = os.getenv("STORAGE_BACKEND", default_backend)
        self.storage_bucket = os.getenv("STORAGE_BUCKET", "po-pdfs")
        self.local_storage_dir = Path(os.getenv("LOCAL_STORAGE_DIR", str(BASE_DIR / "local_data" / "files")))
        self.signed_url_seconds = int(os.getenv("SIGNED_URL_SECONDS", "300"))

        self.max_upload_bytes = int(os.getenv("MAX_UPLOAD_MB", "5")) * 1024 * 1024
        self.ocr_enabled = _bool("OCR_ENABLED", True)
        self.tessdata_dir = os.getenv("TESSDATA_DIR", str(BASE_DIR / "tessdata"))
        self.session_hours = int(os.getenv("SESSION_HOURS", "12"))
        self.cookie_secure = _bool("COOKIE_SECURE", self.env == "production")


settings = Settings()
