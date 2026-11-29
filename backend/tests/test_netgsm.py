"""PRIV-08: Netgsm REST v2, kimlik bilgisi URL'de değil Basic Auth başlığında."""

import base64

import httpx
import pytest

from app.errors import ServiceUnavailable
from app.providers import sms


def _mock(monkeypatch, status=200, json=None):
    seen = {}

    def fake_post(url, json=None, auth=None, timeout=None, **_):
        seen.update(url=url, body=json, auth=auth)
        req = httpx.Request("POST", url, headers={"Authorization": "Basic " + base64.b64encode(
            f"{auth[0]}:{auth[1]}".encode()).decode()})
        return httpx.Response(status, json=resp_json, request=req)

    resp_json = json
    monkeypatch.setattr(sms.httpx, "post", fake_post)
    return seen


def test_netgsm_posts_json_with_basic_auth(monkeypatch):
    seen = _mock(monkeypatch, 200, {"code": "00", "jobid": "123"})
    sms.NetgsmSms("user1", "secret-pass", "GETAWAY").send("+905321112233", "Kodunuz 123456")
    assert seen["url"] == "https://api.netgsm.com.tr/sms/rest/v2/send"
    assert "secret-pass" not in seen["url"] and "?" not in seen["url"]
    assert seen["auth"] == ("user1", "secret-pass")
    assert seen["body"] == {"msgheader": "GETAWAY", "encoding": "TR",
                            "messages": [{"msg": "Kodunuz 123456", "no": "905321112233"}]}


@pytest.mark.parametrize("status,body", [(200, {"code": "30"}), (401, {"code": "30"}), (200, None)])
def test_netgsm_errors_raise(monkeypatch, status, body):
    _mock(monkeypatch, status, body)
    with pytest.raises(ServiceUnavailable):
        sms.NetgsmSms("u", "p", "H").send("+905321112233", "x")
