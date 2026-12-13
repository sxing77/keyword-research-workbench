"""Unit tests for the lightweight 3-command keyword radar toolkit (zero network)."""

from datetime import date
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from kwresearch.cli import main
from kwresearch.paid import fetch_paid_volume
from kwresearch.radar import (
    check_domains,
    classify_intent,
    detect_noise,
    extract_domain,
    run_radar,
)
from kwresearch.report import export_radar
from kwresearch.transport import HttpClient, RadarError


class FakeClient:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def request(self, url, *, payload=None, headers=None, paid_auth=None, timeout=12):
        self.calls.append({"url": url, "payload": payload, "headers": headers, "paid_auth": paid_auth})
        return self.handler(url, payload=payload, headers=headers, paid_auth=paid_auth)


class TestLightweightWorkbench(unittest.TestCase):
    def test_noise_detection_and_intent_classification(self):
        self.assertTrue(detect_noise("what is json prompt")[0])
        self.assertTrue(detect_noise("how do i get rid of watermark")[0])
        self.assertTrue(detect_noise("stripe login")[0])
        self.assertFalse(detect_noise("json video prompt generator")[0])

        self.assertEqual(classify_intent("json video prompt generator"), "工具/在线站")
        self.assertEqual(classify_intent("kling api pricing"), "付费/API")
        self.assertEqual(classify_intent("capcut alternative"), "对比/替代")
        self.assertEqual(classify_intent("batch svg converter"), "批量/格式")

    def test_extract_domain_from_urls_and_subdomains(self):
        self.assertEqual(extract_domain("https://www.Example.com/tools/calc?x=1"), "example.com")
        self.assertEqual(extract_domain("app.mytool.ai/pricing"), "mytool.ai")
        self.assertEqual(extract_domain("not-a-domain"), "")

    def test_radar_end_to_end_and_report_exports(self):
        def fake_handler(url, **kwargs):
            if "suggestqueries.google.com" in url:
                return {
                    "url": url, "retrieved_at": "2026-12-13T00:00:00+00:00",
                    "status": "ok", "http_status": 200, "error": None,
                    "data": ["q", [
                        "pore clogging checker online",
                        "pore clogging checker free",
                        "pore clogging checker api pricing",
                        "what is pore clogging checker",
                        "pore strip review",
                        "completely unrelated weather",
                    ]],
                }
            if "rdap.verisign.com" in url:
                if "porecloggingchecker.com" in url:
                    return {
                        "url": url, "retrieved_at": "2026-12-13T00:00:00+00:00",
                        "status": "ok", "http_status": 200, "error": None,
                        "data": {
                            "objectClassName": "domain",
                            "events": [{"eventAction": "registration", "eventDate": "2026-11-20T00:00:00Z"}],
                        },
                    }
                return {
                    "url": url, "retrieved_at": "2026-12-13T00:00:00+00:00",
                    "status": "unavailable", "http_status": 404, "error": "http_404", "data": None,
                }
            if "rdap.identitydigital.services" in url:
                return {
                    "url": url, "retrieved_at": "2026-12-13T00:00:00+00:00",
                    "status": "unavailable", "http_status": 404, "error": "http_404", "data": None,
                }
            if "api.github.com" in url:
                total = 40 if "created" in url else 100
                return {
                    "url": url, "retrieved_at": "2026-12-13T00:00:00+00:00",
                    "status": "ok", "http_status": 200, "error": None,
                    "data": {"total_count": total, "incomplete_results": False},
                }
            raise AssertionError(f"Unexpected URL: {url}")

        client = FakeClient(fake_handler)
        data = run_radar(
            [{"seed": "pore clogging checker", "label": "致痘成分检测"}],
            prompt="护肤成分检测工具",
            tlds=("com", "ai"),
            domain_limit=2,
            client=client,
            today=date(2026, 12, 13),
        )
        self.assertEqual(len(data["groups"]), 1)
        g = data["groups"][0]
        self.assertEqual(g["valid_count"], 3)
        self.assertEqual(g["noise_count"], 3)
        self.assertTrue(any("porecloggingchecker.com" in x for x in g["very_new_domains"]))
        self.assertIn("porecloggingchecker.ai", g["available_domains"])
        self.assertEqual(g["github"]["recent_share_pct"], 40.0)

        with tempfile.TemporaryDirectory() as tmp:
            files = export_radar(data, tmp)
            for key in ("json", "md", "csv", "html"):
                self.assertTrue(Path(files[key]).is_file())
            md_text = Path(files["md"]).read_text(encoding="utf-8")
            self.assertIn("致痘成分检测", md_text)
            self.assertIn("porecloggingchecker.com", md_text)
            html_text = Path(files["html"]).read_text(encoding="utf-8")
            self.assertIn("hideNoise", html_text)
            csv_text = Path(files["csv"]).read_text(encoding="utf-8-sig")
            self.assertIn("pore clogging checker online", csv_text)

    def test_domains_buckets_for_top20_competitors(self):
        def fake_handler(url, **kwargs):
            if "fresh.com" in url:
                return {"url": url, "retrieved_at": "2026-12-13T00:00:00+00:00", "status": "ok", "http_status": 200, "error": None,
                        "data": {"events": [{"eventAction": "registration", "eventDate": "2026-11-15T00:00:00Z"}]}}
            if "oneyear.ai" in url:
                return {"url": url, "retrieved_at": "2026-12-13T00:00:00+00:00", "status": "ok", "http_status": 200, "error": None,
                        "data": {"events": [{"eventAction": "registration", "eventDate": "2026-03-01T00:00:00Z"}]}}
            if "oldgiant.com" in url:
                return {"url": url, "retrieved_at": "2026-12-13T00:00:00+00:00", "status": "ok", "http_status": 200, "error": None,
                        "data": {"events": [{"eventAction": "registration", "eventDate": "2015-05-10T00:00:00Z"}]}}
            return {"url": url, "retrieved_at": "2026-12-13T00:00:00+00:00", "status": "unavailable", "http_status": 404, "error": "http_404", "data": None}

        results = check_domains(
            ["https://www.fresh.com/app", "oneyear.ai", "oldgiant.com", "open-slot.com"],
            client=FakeClient(fake_handler),
            today=date(2026, 12, 13),
        )
        by_dom = {r["domain"]: r["bucket"] for r in results}
        self.assertEqual(by_dom["fresh.com"], "very_new_60d")
        self.assertEqual(by_dom["oneyear.ai"], "new_1y")
        self.assertEqual(by_dom["oldgiant.com"], "aged")
        self.assertEqual(by_dom["open-slot.com"], "available")

    def test_domains_with_tranco_traffic_rank(self):
        def fake_handler(url, **kwargs):
            if "tranco-list.eu" in url:
                if "bigtool.com" in url:
                    return {"url": url, "retrieved_at": "2026-12-13T00:00:00+00:00", "status": "ok", "http_status": 200, "error": None,
                            "data": {"ranks": [{"date": "2026-12-12", "rank": 250000}]}}
                return {"url": url, "retrieved_at": "2026-12-13T00:00:00+00:00", "status": "ok", "http_status": 200, "error": None,
                        "data": {"ranks": []}}
            return {"url": url, "retrieved_at": "2026-12-13T00:00:00+00:00", "status": "ok", "http_status": 200, "error": None,
                    "data": {"events": [{"eventAction": "registration", "eventDate": "2026-04-01T00:00:00Z"}]}}

        results = check_domains(
            ["bigtool.com", "tinytool.com"],
            client=FakeClient(fake_handler),
            today=date(2026, 12, 13),
            include_traffic=True,
        )
        by_dom = {r["domain"]: r for r in results}
        self.assertEqual(by_dom["bigtool.com"]["tranco_rank"], 250000)
        self.assertIn("250,000", by_dom["bigtool.com"]["traffic_tier"])
        self.assertIsNone(by_dom["tinytool.com"]["tranco_rank"])
        self.assertIn("similarweb", by_dom["tinytool.com"]["traffic_links"])

    def test_paid_bulk_traffic_estimation_contract(self):
        def fake_dfs(url, payload=None, **kwargs):
            self.assertIn("bulk_traffic_estimation", url)
            return {
                "url": url, "retrieved_at": "2026-12-13T00:00:00+00:00", "status": "ok", "http_status": 200, "error": None,
                "data": {
                    "status_code": 20000,
                    "cost": 0.04,
                    "tasks": [{"status_code": 20000, "result": [{"items": [
                        {"target": "gpx.studio", "metrics": {"organic": {"etv": 185000, "count": 4200}, "paid": {"etv": 0}}}
                    ]}]}],
                },
            }

        with mock.patch.dict("os.environ", {"DATAFORSEO_LOGIN": "u", "DATAFORSEO_PASSWORD": "p"}, clear=False):
            res = fetch_paid_volume(
                ["gpx.studio"],
                provider="dataforseo",
                kind="traffic",
                budget_usd="0.20",
                auth_note="user confirmed traffic check",
                client=FakeClient(fake_dfs),
            )
        self.assertEqual(res["metrics"][0]["domain"], "gpx.studio")
        self.assertEqual(res["metrics"][0]["monthly_organic_etv"], 185000)

    def test_transport_blocks_unapproved_paid_host(self):
        client = HttpClient()
        with self.assertRaises(RadarError):
            client.request("https://api.dataforseo.com/v3/keywords_data/google_ads/search_volume/live")

    def test_paid_volume_budget_guard_and_glasser_contract(self):
        with self.assertRaises(RadarError):
            fetch_paid_volume(["test kw"], provider="glasser", budget_usd="0.01", auth_note="ok")

        def fake_glasser(url, payload=None, **kwargs):
            if url.endswith("/endpoints/inspect"):
                return {
                    "url": url, "retrieved_at": "2026-12-13T00:00:00+00:00", "status": "ok", "http_status": 200, "error": None,
                    "data": {"input_schema": {"type": "array"}, "price_usd": "0.09", "endpoint_version": "v1"},
                }
            if url.endswith("/runs"):
                return {
                    "url": url, "retrieved_at": "2026-12-13T00:00:00+00:00", "status": "ok", "http_status": 200, "error": None,
                    "data": {
                        "id": "run_123",
                        "status": "COMPLETED",
                        "charge_usd": "0.09",
                        "output": [{"keyword": "test kw", "search_volume": 1200, "cpc": 1.45}],
                    },
                }
            raise AssertionError(f"Unexpected URL: {url}")

        with mock.patch.dict("os.environ", {"GLASSER_API_KEY": "fake-key"}, clear=False):
            res = fetch_paid_volume(
                ["test kw"],
                provider="glasser",
                budget_usd="0.50",
                auth_note="user confirmed",
                client=FakeClient(fake_glasser),
            )
        self.assertEqual(res["actual_usd"], "0.09")
        self.assertEqual(res["metrics"][0]["monthly_volume"], 1200)
        self.assertEqual(res["metrics"][0]["cpc_usd"], 1.45)

    def test_cli_domains_error_on_empty(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = main(["domains"])
        self.assertEqual(code, 1)
        self.assertIn("error", json.loads(buf.getvalue()))


if __name__ == "__main__":
    unittest.main()
