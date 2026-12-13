"""Allowlisted HTTPS transport using Python stdlib only."""

from datetime import datetime, timezone
import json
import urllib.error
import urllib.parse
import urllib.request

FREE_HOSTS = {
    "suggestqueries.google.com",
    "api.github.com",
    "tranco-list.eu",
    "rdap.verisign.com",
    "rdap.identitydigital.services",
    "rdap.publicinterestregistry.org",
    "pubapi.registry.google",
}
PAID_HOSTS = {
    "api.dataforseo.com",
    "api.glasser.ai",
}

SUGGEST_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class RadarError(ValueError):
    """User-facing validation or workflow error."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HttpClient:
    def __init__(self, opener=None):
        self.opener = opener or urllib.request.build_opener(NoRedirect())

    def request(self, url: str, *, payload=None, headers=None, paid_auth=None, timeout: int = 12) -> dict:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise RadarError("仅允许标准 HTTPS 请求。")
        host = parsed.hostname
        if host in PAID_HOSTS:
            if not paid_auth or not paid_auth.get("authorized"):
                raise RadarError("默认免费模式已拦截付费请求；需显式使用 paid-volume 并提供预算授权。")
            expected = "dataforseo" if host == "api.dataforseo.com" else "glasser"
            if paid_auth.get("provider") != expected:
                raise RadarError("付费目标主机与指定通道不一致。")
        elif host not in FREE_HOSTS:
            raise RadarError(f"未在允许列表中的主机：{host}")

        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        ua = SUGGEST_UA if host == "suggestqueries.google.com" else "keyword-research-workbench/2.0"
        req_headers = {
            "User-Agent": ua,
            "Accept": "application/json",
            **({"Content-Type": "application/json"} if body is not None else {}),
            **(headers or {}),
        }
        req = urllib.request.Request(url, data=body, headers=req_headers)
        result = {
            "url": url,
            "retrieved_at": now_iso(),
            "status": "unavailable",
            "http_status": None,
            "data": None,
            "error": None,
        }
        try:
            with self.opener.open(req, timeout=timeout) as response:
                result["http_status"] = response.status
                raw = response.read(8 * 1024 * 1024 + 1)
                if len(raw) > 8 * 1024 * 1024:
                    raise ValueError("response_too_large")

                def _reject_nonfinite(value):
                    raise ValueError("nonfinite_json")

                result["data"] = json.loads(raw.decode("utf-8", errors="replace"), parse_constant=_reject_nonfinite)
                result["status"] = "ok"
        except urllib.error.HTTPError as exc:
            result["http_status"] = exc.code
            result["error"] = f"http_{exc.code}"
        except Exception as exc:
            result["error"] = type(exc).__name__
        return result
