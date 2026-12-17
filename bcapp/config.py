import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.pool import NullPool

# Query parameters that libpq/psycopg accept. Anything else (for example Supabase's
# `supa=base-pooler.x` or Prisma's `pgbouncer=true`) makes the connection fail.
_LIBPQ_PARAMS = {"sslmode", "sslrootcert", "sslcert", "sslkey", "connect_timeout", "application_name",
                 "options", "target_session_attrs", "channel_binding", "gssencmode"}


def normalize_db_url(url: str) -> str:
    """Managed providers hand out postgres:// URLs; SQLAlchemy needs a dialect+driver."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k in _LIBPQ_PARAMS]
    host = parts.hostname or ""
    if host.endswith((".supabase.co", ".supabase.com")) and not any(k == "sslmode" for k, _ in query):
        query.append(("sslmode", "require"))
    return urlunsplit(parts._replace(query=urlencode(query)))


def is_transaction_pooler(url: str) -> bool:
    """Supabase's transaction pooler (Supavisor, port 6543) cannot keep prepared statements."""
    parts = urlsplit(url)
    return parts.port == 6543 or "pgbouncer=true" in url


def engine_options(url: str) -> dict:
    opts = {}
    if os.environ.get("VERCEL"):
        # Serverless functions should not hold a pool open between invocations.
        opts["poolclass"] = NullPool
    else:
        opts["pool_pre_ping"] = True
    if is_transaction_pooler(url):
        opts["connect_args"] = {"prepare_threshold": None}
    return opts


def database_url() -> str:
    # DATABASE_URL wins; POSTGRES_URL is what the Supabase integration on Vercel sets (pooled).
    return (os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
            or "postgresql://bc:bc@localhost:5432/barangayconnect")


def supabase_key() -> str:
    return os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or ""


def default_storage() -> str:
    if os.environ.get("STORAGE_BACKEND"):
        return os.environ["STORAGE_BACKEND"]
    if os.environ.get("SUPABASE_URL") and supabase_key():
        return "supabase"
    return "local"


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-not-secret")
    RAW_DATABASE_URL = database_url()
    SQLALCHEMY_DATABASE_URI = normalize_db_url(RAW_DATABASE_URL)
    STORAGE_BACKEND = default_storage()
    SUPABASE_URL = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
    SUPABASE_KEY = supabase_key()
    SUPABASE_BUCKET = os.environ.get("SUPABASE_BUCKET", "evidence")
    MAX_CONTENT_LENGTH = 4 * 1024 * 1024  # Vercel request bodies are capped at 4.5 MB
    ALLOWED_UPLOADS = {"pdf", "jpg", "jpeg", "png"}
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = bool(os.environ.get("VERCEL"))
    SHOW_DEMO_ACCOUNTS = os.environ.get("SHOW_DEMO_ACCOUNTS", "1") == "1"
    AUTO_SETUP = os.environ.get("AUTO_SETUP", "1") == "1"
    SEED_DEMO = os.environ.get("SEED_DEMO") == "1"
    BARANGAY_NAME = "Barangay Gusa"
    # Push notifications for the resident app (Firebase Cloud Messaging). The service account JSON from
    # Firebase console > Project settings > Service accounts, pasted as is or base64-encoded.
    # Without it the app still works; phones just get no push notifications.
    FIREBASE_SERVICE_ACCOUNT = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "")
    # Where residents download the Android app (e.g. a Google Drive or Play Store link). Shown on phones.
    ANDROID_APP_URL = os.environ.get("ANDROID_APP_URL", "")
    # Web push for iPhone residents (website added to the home screen). Optional: without these the app
    # makes its own key pair once and stores it in app_settings.
    VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
    VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
    VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "")  # mailto: or https: contact for push services
