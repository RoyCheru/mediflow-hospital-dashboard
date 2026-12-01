"""ADM-7: MinIO (S3-compatible) storage settings with write-only secrets.

Secrets (access key, secret key) are encrypted at rest (SecretText), never
returned by any endpoint (only a ``configured`` flag and a masked hint), never
logged, and redacted from error text. Changing a secret needs the admin's
password; changes are audit-logged by field name only.
"""

import json
import uuid
from urllib.parse import urlparse

from app.common.audit import record_audit
from app.common.base import utcnow
from app.common.errors import forbidden, unprocessable
from app.common.security import verify_password
from app.extensions import db
from app.integrations.models import StorageConfig

SECRET_FIELDS = ("access_key", "secret_key")
PLAIN_FIELDS = ("endpoint", "bucket", "region", "use_tls", "enabled")


def get_config(create=False):
    config = StorageConfig.query.filter_by(key="default").first()
    if config is None and create:
        config = StorageConfig(key="default", provider="minio", enabled=False, use_tls=True)
        db.session.add(config)
        db.session.flush()
    return config


def _secrets(config):
    if config is None or not config.secrets:
        return {}
    try:
        value = json.loads(config.secrets)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _mask(value):
    """A hint that never reveals the secret: last 2 characters of the access key."""
    if not value:
        return None
    return f"••••{value[-2:]}" if len(value) > 6 else "••••"


def redact(text, config=None, extra=()):
    """Remove every known secret value from a piece of text (errors, logs)."""
    if not text:
        return text
    values = [*_secrets(config).values(), *extra]
    for value in values:
        if value and len(str(value)) >= 3:
            text = text.replace(str(value), "[redacted]")
    return text


def _complete(config, secrets):
    return bool(
        config is not None
        and config.endpoint
        and config.bucket
        and all(secrets.get(key) for key in SECRET_FIELDS)
    )


def _iso(value):
    return value.isoformat() if value else None


def serialize(config):
    secrets = _secrets(config)
    return {
        "provider": config.provider if config else "minio",
        "endpoint": config.endpoint if config else None,
        "bucket": config.bucket if config else None,
        "region": config.region if config else None,
        "use_tls": config.use_tls if config else True,
        "enabled": config.enabled if config else False,
        "access_key_configured": bool(secrets.get("access_key")),
        "access_key_hint": _mask(secrets.get("access_key")),
        "secret_key_configured": bool(secrets.get("secret_key")),
        "configured": _complete(config, secrets),
        "status": _status(config, secrets),
        "last_tested_at": _iso(config.last_tested_at) if config else None,
        "last_success_at": _iso(config.last_success_at) if config else None,
        "last_error": config.last_error if config else None,
    }


def _status(config, secrets):
    if not _complete(config, secrets):
        return "NOT_CONFIGURED"
    if config.last_error and (
        not config.last_success_at
        or (config.last_tested_at and config.last_tested_at > config.last_success_at)
    ):
        return "ERROR"
    if config.last_success_at:
        return "CONNECTED" if config.enabled else "TESTED"
    return "UNTESTED"


def _validate(data):
    errors = {}
    unknown = set(data) - set(PLAIN_FIELDS) - set(SECRET_FIELDS) - {"password"}
    for key in sorted(unknown):
        errors[key] = ["Unknown field"]
    if "endpoint" in data and data["endpoint"]:
        parsed = urlparse(str(data["endpoint"]))
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            errors["endpoint"] = ["Use a URL like https://minio.example.com:9000"]
    if "bucket" in data and data["bucket"]:
        bucket = str(data["bucket"])
        allowed = all(char.islower() or char.isdigit() or char in "-." for char in bucket)
        if not (3 <= len(bucket) <= 63) or not allowed:
            errors["bucket"] = ["3 to 63 lowercase letters, digits, dots or hyphens"]
    for key in ("use_tls", "enabled"):
        if key in data and not isinstance(data[key], bool):
            errors[key] = ["Use true or false"]
    for key in SECRET_FIELDS:
        if key in data and data[key] is not None and not isinstance(data[key], str):
            errors[key] = ["Use text"]
    if errors:
        raise unprocessable("Invalid storage settings", errors)


def update(data, actor):
    data = dict(data or {})
    _validate(data)
    incoming = {key: data[key] for key in SECRET_FIELDS if data.get(key)}
    if incoming:
        password = data.get("password") or ""
        if not password or not verify_password(actor.password_hash, password):
            raise forbidden("Enter your password to change storage secrets")
    config = get_config(create=True)
    changed = []
    for key in PLAIN_FIELDS:
        if key in data:
            value = data[key]
            if isinstance(value, str):
                value = value.strip() or None
            if getattr(config, key) != value:
                setattr(config, key, value)
                changed.append(key)
    if incoming:
        config.secrets = json.dumps({**_secrets(config), **incoming})
        changed.extend(sorted(incoming))
    if changed:
        config.updated_by_id = actor.id
        # Field names only: never values.
        record_audit(
            "integration.storage_update",
            "storage_config",
            config.id,
            actor=actor,
            after={"fields": changed},
        )
    db.session.commit()
    return config


def client_for(config):
    import boto3
    from botocore.config import Config

    secrets = _secrets(config)
    endpoint = config.endpoint
    if endpoint and not config.use_tls and endpoint.startswith("https://"):
        endpoint = "http://" + endpoint[len("https://") :]
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=secrets.get("access_key"),
        aws_secret_access_key=secrets.get("secret_key"),
        region_name=config.region or "us-east-1",
        use_ssl=bool(config.use_tls),
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=10,
            retries={"max_attempts": 1},
        ),
    )


def test_connection(actor):
    """Head the bucket, then write and delete a small test object."""
    config = get_config()
    if config is None or not serialize(config)["configured"]:
        raise unprocessable("Storage is not configured yet")
    config.last_tested_at = utcnow()
    key = f"mediflow-connection-test/{uuid.uuid4().hex}.txt"
    try:
        client = client_for(config)
        client.head_bucket(Bucket=config.bucket)
        client.put_object(Bucket=config.bucket, Key=key, Body=b"mediflow", ContentType="text/plain")
        client.delete_object(Bucket=config.bucket, Key=key)
        config.last_success_at = utcnow()
        config.last_error = None
        success = True
    except Exception as error:  # noqa: BLE001 - provider errors vary; report them redacted
        config.last_error = redact(f"{error.__class__.__name__}: {error}", config)[:500]
        success = False
    record_audit(
        "integration.storage_test",
        "storage_config",
        config.id,
        actor=actor,
        after={"success": success},
    )
    db.session.commit()
    return success, config
