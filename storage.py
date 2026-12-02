"""File storage for speaking recordings.

Backblaze B2 (S3-compatible API) when B2_* env vars are set, otherwise a local folder
(on Render: the persistent disk). Playback URLs come from B2_CDN_URL (public bucket behind
a CDN such as Cloudflare) or short-lived presigned URLs (private bucket, recommended).

Environment variables:
    B2_KEY_ID, B2_APP_KEY   Application key (Backblaze → Application Keys)
    B2_BUCKET               Bucket name
    B2_ENDPOINT             S3 endpoint shown on the bucket page, e.g. https://s3.us-west-004.backblazeb2.com
    B2_CDN_URL              Optional public base URL, e.g. https://audio.example.com  (object key is appended)
    B2_PREFIX               Optional key prefix (default "recordings/")
    UPLOAD_DIR              Local fallback folder (default: <db folder>/uploads)
"""
from __future__ import annotations

import os
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Optional
from urllib.parse import quote

ALLOWED_EXT = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".oga", ".opus", ".webm", ".flac", ".mp4", ".amr", ".3gp"}
CONTENT_TYPES = {
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".wav": "audio/wav",
    ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg", ".webm": "audio/webm",
    ".flac": "audio/flac", ".mp4": "video/mp4", ".amr": "audio/amr", ".3gp": "audio/3gpp",
}


def safe_ext(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValueError(f"Định dạng không hỗ trợ: '{ext or filename}'. Dùng: {', '.join(sorted(ALLOWED_EXT))}")
    return ext


def make_key(week: int, filename: str, prefix: str = "") -> str:
    ext = safe_ext(filename)
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", Path(filename).stem).strip("-")[:40] or "rec"
    return f"{prefix}w{week:02d}/{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}-{stem}{ext}"


class LocalStorage:
    kind = "local"

    def __init__(self, root: Path):
        self.root = Path(root)

    def save(self, fileobj: BinaryIO, key: str, content_type: str) -> int:
        dest = self.root / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "wb") as f:
            shutil.copyfileobj(fileobj, f, 1024 * 1024)
        return dest.stat().st_size

    def path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("invalid key")
        return p

    def url(self, key: str) -> Optional[str]:
        return None  # served by the app at /media/<id>

    def delete(self, key: str) -> None:
        try:
            self.path(key).unlink()
        except FileNotFoundError:
            pass


class B2Storage:
    kind = "b2"

    def __init__(self, key_id: str, app_key: str, bucket: str, endpoint: str,
                 cdn_url: str = "", prefix: str = "recordings/"):
        import boto3
        from botocore.config import Config

        endpoint = endpoint if endpoint.startswith("http") else f"https://{endpoint}"
        m = re.search(r"s3\.([a-z0-9-]+)\.backblazeb2\.com", endpoint)
        region = m.group(1) if m else os.environ.get("B2_REGION", "us-east-1")
        self.bucket = bucket
        self.cdn_url = cdn_url.rstrip("/")
        self.prefix = prefix
        self.client = boto3.client(
            "s3", endpoint_url=endpoint, region_name=region,
            aws_access_key_id=key_id, aws_secret_access_key=app_key,
            # B2 does not accept the newer default checksum headers of boto3.
            config=Config(signature_version="s3v4", request_checksum_calculation="when_required",
                          response_checksum_validation="when_required"),
        )

    def save(self, fileobj: BinaryIO, key: str, content_type: str) -> int:
        fileobj.seek(0, os.SEEK_END)
        size = fileobj.tell()
        fileobj.seek(0)
        self.client.upload_fileobj(fileobj, self.bucket, key, ExtraArgs={"ContentType": content_type})
        return size

    def url(self, key: str, expires: int = 3600) -> str:
        if self.cdn_url:
            return f"{self.cdn_url}/{quote(key)}"
        return self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires)

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


def from_env(default_local_root: Path):
    key_id, app_key = os.environ.get("B2_KEY_ID"), os.environ.get("B2_APP_KEY")
    bucket, endpoint = os.environ.get("B2_BUCKET"), os.environ.get("B2_ENDPOINT")
    if key_id and app_key and bucket and endpoint:
        return B2Storage(key_id, app_key, bucket, endpoint,
                         cdn_url=os.environ.get("B2_CDN_URL", ""),
                         prefix=os.environ.get("B2_PREFIX", "recordings/"))
    return LocalStorage(Path(os.environ.get("UPLOAD_DIR") or default_local_root))
