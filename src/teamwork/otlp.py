"""Standard-library OTLP/HTTP exporter for rendered telemetry documents."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request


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
    ) -> None:
        self.endpoint = endpoint
        self.headers = dict(headers) if headers is not None else {}
        self.timeout = timeout
        self.retries = max(0, retries)
        self.backoff = max(0.0, backoff)

    def export(self, document: dict) -> dict:
        """Send ``document`` as JSON with bounded retries; never raise."""
        if not self.endpoint:
            return {"ok": False, "status": 0, "reason": "empty endpoint", "attempts": 0}
        payload = json.dumps(document).encode("utf-8")
        last: dict = {"ok": False, "status": 0, "reason": "not attempted"}
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(
                self.endpoint,
                data=payload,
                headers={"Content-Type": "application/json", **self.headers},
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    status = response.status
                    response.read()
            except urllib.error.HTTPError as error:
                last = {"ok": False, "status": error.code, "reason": str(error.reason)}
                error.close()
            except urllib.error.URLError as error:
                last = {"ok": False, "status": 0, "reason": str(error.reason)}
            except (OSError, TypeError, ValueError) as error:
                last = {"ok": False, "status": 0, "reason": str(error)}
            else:
                if 200 <= status < 300:
                    return {"ok": True, "status": status, "reason": "ok", "attempts": attempt + 1}
                last = {"ok": False, "status": status, "reason": f"HTTP {status}"}
            if attempt < self.retries:
                time.sleep(self.backoff * (2**attempt))
        last["attempts"] = self.retries + 1
        return last
