"""Behavioral regression tests. All external responses here are synthetic fixtures.

These tests establish workflow invariants, not market demand or paid API access.
"""

import copy
from datetime import date
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from kwresearch import paid
from kwresearch.cli import main
from kwresearch.evidence import audit, decision, merge_bundle
from kwresearch.expansion import classify, is_relevant
from kwresearch.free_sources import domain_signal, github_signal
from kwresearch.report import csv_cell, export_reports
from kwresearch.storage import RunStore, WorkflowError, read_json, write_json
from kwresearch.transport import HttpClient
from kwresearch.workflow import create_run, evidence_template, select_groups, verify_free


class FakeClient:
    def __init__(self, paid_data=None, failure=False, quote="0.09"):
        self.calls = []
        self.paid_data = paid_data
        self.failure = failure
        self.quote = quote

    def request(self, url, **kwargs):
        self.calls.append((url, kwargs))
        host = urlsplit(url).hostname
        status, http, error = "ok", 200, None
        if host == "suggestqueries.google.com":
            q = parse_qs(urlsplit(url).query)["q"][0]
            data = [q, ["youtube transcript extractor", "youtube transcript api free", "youtube captions downloader", "youtube music free"]]
        elif host == "api.github.com":
            data = {"total_count": 10, "incomplete_results": False, "items": []}
        elif "rdap" in host or host == "pubapi.registry.google":
            data = {"events": [{"eventAction": "registration", "eventDate": "2026-11-01T00:00:00Z"}]}
        elif url.endswith("/inspect"):
            data = {"input_schema": {"type": "object"}}
            if self.quote is not None:
                data["price_usd"] = self.quote
        elif host == "api.glasser.ai":
            data = {"id": "fixture-run", "status": "COMPLETED", "charge_usd": "0.09", "output": self.paid_data or volume_response()}
        else:
            data = self.paid_data or volume_response()
        if self.failure and host in ("api.dataforseo.com", "api.glasser.ai"):
            status, http, data, error = "unavailable", None, None, "TimeoutError"
        return {"url": url, "retrieved_at": "2026-11-30T12:00:00+00:00", "status": status,
                "http_status": http, "data": data, "error": error}


