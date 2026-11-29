"""Belge depolama. Dosyalar şifrelenerek yazılır (yasal_ve_guvenlik.md).

Yerel disk (`storage_provider=local`) ya da Türkiye'deki S3 uyumlu depo (`s3`). S3 istemcisi küçük ve bağımlılıksız:
AWS Signature V4 ile yol biçimli adres (`{endpoint}/{bucket}/{key}`); çoğu S3 uyumlu sağlayıcı bunu destekler.
Yalnızca PUT, GET, DELETE kullanılır. İçerik uygulama anahtarıyla şifreli gider (sağlayıcı düz metni görmez).
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import httpx

from app.config import get_settings
from app.errors import ServiceUnavailable
from app.security.crypto import decrypt_bytes, encrypt_bytes


class Storage(Protocol):
    def put(self, prefix: str, data: bytes) -> str: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


@dataclass
class LocalEncryptedStorage:
    root: Path

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError("geçersiz depolama anahtarı")
        return path

    def put(self, prefix: str, data: bytes) -> str:
        key = f"{prefix}/{secrets.token_hex(16)}"
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(encrypt_bytes(data))
        return key

    def get(self, key: str) -> bytes:
        return decrypt_bytes(self._path(key).read_bytes())

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]+(/[A-Za-z0-9_\-]+)+$")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def sigv4_authorization(*, method: str, host: str, path: str, query: str, headers: dict[str, str],
                        payload_hash: str, access_key: str, secret_key: str, region: str, amz_date: str,
                        service: str = "s3") -> str:
    """AWS Signature V4 `Authorization` başlığı. `headers` imzalanacak başlıklardır (host dahil, küçük harf)."""
    signed = sorted(k.lower() for k in headers)
    canonical_headers = "".join(f"{k}:{' '.join(str(headers[k]).split())}\n" for k in signed)
    signed_headers = ";".join(signed)
    canonical = "\n".join([method, path, query, canonical_headers, signed_headers, payload_hash])
    date = amz_date[:8]
    scope = f"{date}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, _sha256(canonical.encode("utf-8"))])
    k = _hmac(("AWS4" + secret_key).encode("utf-8"), date)
    k = _hmac(k, region)
    k = _hmac(k, service)
    k = _hmac(k, "aws4_request")
    signature = hmac.new(k, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed_headers}, Signature={signature}"


@dataclass
class S3EncryptedStorage:
    endpoint: str
    bucket: str
    access_key: str
    secret_key: str
    region: str = "us-east-1"
    timeout: float = 20.0

    def _request(self, method: str, key: str, body: bytes = b"") -> httpx.Response:
        if not _KEY_RE.match(key):
            raise ValueError("geçersiz depolama anahtarı")
        base = urlsplit(self.endpoint.rstrip("/"))
        path = f"{base.path}/{quote(self.bucket)}/{quote(key, safe='/')}"
        amz_date = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        payload_hash = _sha256(body)
        headers = {"host": base.netloc, "x-amz-content-sha256": payload_hash, "x-amz-date": amz_date}
        auth = sigv4_authorization(method=method, host=base.netloc, path=path, query="", headers=headers,
                                   payload_hash=payload_hash, access_key=self.access_key,
                                   secret_key=self.secret_key, region=self.region, amz_date=amz_date)
        try:
            return httpx.request(method, f"{base.scheme}://{base.netloc}{path}", content=body or None,
                                 headers={**headers, "authorization": auth}, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise ServiceUnavailable("belge deposuna ulaşılamadı") from exc

    def put(self, prefix: str, data: bytes) -> str:
        key = f"{prefix}/{secrets.token_hex(16)}"
        resp = self._request("PUT", key, encrypt_bytes(data))
        if resp.status_code >= 300:
            raise ServiceUnavailable("belge kaydedilemedi")
        return key

    def get(self, key: str) -> bytes:
        resp = self._request("GET", key)
        if resp.status_code == 404:
            raise FileNotFoundError(key)
        if resp.status_code >= 300:
            raise ServiceUnavailable("belge okunamadı")
        return decrypt_bytes(resp.content)

    def delete(self, key: str) -> None:
        resp = self._request("DELETE", key)
        if resp.status_code >= 300 and resp.status_code != 404:
            raise ServiceUnavailable("belge silinemedi")


@lru_cache
def get_storage() -> Storage:
    s = get_settings()
    if s.storage_provider == "s3":
        return S3EncryptedStorage(s.s3_endpoint_url, s.s3_bucket, s.s3_access_key, s.s3_secret_key, s.s3_region)
    return LocalEncryptedStorage(Path(s.storage_dir))
