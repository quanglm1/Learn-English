"""File storage for speaking recordings.

Backblaze B2 (S3-compatible API) when B2_* env vars are set, otherwise a local folder
(on Render: the persistent disk). Playback URLs come from B2_CDN_URL (public bucket behind
a CDN such as Cloudflare) or short-lived presigned URLs (private bucket, recommended).

Environment variables:
    B2_KEY_ID, B2_APP_KEY   Application key (Backblaze → Application Keys)
    B2_BUCKET               Bucket name
    B2_ENDPOINT             Optional. S3 endpoint of the bucket, e.g. s3.us-west-004.backblazeb2.com.
                            Left empty (or wrong), it is discovered from the key via b2_authorize_account.
    B2_CDN_URL              Optional public base URL, e.g. https://audio.example.com  (object key is appended)
    B2_PREFIX               Optional key prefix (default "recordings/")
    UPLOAD_DIR              Local fallback folder (default: <db folder>/uploads)
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import shutil
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Optional
from urllib.parse import quote

log = logging.getLogger("storage")

B2_AUTH_URL = "https://api.backblazeb2.com/b2api/v3/b2_authorize_account"
S3_ENDPOINT_RE = re.compile(r"^https://s3\.[a-z0-9-]+\.backblazeb2\.com$")
REDIRECT_CODES = {"301", "302", "307", "PermanentRedirect", "TemporaryRedirect", "AuthorizationHeaderMalformed"}


class B2ConfigError(RuntimeError):
    """Misconfiguration the user must fix (shown on the setup page)."""


def normalize_endpoint(raw: str) -> str:
    """'s3.us-west-004.backblazeb2.com/', 'https://…/bucket' -> 'https://s3.us-west-004.backblazeb2.com'."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    m = re.match(r"^(https?://[^/]+)", raw)
    return m.group(1).lower() if m else ""


def discover_b2_endpoint(key_id: str, app_key: str, timeout: int = 15) -> dict:
    """Ask Backblaze which S3 endpoint (and buckets) this application key belongs to."""
    token = base64.b64encode(f"{key_id}:{app_key}".encode()).decode()
    req = urllib.request.Request(B2_AUTH_URL, headers={"Authorization": f"Basic {token}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            data = json.loads(res.read().decode())
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403):
            raise B2ConfigError("B2_KEY_ID hoặc B2_APP_KEY không đúng (Backblaze từ chối đăng nhập)") from exc
        raise
    api = data.get("apiInfo", {}).get("storageApi", {}) if "apiInfo" in data else data
    endpoint = api.get("s3ApiUrl") or data.get("s3ApiUrl")
    if not endpoint:
        raise B2ConfigError("Không lấy được S3 endpoint từ Backblaze")
    allowed = api.get("allowed") or data.get("allowed") or {}
    buckets = [b.get("name") for b in allowed.get("buckets") or [] if b.get("name")]
    if not buckets and allowed.get("bucketName"):
        buckets = [allowed["bucketName"]]
    return {"endpoint": normalize_endpoint(endpoint), "buckets": buckets}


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

    def __init__(self, key_id: str, app_key: str, bucket: str, endpoint: str = "",
                 cdn_url: str = "", prefix: str = "recordings/"):
        self.key_id, self.app_key = key_id, app_key
        self.bucket = bucket
        self.cdn_url = cdn_url.rstrip("/")
        self.prefix = prefix
        endpoint = normalize_endpoint(endpoint)
        if endpoint.startswith("https://") and not S3_ENDPOINT_RE.match(endpoint):
            log.warning("B2_ENDPOINT %s is not an S3 endpoint (s3.<region>.backblazeb2.com); discovering", endpoint)
            endpoint = ""
        if not endpoint:
            endpoint = discover_b2_endpoint(key_id, app_key)["endpoint"]
        self._connect(endpoint)

    def _connect(self, endpoint: str) -> None:
        import boto3
        from botocore.config import Config

        m = re.search(r"s3\.([a-z0-9-]+)\.backblazeb2\.com", endpoint)
        region = m.group(1) if m else os.environ.get("B2_REGION", "us-east-1")
        self.endpoint = endpoint
        self.client = boto3.client(
            "s3", endpoint_url=endpoint, region_name=region,
            aws_access_key_id=self.key_id, aws_secret_access_key=self.app_key,
            # B2 does not accept the newer default checksum headers of boto3.
            config=Config(signature_version="s3v4", request_checksum_calculation="when_required",
                          response_checksum_validation="when_required"),
        )

    def check(self) -> None:
        """Verify endpoint, key and bucket; fix a wrong endpoint automatically."""
        from botocore.exceptions import ClientError, EndpointConnectionError

        for attempt in (1, 2):
            try:
                self.client.head_bucket(Bucket=self.bucket)
                return
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                status = str(exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", ""))
                if attempt == 1 and (code in REDIRECT_CODES or status in REDIRECT_CODES):
                    info = discover_b2_endpoint(self.key_id, self.app_key)
                    if info["endpoint"] != self.endpoint:
                        log.warning("B2_ENDPOINT %s does not match this key's region; using %s. "
                                    "Update B2_ENDPOINT on Render to remove this warning.",
                                    self.endpoint, info["endpoint"])
                        self._connect(info["endpoint"])
                        continue
                if code in ("404", "NoSuchBucket", "NotFound") or status == "404":
                    raise B2ConfigError(f"Không tìm thấy bucket '{self.bucket}' — kiểm tra B2_BUCKET") from exc
                if code in ("403", "AccessDenied", "InvalidAccessKeyId", "SignatureDoesNotMatch") or status == "403":
                    raise B2ConfigError("Key B2 không có quyền trên bucket này (cần Read and Write "
                                        f"cho bucket '{self.bucket}'), hoặc sai B2_KEY_ID/B2_APP_KEY") from exc
                raise B2ConfigError(f"Lỗi B2 ({code or status}) khi kiểm tra bucket '{self.bucket}' "
                                    f"tại {self.endpoint}") from exc
            except EndpointConnectionError as exc:
                raise B2ConfigError(f"Không kết nối được tới {self.endpoint}") from exc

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
    key_id = (os.environ.get("B2_KEY_ID") or "").strip()
    app_key = (os.environ.get("B2_APP_KEY") or "").strip()
    bucket = (os.environ.get("B2_BUCKET") or "").strip()
    endpoint = os.environ.get("B2_ENDPOINT") or ""
    if key_id and app_key and bucket:
        return B2Storage(key_id, app_key, bucket, endpoint,
                         cdn_url=os.environ.get("B2_CDN_URL", ""),
                         prefix=os.environ.get("B2_PREFIX", "recordings/"))
    return LocalStorage(Path(os.environ.get("UPLOAD_DIR") or default_local_root))
