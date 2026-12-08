import os

from sqlalchemy.pool import NullPool


def normalize_db_url(url: str) -> str:
    """Managed providers hand out postgres:// URLs; SQLAlchemy needs a dialect+driver."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-not-secret")
    SQLALCHEMY_DATABASE_URI = normalize_db_url(
        os.environ.get("DATABASE_URL", "postgresql://bc:bc@localhost:5432/barangayconnect")
    )
    # Serverless functions should not hold a pool open between invocations.
    SQLALCHEMY_ENGINE_OPTIONS = (
        {"poolclass": NullPool} if os.environ.get("VERCEL") else {"pool_pre_ping": True}
    )
    STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "local")
    MAX_CONTENT_LENGTH = 4 * 1024 * 1024  # Vercel request bodies are capped at 4.5 MB
    ALLOWED_UPLOADS = {"pdf", "jpg", "jpeg", "png"}
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = bool(os.environ.get("VERCEL"))
    SHOW_DEMO_ACCOUNTS = os.environ.get("SHOW_DEMO_ACCOUNTS", "1") == "1"
    BARANGAY_NAME = "Barangay Gusa"
    PUROK_COUNT = 21
