"""Media storage implementations for local in-memory and Google Cloud Storage."""

import threading
from datetime import timedelta

from google.cloud import storage  # type: ignore[attr-defined]

from app.logging_config import get_logger
from app.repositories.base import MediaStorage

logger = get_logger(__name__)


class InMemoryMediaStorage(MediaStorage):
    """In-memory object store for image bytes during local runs and tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._blobs: dict[str, bytes] = {}

    def put_bytes(self, key: str, data: bytes, content_type: str = "image/jpeg") -> str:
        with self._lock:
            self._blobs[key] = data
        return key

    def get_bytes(self, key: str) -> bytes | None:
        with self._lock:
            return self._blobs.get(key)

    def get_signed_url(self, key: str, ttl_seconds: int = 300) -> str | None:
        return None


class GCSMediaStorage(MediaStorage):
    """Private Google Cloud Storage bucket wrapper with short-lived signed URLs."""

    def __init__(self, client: storage.Client, bucket_name: str) -> None:
        self.client = client
        self.bucket = client.bucket(bucket_name)

    def put_bytes(self, key: str, data: bytes, content_type: str = "image/jpeg") -> str:
        blob = self.bucket.blob(key)
        blob.upload_from_string(data, content_type=content_type)
        return key

    def get_bytes(self, key: str) -> bytes | None:
        blob = self.bucket.blob(key)
        if not blob.exists():
            return None
        return bytes(blob.download_as_bytes())

    def get_signed_url(self, key: str, ttl_seconds: int = 300) -> str | None:
        blob = self.bucket.blob(key)
        try:
            url = blob.generate_signed_url(
                version="v4",
                expiration=timedelta(seconds=ttl_seconds),
                method="GET",
            )
            return str(url)
        except Exception as exc:
            logger.warning(
                "Could not generate GCS signed URL; falling back to authenticated backend stream",
                extra={"extra_data": {"key": key, "error": str(exc)}},
            )
            return None
