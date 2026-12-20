"""Standard-library OTLP/HTTP exporter for rendered telemetry documents."""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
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


def _format_host_header(host: str, scheme: str, port: int) -> str:
    default_port = 443 if scheme == "https" else 80
    formatted = f"[{host}]" if ":" in host else host
    return formatted if port == default_port else f"{formatted}:{port}"


def _resolve_and_validate_endpoint(
    endpoint: str,
    *,
    allow_private: bool,
    allow_loopback: bool,
) -> tuple[str | None, tuple[str, int, str, str] | None]:
    """Validate OTLP endpoint and return a pinned ``(ip, port, host_header, server_hostname)`` target."""
    parsed = urllib.parse.urlsplit(endpoint)
    scheme = parsed.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        return f"unsupported scheme: {parsed.scheme or 'none'}", None
    try:
        port = parsed.port
    except ValueError:
        return "invalid endpoint port", None
    raw_host = parsed.hostname
    if not raw_host or not parsed.netloc:
        return "missing endpoint host", None
    host = raw_host.strip().lower().rstrip(".")
    if not host:
        return "missing endpoint host", None
    if host in _METADATA_HOSTS:
        return f"blocked metadata host: {host}", None
    if "%" in host:
        return f"blocked zoned address: {host}", None

    resolved_port = port if port is not None else (443 if scheme == "https" else 80)

    literal_ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None
    try:
        literal_ip = _unwrap_ip(ipaddress.ip_address(host))
    except ValueError:
        literal_ip = None

    resolved: list[ipaddress.IPv4Address | ipaddress.IPv6Address]
    if literal_ip is not None:
        resolved = [literal_ip]
    else:
        try:
            infos = socket.getaddrinfo(host, resolved_port, type=socket.SOCK_STREAM)
        except OSError as exc:
            return f"endpoint resolution failed: {exc}", None
        resolved = []
        for _family, _socktype, _proto, _canonname, sockaddr in infos:
            addr_text = str(sockaddr[0]).split("%", 1)[0]
            try:
                resolved.append(_unwrap_ip(ipaddress.ip_address(addr_text)))
            except ValueError:
                continue
        if not resolved:
            return "endpoint resolution returned no addresses", None

    for ip in resolved:
        if str(ip) in _METADATA_HOSTS:
            return f"blocked metadata address: {ip}", None
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            return f"blocked non-routable address: {ip}", None
        if ip.is_loopback:
            if not allow_loopback:
                return f"loopback endpoint blocked: {ip}", None
            if host not in _ALLOWED_LOOPBACK_HOSTS and not allow_private:
                return f"loopback spoof hostname blocked: {host}", None
            continue
        if ip.is_reserved:
            return f"blocked reserved address: {ip}", None
        if (ip.is_private or not ip.is_global) and not allow_private:
            return f"private endpoint blocked: {ip}", None

    pinned_ip = str(resolved[0])
    host_header = _format_host_header(host, scheme, resolved_port)
    return None, (pinned_ip, resolved_port, host_header, host)


