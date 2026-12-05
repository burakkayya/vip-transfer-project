"""Maskeli arama (K-92): Netgsm Netsantral çağrı bağlama (linkup).

Santral önce `caller` numarasını arar; açınca `called` numarasına bağlar. İki taraf da yalnızca santral numarasını
(`trunk`) görür, gerçek numaralar birbirine gösterilmez. Netgsm'in resmi istemcisi (netgsm/netsantral, Package.php
`cagribagla`) bu çağrıyı GET https://crmsntrl.netgsm.com.tr/{kullanıcı}/linkup ile yapar; kimlik bilgisi sorgu
dizesindedir. Bu yüzden httpx istek logu WARNING seviyesindedir (logging_setup.py SEC-DATA-2) ve hatada URL
yazılmaz. Yanıt: {"status": "Success", "unique_id": ...} ya da {"status": "Error", "code": .., "message": ..}.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)


class CallError(Exception):
    """Arama başlatılamadı."""


class CallBridge(Protocol):
    def bridge(self, first: str, second: str, ref: str) -> str:
        """Önce `first`, açınca `second` aranır. Sağlayıcı arama kimliğini döner."""
        ...


def santral_number(e164: str) -> str:
    """Netsantral numara biçimi: Türkiye içi 10 hane (5XXXXXXXXX), yurt dışı 00 ile (0049...)."""
    digits = e164.lstrip("+")
    if digits.startswith("90") and len(digits) == 12:
        return digits[2:]
    return "00" + digits


@dataclass
class ConsoleCalls:
    outbox: list[dict] = field(default_factory=list)
    fail: bool = False

    def bridge(self, first: str, second: str, ref: str) -> str:
        if self.fail:
            raise CallError("console: arama başlatılamadı")
        call_id = f"console-call-{len(self.outbox) + 1}"
        self.outbox.append({"id": call_id, "first": first, "second": second, "ref": ref})
        log.warning("Arama (console): ***%s -> ***%s", first[-4:], second[-4:])
        return call_id


@dataclass
class NetgsmLinkup:
    username: str
    password: str
    trunk: str
    ring_timeout: int = 30
    base_url: str = "https://crmsntrl.netgsm.com.tr"

    def bridge(self, first: str, second: str, ref: str) -> str:
        params = {
            "username": self.username, "password": self.password,
            "caller": santral_number(first), "called": santral_number(second),
            "ring_timeout": str(self.ring_timeout), "crm_id": ref,
            "wait_response": "0", "originate_order": "if", "trunk": self.trunk,
        }
        try:
            resp = httpx.get(f"{self.base_url}/{self.username}/linkup", params=params, timeout=15)
            data = resp.json() if resp.content else {}
        except (httpx.HTTPError, ValueError) as exc:
            raise CallError("santrale ulaşılamadı") from exc
        if resp.status_code != 200 or not isinstance(data, dict) or str(data.get("status")).lower() != "success":
            code = str(data.get("code", "")) if isinstance(data, dict) else ""
            message = str(data.get("message", "")) if isinstance(data, dict) else ""
            log.error("Netsantral hata: http %s, kod %s, %s", resp.status_code, code[:10] or "-", message[:60] or "-")
            raise CallError(f"kod {code or resp.status_code}: {message[:80]}")
        return str(data.get("unique_id") or ref)


def enabled() -> bool:
    return get_settings().call_provider != "off"


@lru_cache
def get_call_bridge() -> CallBridge:
    s = get_settings()
    if s.call_provider == "netgsm":
        return NetgsmLinkup(s.netsantral_username or s.netgsm_usercode, s.netsantral_password or s.netgsm_password,
                            s.netsantral_trunk, s.netsantral_ring_timeout)
    if s.call_provider == "console":
        return ConsoleCalls()
    raise RuntimeError("maskeli arama kapalı (GETAWAY_CALL_PROVIDER=off)")
