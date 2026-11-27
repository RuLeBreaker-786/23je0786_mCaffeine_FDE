"""Where original PDFs live.

Production: a *private* Supabase Storage bucket. The server uploads with the
service key (kept in an env var); users never get the key. To view a PDF the
server checks permissions, then hands out a signed link that expires after
SIGNED_URL_SECONDS (default 5 minutes).

Development/tests: a folder on local disk (never used in production because
Render's disk is wiped on every restart).
"""
import logging
from pathlib import Path
from typing import Optional

import httpx

from app.config import settings

log = logging.getLogger("app.storage")


class StorageError(Exception):
    pass


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root

    def put(self, key: str, data: bytes, content_type: str = "application/pdf") -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def delete(self, key: str) -> None:
        (self.root / key).unlink(missing_ok=True)

    def signed_url(self, key: str) -> Optional[str]:
        return None  # served through the app instead (see routes)

    def read(self, key: str) -> bytes:
        return (self.root / key).read_bytes()

    def check(self) -> bool:
        return True

    def ensure_bucket(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)


class SupabaseStorage:
    def __init__(self, url: str, key: str, bucket: str) -> None:
        if not url or not key:
            raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set for STORAGE_BACKEND=supabase")
        self.base = f"{url}/storage/v1"
        self.bucket = bucket
        # Legacy service_role keys are JWTs and go in both headers. The newer
        # "sb_secret_..." keys are not JWTs and must only be sent as `apikey`.
        self.headers = {"apikey": key}
        if not key.startswith("sb_"):
            self.headers["Authorization"] = f"Bearer {key}"

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=20, headers=self.headers)

    def put(self, key: str, data: bytes, content_type: str = "application/pdf") -> None:
        with self._client() as c:
            r = c.post(
                f"{self.base}/object/{self.bucket}/{key}",
                content=data,
                headers={"Content-Type": content_type, "x-upsert": "false"},
            )
        if r.status_code >= 300:
            log.error("storage upload failed key=%s status=%s body=%s", key, r.status_code, r.text[:300])
            raise StorageError("upload failed")

    def delete(self, key: str) -> None:
        with self._client() as c:
            r = c.request("DELETE", f"{self.base}/object/{self.bucket}", json={"prefixes": [key]})
        if r.status_code >= 300:
            log.warning("storage delete failed key=%s status=%s", key, r.status_code)

    def signed_url(self, key: str) -> Optional[str]:
        with self._client() as c:
            r = c.post(
                f"{self.base}/object/sign/{self.bucket}/{key}",
                json={"expiresIn": settings.signed_url_seconds},
            )
        if r.status_code >= 300:
            log.error("storage sign failed key=%s status=%s body=%s", key, r.status_code, r.text[:300])
            raise StorageError("could not create signed link")
        signed = r.json().get("signedURL") or r.json().get("signedUrl")
        return f"{self.base}{signed}" if signed.startswith("/") else signed

    def read(self, key: str) -> bytes:
        raise NotImplementedError

    def check(self) -> bool:
        with self._client() as c:
            r = c.get(f"{self.base}/bucket/{self.bucket}")
        return r.status_code == 200

    def ensure_bucket(self) -> None:
        """Create the bucket as PRIVATE if it does not exist yet (first boot)."""
        if self.check():
            return
        with self._client() as c:
            r = c.post(f"{self.base}/bucket", json={
                "id": self.bucket, "name": self.bucket, "public": False,
                "file_size_limit": settings.max_upload_bytes, "allowed_mime_types": ["application/pdf"]})
        if r.status_code >= 300:
            log.error("could not create bucket %s: %s %s", self.bucket, r.status_code, r.text[:200])
        else:
            log.info("created private bucket %s", self.bucket)


_storage = None


def get_storage():
    global _storage
    if _storage is None:
        if settings.storage_backend == "supabase":
            _storage = SupabaseStorage(settings.supabase_url, settings.supabase_service_key, settings.storage_bucket)
        else:
            _storage = LocalStorage(settings.local_storage_dir)
    return _storage
