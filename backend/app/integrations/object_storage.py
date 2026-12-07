import hashlib
import hmac
import os
import time
import uuid

from flask import current_app

from app.integrations.base import ProviderUnavailable


class ObjectStorage:
    def put(self, key, data, content_type):
        raise NotImplementedError

    def get(self, key):
        raise NotImplementedError

    def delete(self, key):
        raise NotImplementedError

    def signed_url(self, key, expires_seconds=None):
        raise NotImplementedError


class LocalObjectStorage(ObjectStorage):
    def _path(self, key):
        root = current_app.config["STORAGE_LOCAL_DIR"]
        safe_key = key.replace("..", "_").lstrip("/")
        path = os.path.join(root, safe_key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return path

    def put(self, key, data, content_type):
        path = self._path(key)
        with open(path, "wb") as handle:
            handle.write(data)
        return {"key": key, "size": len(data), "content_type": content_type}

    def get(self, key):
        path = self._path(key)
        if not os.path.exists(path):
            raise ProviderUnavailable("Stored object not found")
        with open(path, "rb") as handle:
            return handle.read()

    def delete(self, key):
        path = self._path(key)
        if os.path.exists(path):
            os.remove(path)

    def signed_url(self, key, expires_seconds=None):
        expires_seconds = expires_seconds or current_app.config["STORAGE_SIGNED_URL_TTL_SECONDS"]
        expires = int(time.time()) + expires_seconds
        token = hmac.new(
            current_app.config["SECRET_KEY"].encode(),
            f"{key}:{expires}".encode(),
            hashlib.sha256,
        ).hexdigest()
        return f"/api/v1/storage/{key}?expires={expires}&token={token}"

    def verify_url(self, key, expires, token):
        expected = hmac.new(
            current_app.config["SECRET_KEY"].encode(),
            f"{key}:{expires}".encode(),
            hashlib.sha256,
        ).hexdigest()
        return int(expires) >= int(time.time()) and hmac.compare_digest(expected, token)


class S3ObjectStorage(ObjectStorage):
    """S3 or MinIO. With a stored configuration (ADM-7) it uses that endpoint,
    bucket and encrypted keys; otherwise the environment (ambient AWS
    credentials and STORAGE_BUCKET). Objects stay private; reads go through
    short-lived presigned URLs."""

    def __init__(self, config=None):
        self.config = config

    def _client(self):
        try:
            import boto3
        except ImportError as exc:  # pragma: no cover
            raise ProviderUnavailable("boto3 is required for S3 storage") from exc
        if self.config is not None:
            from app.integrations.storage_settings import client_for

            return client_for(self.config)
        return boto3.client("s3")

    def _bucket(self):
        if self.config is not None:
            return self.config.bucket
        return current_app.config["STORAGE_BUCKET"]

    def put(self, key, data, content_type):
        self._client().put_object(
            Bucket=self._bucket(),
            Key=key,
            Body=data,
            ContentType=content_type,
        )
        return {"key": key, "size": len(data), "content_type": content_type}

    def get(self, key):
        response = self._client().get_object(Bucket=self._bucket(), Key=key)
        return response["Body"].read()

    def delete(self, key):
        self._client().delete_object(Bucket=self._bucket(), Key=key)

    def signed_url(self, key, expires_seconds=None):
        expires_seconds = expires_seconds or current_app.config["STORAGE_SIGNED_URL_TTL_SECONDS"]
        return self._client().generate_presigned_url(
            "get_object",
            Params={"Bucket": self._bucket(), "Key": key},
            ExpiresIn=expires_seconds,
        )


def get_object_storage() -> ObjectStorage:
    """The MinIO settings when enabled and configured, else the environment."""
    from app.integrations.storage_settings import get_config, serialize

    config = get_config()
    if config is not None and config.enabled and serialize(config)["configured"]:
        return S3ObjectStorage(config)
    if current_app.config.get("STORAGE_BACKEND") == "s3":
        return S3ObjectStorage()
    return LocalObjectStorage()


def build_storage_key(patient_id, file_name):
    extension = os.path.splitext(file_name)[1].lower()
    return f"patients/{patient_id}/{uuid.uuid4().hex}{extension}"