def volume_response(volume=0, cost="0.09"):
    return {"status_code": 20000, "cost": cost, "tasks": [{"status_code": 20000, "result": [
        {"keyword": "youtube transcript extractor", "search_volume": volume, "cpc": 0, "monthly_searches": []}]}]}


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = RunStore(self.temp.name)
        self.client = FakeClient()
        self.data = create_run(self.store, self.client, prompt="YouTube 字幕提取，免费先扩词", seeds=[
            {"seed": "youtube transcript", "label": "提取文字"},
            {"seed": "youtube subtitle", "label": "下载字幕"}])

    def selected(self):
        select_groups(self.data, ["G001"], "验证第一组，先免费")
        self.store.save(self.data)
        return self.data

    def authorized(self, provider="dataforseo", budget="1"):
        self.selected()
        paid.authorize(self.data, provider=provider, budget=budget, message="允许该组选词付费查量，总预算" + budget + "美元")
        self.store.save(self.data)
        return self.data

    def evidence(self, eid, kind="user_problem", **kwargs):
        artifact = self.store.artifact("fixture-only", {"fixture": "synthetic test record, not actual research"})
        return {"id": eid, "source_type": kind, "group_ids": ["G001"],
                "url": "https://example.com/test-fixture", "artifact": artifact,
                "source_date": None, "retrieved_at": "2026-11-30T12:00:00+00:00",
                "read_status": "full", "observation": "仅用于测试字段关联，不是市场证据。", **kwargs}

    def test_first_round_stops_without_verification_or_payment(self):
        self.assertEqual(self.data["phase"], "awaiting_selection")
        self.assertIsNone(self.data["selection"])
        self.assertEqual(self.data["payment"]["mode"], "free")
        self.assertTrue(all(urlsplit(url).hostname == "suggestqueries.google.com" for url, _ in self.client.calls))
        self.assertEqual(self.data["signals"], {})
        self.assertTrue((self.store.root / "keywords.html").exists())

    def test_all_candidates_retained_and_offtopic_flagged(self):
        rows = {r["keyword"]: r for r in self.data["keywords"]}
        self.assertFalse(rows["youtube music free"]["relevant"])
        self.assertTrue(rows["youtube captions downloader"]["relevant"])
        self.assertFalse(rows["youtube transcript"]["observed"])
        self.assertIsNone(rows["youtube transcript extractor"]["monthly_volume"])

    def test_specialized_group_requires_its_task_modifier(self):
        with tempfile.TemporaryDirectory() as directory:
            data = create_run(RunStore(directory), self.client, prompt="测试分组边界", seeds=[
                "youtube transcript", "youtube subtitle downloader", "youtube transcript api", "youtube transcript without subtitles"])
        rows = {r["keyword"]: r for r in data["keywords"]}
        self.assertIn("G003", rows["youtube transcript api free"]["group_ids"])
        self.assertNotIn("G003", rows["youtube transcript extractor"]["group_ids"])
        self.assertNotIn("G002", rows["youtube transcript api free"]["group_ids"])
        self.assertNotIn("G004", rows["youtube transcript extractor"]["group_ids"])

    def test_free_intent_does_not_imply_payment(self):
        self.assertEqual(classify("youtube transcript free"), "免费工具需求")
        self.assertEqual(classify("youtube transcript api free"), "API与自动化")
        self.assertFalse(is_relevant("youtube music free", "youtube transcript"))

    def test_raw_queries_are_preserved(self):
        self.assertTrue(all(self.store.local_file(q["artifact"]).exists() for q in self.data["queries"]))
        first = read_json(self.store.root / self.data["queries"][0]["artifact"])
        self.assertIn("data", first)
        self.assertIn("retrieved_at", first)

    def test_existing_run_cannot_be_overwritten(self):
        with self.assertRaises(WorkflowError):
            create_run(self.store, self.client, prompt="other", seeds=["other"])

    def test_before_user_selection_verification_and_paid_are_blocked(self):
        before = len(self.client.calls)
        with self.assertRaises(WorkflowError):
            verify_free(self.data, self.store, self.client)
        with patch("kwresearch.paid.credentials") as creds:
            with self.assertRaises(WorkflowError):
                paid.paid_metrics(self.data, self.store, self.client)
            creds.assert_not_called()
        self.assertEqual(before, len(self.client.calls))

    def test_selection_requires_message_and_existing_group(self):
        with self.assertRaises(WorkflowError):
            select_groups(self.data, ["G001"], " ")
        with self.assertRaises(WorkflowError):
            select_groups(self.data, ["G999"], "继续")

    def test_free_verification_never_reads_credentials(self):
        self.selected()
        with patch("kwresearch.paid.credentials") as creds:
            verify_free(self.data, self.store, self.client, domain_limit=1)
            creds.assert_not_called()
        self.assertEqual(self.data["phase"], "verified")
        self.assertTrue((self.store.root / "research-plan.json").exists())
        self.assertFalse(any(urlsplit(url).hostname in ("api.dataforseo.com", "api.glasser.ai") for url, _ in self.client.calls))
        self.assertEqual(paid.accounting(self.data)["spent_usd"], "0")

    def test_new_selection_revokes_paid_scope(self):
        self.authorized()
        select_groups(self.data, ["G002"], "改成只验证第二组")
        with self.assertRaises(WorkflowError):
            paid.gate(self.data)
        self.assertEqual(self.data["payment"]["mode"], "free")

    def test_paid_budget_blocks_before_credentials_and_network(self):
        self.authorized(budget="0.09")
        before = len(self.client.calls)
        with patch("kwresearch.paid.credentials") as creds:
            with self.assertRaises(WorkflowError):
                paid.paid_metrics(self.data, self.store, self.client, reserve_usd="0.10")
            creds.assert_not_called()
        self.assertEqual(before, len(self.client.calls))

    def test_paid_success_keeps_real_zero_and_reuses_same_result(self):
        self.authorized()
        with patch("kwresearch.paid.credentials", return_value={"Authorization": "fixture"}):
            first = paid.paid_metrics(self.data, self.store, self.client)
            count = len(self.client.calls)
            second = paid.paid_metrics(self.data, self.store, self.client)
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(count, len(self.client.calls))
        self.assertEqual(first["metrics"]["youtube transcript extractor"]["monthly_volume"], 0)
        self.assertEqual(first["metrics"]["youtube transcript api free"]["monthly_volume"], None)
        self.assertEqual(paid.accounting(self.data)["spent_usd"], "0.09")

    def test_volume_permission_does_not_authorize_overview(self):
        self.authorized()
        before = len(self.client.calls)
        with self.assertRaises(WorkflowError):
            paid.paid_metrics(self.data, self.store, self.client, kind="overview")
        self.assertEqual(before, len(self.client.calls))

    def test_missing_vendor_cost_stays_reserved(self):
        self.authorized()
        response = volume_response()
        del response["cost"]
        with patch("kwresearch.paid.credentials", return_value={}):
            with self.assertRaises(WorkflowError):
                paid.paid_metrics(self.data, self.store, FakeClient(paid_data=response))
        self.assertEqual(paid.accounting(self.store.load())["reserved_usd"], "0.10")

    def test_uncertain_charge_survives_restart_and_prevents_resend(self):
        self.authorized()
        client = FakeClient(failure=True)
        with patch("kwresearch.paid.credentials", return_value={}):
            with self.assertRaises(WorkflowError):
                paid.paid_metrics(self.data, self.store, client)
        restarted = self.store.load()
        self.assertEqual(restarted["payment"]["ledger"][0]["status"], "uncertain")
        self.assertEqual(paid.accounting(restarted)["reserved_usd"], "0.10")
        count = len(client.calls)
        with self.assertRaises(WorkflowError):
            paid.paid_metrics(restarted, self.store, client)
        self.assertEqual(count, len(client.calls))

    def test_paid_vendor_error_still_records_charge(self):
        self.authorized()
        client = FakeClient(paid_data={"status_code": 20000, "cost": "0.09", "tasks": [{"status_code": 50000}]})
        with patch("kwresearch.paid.credentials", return_value={}):
            with self.assertRaises(WorkflowError):
                paid.paid_metrics(self.data, self.store, client)
        self.assertEqual(paid.accounting(self.store.load())["spent_usd"], "0.09")

    def test_vendor_overcharge_turns_off_future_paid_requests(self):
        self.authorized()
        with patch("kwresearch.paid.credentials", return_value={}):
            paid.paid_metrics(self.data, self.store, FakeClient(paid_data=volume_response(cost="0.15")))
        self.assertEqual(self.data["payment"]["mode"], "free")
        self.assertEqual(paid.accounting(self.data)["spent_usd"], "0.15")

    def test_glasser_uses_inspected_shape_and_idempotency_key(self):
        self.authorized("glasser")
        client = FakeClient()
        with patch("kwresearch.paid.credentials", return_value={}):
            paid.paid_metrics(self.data, self.store, client)
        runs = [kwargs for url, kwargs in client.calls if url.endswith("/runs")]
        self.assertEqual(len(runs), 1)
        self.assertIsInstance(runs[0]["payload"]["input"], dict)
        self.assertEqual(runs[0]["headers"]["Idempotency-Key"], self.data["payment"]["ledger"][0]["id"])

    def test_unknown_or_excessive_glasser_price_never_creates_run(self):
        for quote in (None, "0.50"):
            with self.subTest(quote=quote):
                data = copy.deepcopy(self.data)
                select_groups(data, ["G001"], "免费选词")
                paid.authorize(data, provider="glasser", budget="1", message="允许1美元")
                client = FakeClient(quote=quote)
                with patch("kwresearch.paid.credentials", return_value={}):
                    with self.assertRaises(WorkflowError):
                        paid.paid_metrics(data, self.store, client)
                self.assertFalse(any(url.endswith("/runs") for url, _ in client.calls))
                self.assertEqual(paid.accounting(data)["reserved_usd"], "0")

    def test_nonfinite_or_negative_money_rejected(self):
        for value in ("NaN", "Infinity", "-1", True, None):
            with self.subTest(value=value), self.assertRaises(WorkflowError):
                paid.money(value)

    def test_transport_blocks_paid_hosts_even_if_keys_exist(self):
        with patch.dict("os.environ", {"DATAFORSEO_LOGIN": "fixture", "GLASSER_API_KEY": "fixture"}):
            client = HttpClient()
            for url in ("https://api.dataforseo.com/v3/test", "https://api.glasser.ai/v1/runs"):
                with self.assertRaises(WorkflowError):
                    client.request(url, payload={})
        with self.assertRaises(WorkflowError):
            client.request("https://unknown.example.com/")

    def test_missing_evidence_cannot_support_a_recommendation(self):
        self.selected()
        template = evidence_template(self.data)
        self.assertEqual(decision(template["assessments"][0]), "证据不足")
        template["assessments"][0]["checks"]["demand"].update(status="supported", evidence_ids=["missing"])
        with self.assertRaises(WorkflowError):
            merge_bundle(self.data, template, self.store)

    def test_synthetic_or_excerpt_cannot_prove_real_demand(self):
        self.selected()
        for attrs in ({"source_type": "synthetic"}, {"read_status": "excerpt_only"}):
            template = evidence_template(self.data)
            template["evidence"] = [self.evidence("E1", **attrs)]
            template["assessments"][0]["checks"]["demand"].update(status="supported", evidence_ids=["E1"])
            with self.subTest(attrs=attrs), self.assertRaises(WorkflowError):
                merge_bundle(self.data, template, self.store)

    def test_price_page_cannot_prove_demand(self):
        self.selected()
        template = evidence_template(self.data)
        template["evidence"] = [self.evidence("E1", "official_pricing")]
        template["assessments"][0]["checks"]["demand"].update(status="supported", evidence_ids=["E1"])
        with self.assertRaises(WorkflowError):
            merge_bundle(self.data, template, self.store)

    def test_full_evidence_requires_local_artifact_and_tampering_is_detected(self):
        self.selected()
        e = self.evidence("E1")
        data = merge_bundle(self.data, {"evidence": [e]}, self.store)
        self.assertEqual(audit(data, self.store), [])
        (self.store.root / e["artifact"]).write_text("changed", encoding="utf-8")
        self.assertTrue(audit(data, self.store))
        e["artifact"] = "../outside.json"
        with self.assertRaises(WorkflowError):
            merge_bundle(self.data, {"evidence": [e]}, self.store)

    def test_real_source_and_refutation_are_distinct_from_unknown(self):
        self.selected()
        bundle = evidence_template(self.data)
        bundle["evidence"] = [self.evidence("E1")]
        bundle["assessments"][0]["checks"]["demand"].update(status="refuted", reason="仅为测试反证规则", evidence_ids=["E1"])
        data = merge_bundle(self.data, bundle, self.store)
        self.assertEqual(decision(data["assessments"][0]), "暂不建议做")

    def test_search_api_ranks_cannot_be_imported_as_browser(self):
        self.selected()
        e = self.evidence("E1", "browser_serp", collection_method="search_api", query="youtube transcript", market="US", language="en", results=[{"position": 1, "url": "https://example.com"}])
        with self.assertRaises(WorkflowError):
            merge_bundle(self.data, {"evidence": [e]}, self.store)

    def test_complete_evidence_only_recommends_small_validation(self):
        self.selected()
        bundle = evidence_template(self.data)
        bundle["evidence"] = [self.evidence("E1"), self.evidence("E2", "official_product"),
            self.evidence("E3", "browser_serp", collection_method="browser", query="youtube transcript", market="US", language="en", complete=True, results=[{"position": 1, "url": "https://example.com"}]),
            self.evidence("E4", "official_pricing"), self.evidence("E5", "technical_doc")]
        for check, eid in zip(bundle["assessments"][0]["checks"].values(), ("E1", "E2", "E3", "E4", "E5")):
            check.update(status="supported", reason="仅测试关联规则", evidence_ids=[eid])
        data = merge_bundle(self.data, bundle, self.store)
        self.assertEqual(decision(data["assessments"][0]), "值得做下一步小验证")
        self.assertEqual(audit(data, self.store), [])

    def test_free_volume_range_remains_a_range(self):
        self.selected()
        e = self.evidence("E1", "keyword_metric", keyword="youtube transcript extractor", market="US", basis="free_tool_range", monthly_volume_range="100-999", monthly_volume=None)
        data = merge_bundle(self.data, {"evidence": [e]}, self.store)
        row = next(r for r in data["keywords"] if r["keyword"] == e["keyword"])
        self.assertIsNone(row["monthly_volume"])
        self.assertEqual(row["monthly_volume_range"], "100-999")
        e["basis"], e["monthly_volume"] = "trend_relative", 100
        with self.assertRaises(WorkflowError):
            merge_bundle(self.data, {"evidence": [e]}, self.store)

    def test_html_and_csv_do_not_execute_external_strings(self):
        self.data["prompt"] = '</script><script>alert("fixture")</script>'
        self.data["keywords"][0]["keyword"] = '=HYPERLINK("https://example.com")'
        export_reports(self.data, self.store)
        output = (self.store.root / "keywords.html").read_text(encoding="utf-8")
        self.assertNotIn('</script><script>alert("fixture")', output)
        self.assertEqual(csv_cell("=1+1"), "'=1+1")

    def test_run_lock_prevents_concurrent_writers(self):
        with self.store.lock():
            with self.assertRaises(WorkflowError):
                with self.store.lock():
                    pass

    def test_cli_default_flow_and_resume_status(self):
        with patch("sys.stdout", new_callable=io.StringIO), patch("kwresearch.cli.HttpClient", return_value=self.client):
            self.assertEqual(main(["verify", "--run", self.temp.name]), 1)
            self.assertEqual(main(["select", "--run", self.temp.name, "--groups", "G001", "--message", "验证第一组，只免费"]), 0)
            self.assertEqual(main(["verify", "--run", self.temp.name, "--domain-limit", "0", "--no-github"]), 0)
            self.assertEqual(main(["check", "--run", self.temp.name]), 0)
            self.assertEqual(main(["status", "--run", self.temp.name]), 0)

    def test_future_domain_date_is_not_a_new_site(self):
        signal = domain_signal(FakeClient(), "example.com", self.store, today=date(2020, 1, 1))
        self.assertIsNone(signal["age_days"])
        self.assertFalse(signal["new_within_year"])

    def test_github_failure_is_unknown_not_zero(self):
        class Failure:
            def request(self, url):
                return {"url": url, "retrieved_at": "2026-11-30", "status": "unavailable", "data": None, "http_status": 403, "error": "http_403"}
        result = github_signal(Failure(), "test", self.store)
        self.assertIsNone(result["total_repos"])
        self.assertIsNone(result["recent_share_pct"])

    def test_malformed_rdap_is_unknown_not_registered(self):
        class Malformed:
            def request(self, url):
                return {"url": url, "retrieved_at": "2026-11-30", "status": "ok", "data": {"events": [None, "invalid"]}, "http_status": 200, "error": None}
        result = domain_signal(Malformed(), "example.com", self.store)
        self.assertEqual(result["status"], "unknown")

    def test_billing_reconciliation_does_not_send_another_request(self):
        self.authorized()
        client = FakeClient(failure=True)
        with patch("kwresearch.paid.credentials", return_value={}):
            with self.assertRaises(WorkflowError):
                paid.paid_metrics(self.data, self.store, client)
        data = self.store.load()
        receipt = self.store.artifact("billing-fixture", {"fixture_only": True, "charge_usd": "0.09"})
        count = len(client.calls)
        paid.reconcile(data, self.store, entry_id=data["payment"]["ledger"][0]["id"], actual_usd="0.09", receipt=receipt, message="仅为测试核对，不是真实账单")
        self.assertEqual(count, len(client.calls))
        self.assertEqual(paid.accounting(data)["reserved_usd"], "0")
        self.assertEqual(paid.accounting(data)["spent_usd"], "0.09")


if __name__ == "__main__":
    unittest.main()
