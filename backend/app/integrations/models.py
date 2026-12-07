from uuid import uuid4

from app.common.base import BaseModel, TimestampMixin
from app.common.crypto import SecretText
from app.extensions import db


class StorageConfig(BaseModel, TimestampMixin):
    """ADM-7: MinIO / S3-compatible object storage, one row (key "default").

    Secrets (access key, secret key) live encrypted in ``secrets`` as JSON and
    are never returned by any API. Environment variables are the fallback.
    """

    __tablename__ = "storage_configs"

    key = db.Column(db.String(40), nullable=False, unique=True, default="default")
    provider = db.Column(db.String(20), nullable=False, default="minio")
    endpoint = db.Column(db.String(255), nullable=True)
    bucket = db.Column(db.String(120), nullable=True)
    region = db.Column(db.String(60), nullable=True)
    use_tls = db.Column(db.Boolean, nullable=False, default=True)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    secrets = db.Column(SecretText, nullable=True)
    last_tested_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_success_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_error = db.Column(db.Text, nullable=True)
    updated_by_id = db.Column(db.Uuid(as_uuid=True), db.ForeignKey("users.id"), nullable=True)

    def __init__(self, **kwargs):
        kwargs.setdefault("id", uuid4())
        super().__init__(**kwargs)
