"""Explicit allowlisted HTTP transport. Paid hosts require a durable reservation."""

import json
import urllib.error
import urllib.parse
import urllib.request

from .storage import WorkflowError, now

FREE_HOSTS = {"suggestqueries.google.com", "api.github.com", "rdap.verisign.com",
              "rdap.identitydigital.services", "rdap.publicinterestregistry.org", "pubapi.registry.google"}
PAID_HOSTS = {"api.dataforseo.com", "api.glasser.ai"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HttpClient:
    def __init__(self, opener=None):
        self.opener = opener or urllib.request.build_opener(NoRedirect())

    def request(self, url, *, payload=None, headers=None, reservation=None, timeout=12):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise WorkflowError("仅允许 HTTPS 标准端口。")
        host = parsed.hostname
        if host in PAID_HOSTS:
            if not reservation or not reservation.get("authorized"):
                raise WorkflowError("免费模式阻止付费主机请求；需要本轮付费授权和预算预留。")
            expected = "dataforseo" if host == "api.dataforseo.com" else "glasser"
            if reservation.get("provider") != expected:
                raise WorkflowError("付费主机与授权通道不匹配。")
        elif host not in FREE_HOSTS:
            raise WorkflowError("HTTP 主机不在已支持的数据源中。")
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=body, headers={
            "User-Agent": "keyword-research-workbench/0.1", "Accept": "application/json",
            **({"Content-Type": "application/json"} if body else {}), **(headers or {})})
        result = {"url": url, "retrieved_at": now(), "status": "unavailable",
                  "http_status": None, "data": None, "error": None}
        try:
            with self.opener.open(req, timeout=timeout) as response:
                result["http_status"] = response.status
                raw = response.read(8 * 1024 * 1024 + 1)
                if len(raw) > 8 * 1024 * 1024:
                    raise ValueError("response_too_large")
                def invalid_constant(value):
                    raise ValueError("nonfinite_json")
                result["data"] = json.loads(raw.decode("utf-8"), parse_constant=invalid_constant)
                result["status"] = "ok"
        except urllib.error.HTTPError as exc:
            result["http_status"] = exc.code
            result["error"] = "http_" + str(exc.code)
        except Exception as exc:
            # Do not echo headers, credentials, vendor error bodies or signed URLs.
            result["error"] = type(exc).__name__
        return result
