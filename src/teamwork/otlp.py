"""Standard-library OTLP/HTTP exporter for rendered telemetry documents."""

from __future__ import annotations

import json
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
    ) -> None:
        self.endpoint = endpoint
        self.headers = dict(headers) if headers is not None else {}
        self.timeout = timeout

    def export(self, document: dict) -> dict:
        """Send ``document`` as JSON and return an explicit verdict, never an exception."""
        if not self.endpoint:
            return {"ok": False, "status": 0, "reason": "empty endpoint"}
        payload = json.dumps(document).encode("utf-8")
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
            reason = str(error.reason)
            error.close()
            return {"ok": False, "status": error.code, "reason": reason}
        except urllib.error.URLError as error:
            return {"ok": False, "status": 0, "reason": str(error.reason)}
        except (OSError, TypeError, ValueError) as error:
            return {"ok": False, "status": 0, "reason": str(error)}
        if 200 <= status < 300:
            return {"ok": True, "status": status, "reason": "ok"}
        return {"ok": False, "status": status, "reason": f"HTTP {status}"}
