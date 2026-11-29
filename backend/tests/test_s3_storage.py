"""S3 uyumlu belge deposu: SigV4 imzası AWS örneğiyle, şifreli gidiş-dönüş ve anahtar doğrulaması."""

import httpx
import pytest

from app.providers import storage as st

EMPTY = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_sigv4_matches_aws_documented_example():
    # AWS S3 belgesi "Example: GET Object" (Signature Version 4, başlıkla kimlik doğrulama).
    auth = st.sigv4_authorization(
        method="GET", host="examplebucket.s3.amazonaws.com", path="/test.txt", query="",
        headers={"host": "examplebucket.s3.amazonaws.com", "range": "bytes=0-9",
                 "x-amz-content-sha256": EMPTY, "x-amz-date": "20130524T000000Z"},
        payload_hash=EMPTY, access_key="AKIAIOSFODNN7EXAMPLE",
        secret_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", region="us-east-1", amz_date="20130524T000000Z")
    assert auth.endswith("Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")
    assert "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date" in auth


def test_s3_storage_roundtrip_is_encrypted(monkeypatch):
    bucket: dict[str, bytes] = {}
    calls = []

    def fake_request(method, url, content=None, headers=None, timeout=None):
        calls.append((method, url, headers))
        key = url.split("/getaway-docs/", 1)[1]
        req = httpx.Request(method, url)
        if method == "PUT":
            bucket[key] = content
            return httpx.Response(200, request=req)
        if method == "GET":
            return httpx.Response(200, content=bucket[key], request=req) if key in bucket \
                else httpx.Response(404, request=req)
        bucket.pop(key, None)
        return httpx.Response(204, request=req)

    monkeypatch.setattr(st.httpx, "request", fake_request)
    s3 = st.S3EncryptedStorage("https://s3.example.com.tr", "getaway-docs", "AK", "SK", "tr-ist")
    key = s3.put("surucu/123", b"gizli belge")
    stored = next(iter(bucket.values()))
    assert b"gizli belge" not in stored  # sağlayıcı düz metni görmez
    assert s3.get(key) == b"gizli belge"
    assert calls[0][2]["authorization"].startswith("AWS4-HMAC-SHA256 Credential=AK/")
    assert calls[0][1] == f"https://s3.example.com.tr/getaway-docs/{key}"
    s3.delete(key)
    with pytest.raises(FileNotFoundError):
        s3.get(key)


@pytest.mark.parametrize("bad", ["../etc/passwd", "/abs/key", "a", "a/../b", "a/b c"])
def test_s3_rejects_bad_keys(bad):
    s3 = st.S3EncryptedStorage("https://s3.example.com.tr", "b", "AK", "SK")
    with pytest.raises(ValueError):
        s3.get(bad)
