import os
from datetime import timedelta


def _database_url() -> str:
    url = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://mediflow:mediflow@localhost:5432/mediflow",
    )
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    return url


class Config:
    ENV = os.getenv("FLASK_ENV", "development")
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", SECRET_KEY)
    JWT_ALGORITHM = "HS256"
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "http://localhost:8080").split(",")
        if origin.strip()
    ]
    HOSPITAL_TIMEZONE = os.getenv("HOSPITAL_TIMEZONE", "Africa/Nairobi")
    QUEUE_WAITING_THRESHOLD_MINUTES = int(os.getenv("QUEUE_WAITING_THRESHOLD_MINUTES", "30"))
    # Discounts above either threshold need admin approval (strictly greater).

    SQLALCHEMY_DATABASE_URI = _database_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    JWT_ACCESS_TTL = timedelta(minutes=int(os.getenv("JWT_ACCESS_TTL_MINUTES", "15")))
    REFRESH_TOKEN_TTL_DAYS = int(os.getenv("REFRESH_TOKEN_TTL_DAYS", "14"))
    STAFF_INACTIVITY_MINUTES = int(os.getenv("STAFF_INACTIVITY_MINUTES", "15"))
    PASSWORD_RESET_TTL_MINUTES = int(os.getenv("PASSWORD_RESET_TTL_MINUTES", "30"))
    LOGIN_MAX_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
    LOGIN_LOCKOUT_MINUTES = int(os.getenv("LOGIN_LOCKOUT_MINUTES", "15"))

    ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", "")
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024
    ALLOWED_UPLOAD_TYPES = {"application/pdf", "image/jpeg", "image/png"}

    STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local")
    STORAGE_LOCAL_DIR = os.getenv(
        "STORAGE_LOCAL_DIR",
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "instance", "storage"),
    )
    STORAGE_BUCKET = os.getenv("STORAGE_BUCKET", "mediflow-documents")
    STORAGE_SIGNED_URL_TTL_SECONDS = int(os.getenv("STORAGE_SIGNED_URL_TTL_SECONDS", "300"))

    MPESA_MODE = os.getenv("MPESA_MODE", "simulated")
    MPESA_BASE_URL = os.getenv("MPESA_BASE_URL", "https://sandbox.safaricom.co.ke")
    MPESA_CONSUMER_KEY = os.getenv("MPESA_CONSUMER_KEY", "")
    MPESA_CONSUMER_SECRET = os.getenv("MPESA_CONSUMER_SECRET", "")
    MPESA_SHORTCODE = os.getenv("MPESA_SHORTCODE", "174379")
    MPESA_PASSKEY = os.getenv("MPESA_PASSKEY", "")
    MPESA_CALLBACK_URL = os.getenv("MPESA_CALLBACK_URL", "")
    # Shared secret added to the registered callback URL as ?token=... and checked
    # on every callback. Required in daraja mode (callbacks are refused without it).
    MPESA_CALLBACK_SECRET = os.getenv("MPESA_CALLBACK_SECRET", "")
    # HMAC-SHA256 key for X-SHA-Signature on SHA claim-status callbacks (refused if unset).
    SHA_CALLBACK_SECRET = os.getenv("SHA_CALLBACK_SECRET", "")

    SHA_MODE = os.getenv("SHA_MODE", "simulated")
    SHA_BASE_URL = os.getenv("SHA_BASE_URL", "")
    SHA_API_KEY = os.getenv("SHA_API_KEY", "")

    MESSAGING_MODE = os.getenv("MESSAGING_MODE", "console")
    TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
    TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
    TWILIO_WHATSAPP_FROM = os.getenv("TWILIO_WHATSAPP_FROM", "")
    TWILIO_SMS_FROM = os.getenv("TWILIO_SMS_FROM", "")
    SMTP_HOST = os.getenv("SMTP_HOST", "")
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
    EMAIL_FROM_NAME = os.getenv("EMAIL_FROM_NAME", "MediFlow")
    EMAIL_PROVIDER = os.getenv("EMAIL_PROVIDER", "console")
    RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
    EMAIL_FROM = os.getenv("EMAIL_FROM", "no-reply@mediflow.local")
    NOTIFICATION_WEBHOOK_SECRET = os.getenv("NOTIFICATION_WEBHOOK_SECRET", "")
    NOTIFICATION_QUEUE_POLL_SECONDS = int(os.getenv("NOTIFICATION_QUEUE_POLL_SECONDS", "60"))

    LLM_MODE = os.getenv("LLM_MODE", "deterministic")
    ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
    ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514")

    CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
    CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")
    # Report exports are small; build them in the request unless a worker is run.
    REPORT_EXPORTS_ASYNC = os.getenv("REPORT_EXPORTS_ASYNC", "false").lower() == "true"

    APPOINTMENT_CANCELLATION_CUTOFF_HOURS = int(
        os.getenv("APPOINTMENT_CANCELLATION_CUTOFF_HOURS", "2")
    )
    CLAIM_AGING_DAYS = [int(part) for part in os.getenv("CLAIM_AGING_DAYS", "14,30,60").split(",")]
    DEFAULT_PAGE_SIZE = int(os.getenv("DEFAULT_PAGE_SIZE", "20"))
    MAX_PAGE_SIZE = int(os.getenv("MAX_PAGE_SIZE", "100"))
    TESTING = False


class TestConfig(Config):
    TESTING = True
    # In-memory SQLite by default. Set MEDIFLOW_TEST_DATABASE_URL to a disposable
    # Postgres database or schema to run the suite against Postgres, which (unlike
    # SQLite) enforces row locks and strict type comparisons. Each test creates and
    # drops every table, so never point it at real data.
    SQLALCHEMY_DATABASE_URI = os.getenv("MEDIFLOW_TEST_DATABASE_URL", "sqlite+pysqlite:///:memory:")
    SQLALCHEMY_ENGINE_OPTIONS = {}
    JWT_SECRET_KEY = "test-jwt-secret-with-at-least-32-bytes"
    SECRET_KEY = "test-secret"
    ENCRYPTION_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
    MPESA_MODE = "simulated"
    SHA_MODE = "simulated"
    MESSAGING_MODE = "console"
    NOTIFICATION_WEBHOOK_SECRET = "test-notification-webhook-secret"
    LLM_MODE = "deterministic"
    STORAGE_BACKEND = "local"
    STORAGE_LOCAL_DIR = "/tmp/mediflow-test-storage"
    STAFF_INACTIVITY_MINUTES = 15
