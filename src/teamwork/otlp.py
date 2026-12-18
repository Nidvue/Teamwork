"""Standard-library OTLP/HTTP exporter for rendered telemetry documents."""

from __future__ import annotations

import ipaddress
import json
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

MAX_RESPONSE_BYTES = 65536
_ALLOWED_SCHEMES = frozenset({"http", "https"})
_RETRYABLE_4XX = frozenset({408, 429})
_ALLOWED_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_METADATA_HOSTS = frozenset(
    {
        "metadata.google.internal",
        "metadata",
        "169.254.169.254",
        "fd00:ec2::254",
    }
)


def _unwrap_ip(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def _validate_endpoint(
    endpoint: str,
    *,
    allow_private: bool,
    allow_loopback: bool,
) -> str | None:
    """Validate OTLP endpoint scheme, host, and resolved IP addresses against SSRF."""
    parsed = urllib.parse.urlsplit(endpoint)
    scheme = parsed.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        return f"unsupported scheme: {parsed.scheme or 'none'}"
    try:
        port = parsed.port
    except ValueError:
        return "invalid endpoint port"
    raw_host = parsed.hostname
    if not raw_host or not parsed.netloc:
        return "missing endpoint host"
    host = raw_host.strip().lower().rstrip(".")
    if not host:
        return "missing endpoint host"
    if host in _METADATA_HOSTS:
        return f"blocked metadata host: {host}"
    if "%" in host:
        return f"blocked zoned address: {host}"

    literal_ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None
    try:
        literal_ip = _unwrap_ip(ipaddress.ip_address(host))
    except ValueError:
        literal_ip = None

    resolved: list[ipaddress.IPv4Address | ipaddress.IPv6Address]
    if literal_ip is not None:
        resolved = [literal_ip]
    else:
        resolved_port = port if port is not None else (443 if scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, resolved_port, type=socket.SOCK_STREAM)
        except OSError as exc:
            return f"endpoint resolution failed: {exc}"
        resolved = []
        for _family, _socktype, _proto, _canonname, sockaddr in infos:
            addr_text = str(sockaddr[0]).split("%", 1)[0]
            try:
                resolved.append(_unwrap_ip(ipaddress.ip_address(addr_text)))
            except ValueError:
                continue
        if not resolved:
            return "endpoint resolution returned no addresses"

    for ip in resolved:
        if str(ip) in _METADATA_HOSTS:
            return f"blocked metadata address: {ip}"
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            return f"blocked non-routable address: {ip}"
        if ip.is_loopback:
            if not allow_loopback:
                return f"loopback endpoint blocked: {ip}"
            if host not in _ALLOWED_LOOPBACK_HOSTS and not allow_private:
                return f"loopback spoof hostname blocked: {host}"
            continue
        if ip.is_reserved:
            return f"blocked reserved address: {ip}"
        if (ip.is_private or not ip.is_global) and not allow_private:
            return f"private endpoint blocked: {ip}"
    return None


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP redirects so OTLP exports never leak payloads or headers."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            f"redirect refused ({code})",
            headers,
            fp,
        )


class OTLPExporter:
    """POST JSON documents to an OTLP/HTTP collector endpoint."""

    def __init__(
        self,
        endpoint: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 5.0,
        retries: int = 2,
        backoff: float = 0.05,
        allow_private: bool = False,
        allow_loopback: bool = True,
        max_bytes: int = MAX_RESPONSE_BYTES,
    ) -> None:
        self.endpoint = endpoint
        self.headers = dict(headers) if headers is not None else {}
        self.timeout = timeout
        self.retries = max(0, retries)
        self.backoff = max(0.0, backoff)
        self.allow_private = bool(allow_private)
        self.allow_loopback = bool(allow_loopback)
        self.max_bytes = max_bytes

    def export(self, document: dict) -> dict:
        """Send ``document`` as JSON with bounded retries; never raise."""
        if not self.endpoint:
            return {"ok": False, "status": 0, "reason": "empty endpoint", "attempts": 0}
        if (
            isinstance(self.max_bytes, bool)
            or not isinstance(self.max_bytes, int)
            or self.max_bytes <= 0
        ):
            return {
                "ok": False,
                "status": 0,
                "reason": f"invalid max_bytes: {self.max_bytes}",
                "attempts": 0,
            }
        error_reason = _validate_endpoint(
            self.endpoint,
            allow_private=self.allow_private,
            allow_loopback=self.allow_loopback,
        )
        if error_reason is not None:
            return {"ok": False, "status": 0, "reason": error_reason, "attempts": 0}
        payload = json.dumps(document).encode("utf-8")
        opener = urllib.request.build_opener(_NoRedirectHandler)
        last: dict = {"ok": False, "status": 0, "reason": "not attempted"}
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(
                self.endpoint,
                data=payload,
                headers={"Content-Type": "application/json", **self.headers},
                method="POST",
            )
            try:
                with opener.open(request, timeout=self.timeout) as response:
                    status = response.status
                    body = response.read(self.max_bytes + 1)
                    if len(body) > self.max_bytes:
                        return {
                            "ok": False,
                            "status": status,
                            "reason": f"response exceeded max_bytes ({self.max_bytes})",
                            "attempts": attempt + 1,
                        }
            except urllib.error.HTTPError as error:
                last = {"ok": False, "status": error.code, "reason": str(error.reason)}
                error.close()
                if 300 <= error.code < 500 and error.code not in _RETRYABLE_4XX:
                    last["attempts"] = attempt + 1
                    return last
            except urllib.error.URLError as error:
                last = {"ok": False, "status": 0, "reason": str(error.reason)}
            except (OSError, TypeError, ValueError) as error:
                last = {"ok": False, "status": 0, "reason": str(error)}
            else:
                if 200 <= status < 300:
                    return {"ok": True, "status": status, "reason": "ok", "attempts": attempt + 1}
                last = {"ok": False, "status": status, "reason": f"HTTP {status}"}
                if 300 <= status < 500 and status not in _RETRYABLE_4XX:
                    last["attempts"] = attempt + 1
                    return last
            if attempt < self.retries:
                time.sleep(self.backoff * (2**attempt))
        last["attempts"] = self.retries + 1
        return last