def _validate_endpoint(
    endpoint: str,
    *,
    allow_private: bool,
    allow_loopback: bool,
) -> str | None:
    """Validate OTLP endpoint scheme, host, and resolved IP addresses against SSRF."""
    error_reason, _target = _resolve_and_validate_endpoint(
        endpoint,
        allow_private=allow_private,
        allow_loopback=allow_loopback,
    )
    return error_reason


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


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection connecting strictly to a pre-validated IP address."""

    def __init__(
        self,
        host: str,
        port: int | None = None,
        *,
        pinned_ip: str,
        pinned_port: int,
        timeout: float | None = None,
        source_address: tuple[str, int] | None = None,
    ) -> None:
        super().__init__(host, port=port, timeout=timeout, source_address=source_address)
        self._pinned_ip = pinned_ip
        self._pinned_port = pinned_port
        self._source_address = source_address

    def connect(self) -> None:
        self.sock = socket.create_connection(
            (self._pinned_ip, self._pinned_port),
            self.timeout,
            self._source_address,
        )


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection connecting strictly to a pre-validated IP while keeping TLS SNI."""

    def __init__(
        self,
        host: str,
        port: int | None = None,
        *,
        pinned_ip: str,
        pinned_port: int,
        server_hostname: str,
        timeout: float | None = None,
        source_address: tuple[str, int] | None = None,
        context: ssl.SSLContext | None = None,
    ) -> None:
        super().__init__(
            host,
            port=port,
            timeout=timeout,
            source_address=source_address,
            context=context,
        )
        self._pinned_ip = pinned_ip
        self._pinned_port = pinned_port
        self._server_hostname = server_hostname
        self._source_address = source_address
        self._ssl_context = context if context is not None else ssl.create_default_context()

    def connect(self) -> None:
        raw_sock = socket.create_connection(
            (self._pinned_ip, self._pinned_port),
            self.timeout,
            self._source_address,
        )
        try:
            self.sock = self._ssl_context.wrap_socket(
                raw_sock,
                server_hostname=self._server_hostname,
            )
        except BaseException:
            raw_sock.close()
            raise


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    """urllib HTTPHandler pinned to a pre-validated IP target."""

    def __init__(self, pinned_ip: str, pinned_port: int) -> None:
        super().__init__()
        self._pinned_ip = pinned_ip
        self._pinned_port = pinned_port

    def http_open(self, req: urllib.request.Request) -> Any:
        def _factory(host: str, **kwargs: Any) -> _PinnedHTTPConnection:
            return _PinnedHTTPConnection(
                host,
                pinned_ip=self._pinned_ip,
                pinned_port=self._pinned_port,
                timeout=kwargs.get("timeout"),
                source_address=kwargs.get("source_address"),
            )

        return self.do_open(_factory, req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    """urllib HTTPSHandler pinned to a pre-validated IP target with TLS SNI."""

    def __init__(
        self,
        pinned_ip: str,
        pinned_port: int,
        server_hostname: str,
        context: ssl.SSLContext | None = None,
    ) -> None:
        super().__init__(context=context)
        self._pinned_ip = pinned_ip
        self._pinned_port = pinned_port
        self._server_hostname = server_hostname
        self._ssl_context = context

    def https_open(self, req: urllib.request.Request) -> Any:
        def _factory(host: str, **kwargs: Any) -> _PinnedHTTPSConnection:
            return _PinnedHTTPSConnection(
                host,
                pinned_ip=self._pinned_ip,
                pinned_port=self._pinned_port,
                server_hostname=self._server_hostname,
                timeout=kwargs.get("timeout"),
                source_address=kwargs.get("source_address"),
                context=self._ssl_context,
            )

        return self.do_open(_factory, req)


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
        error_reason, target = _resolve_and_validate_endpoint(
            self.endpoint,
            allow_private=self.allow_private,
            allow_loopback=self.allow_loopback,
        )
        if error_reason is not None or target is None:
            return {
                "ok": False,
                "status": 0,
                "reason": error_reason or "invalid endpoint",
                "attempts": 0,
            }
        pinned_ip, pinned_port, host_header, server_hostname = target
        sanitized_headers: dict[str, str] = {}
        for key, value in self.headers.items():
            key_text = str(key)
            value_text = str(value)
            if "\r" in key_text or "\n" in key_text or "\r" in value_text or "\n" in value_text:
                return {"ok": False, "status": 0, "reason": "invalid_header", "attempts": 0}
            if key_text.lower() == "host":
                continue
            sanitized_headers[key_text] = value_text
        payload = json.dumps(document).encode("utf-8")
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirectHandler,
            _PinnedHTTPHandler(pinned_ip, pinned_port),
            _PinnedHTTPSHandler(pinned_ip, pinned_port, server_hostname),
        )
        req_headers = {"Content-Type": "application/json", **sanitized_headers, "Host": host_header}
        last: dict = {"ok": False, "status": 0, "reason": "not attempted"}
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(
                self.endpoint,
                data=payload,
                headers=req_headers,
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
            except (OSError, TypeError, ValueError, http.client.HTTPException) as error:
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
