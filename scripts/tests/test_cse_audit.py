"""Tests for cse_audit.py. Run: python3 -I scripts/tests/test_cse_audit.py"""
import datetime
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import cse_audit as ca  # noqa: E402

PY_REQUESTS = (
    "import requests\n"
    "URL = 'https://www.googleapis.com/customsearch/v1'\n"
    "r = requests.get(URL, params={'key': KEY, 'cx': CX, 'q': q})\n"
)
PY_CLIENT = (
    "from googleapiclient.discovery import build\n"
    "service = build('customsearch', 'v1', developerKey=KEY)\n"
    "res = service.cse().list(q=q, cx=CX).execute()\n"
)
PY_CLIENT_MULTILINE = (
    "service = build(\n"
    "    \"customsearch\",\n"
    "    \"v1\",\n"
    "    developerKey=os.environ[\"KEY\"],\n"
    ")\n"
)
JS_FETCH = "const u = `https://customsearch.googleapis.com/customsearch/v1/siterestrict?q=${q}`;\n"
SERP = "from serpapi import GoogleSearch\nsearch = GoogleSearch({'q': q, 'api_key': K})\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="cse_audit_test_")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def readb(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def write(self, rel, text):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        return path


class RewriteTests(unittest.TestCase):
    def test_www_host_rewritten(self):
        out = ca.rewrite_text(PY_REQUESTS)
        self.assertIn("https://api.specstream.ai/customsearch/v1'", out)
        self.assertNotIn("googleapis.com", out)

    def test_customsearch_host_and_siterestrict_path_kept(self):
        out = ca.rewrite_text(JS_FETCH)
        self.assertIn("https://api.specstream.ai/customsearch/v1/siterestrict?q=", out)

    def test_rewrite_is_idempotent(self):
        once = ca.rewrite_text(PY_REQUESTS + PY_CLIENT + PY_CLIENT_MULTILINE)
        self.assertEqual(ca.rewrite_text(once), once)

    def test_build_call_gets_client_options(self):
        out = ca.rewrite_text(PY_CLIENT)
        self.assertIn(
            "build('customsearch', 'v1', developerKey=KEY, "
            "client_options={\"api_endpoint\": \"https://api.specstream.ai\"})", out)

    def test_multiline_build_with_trailing_comma(self):
        out = ca.rewrite_text(PY_CLIENT_MULTILINE)
        self.assertIn("developerKey=os.environ[\"KEY\"], client_options=", out)
        self.assertEqual(out.count("client_options"), 1)
        compile(out, "<patched>", "exec")

    def test_build_with_client_options_left_alone(self):
        src = "s = build('customsearch', 'v1', client_options={'api_endpoint': X})\n"
        self.assertEqual(ca.rewrite_text(src), src)

    def test_other_google_apis_untouched(self):
        src = "u = 'https://www.googleapis.com/youtube/v3/search'\nb = build('drive', 'v3')\n"
        self.assertEqual(ca.rewrite_text(src), src)

    def test_serpapi_url_untouched_by_default(self):
        src = "u = 'https://serpapi.com/search.json?engine=google'\n"
        self.assertEqual(ca.rewrite_text(src), src)

    def test_serpapi_url_rewritten_when_asked(self):
        out = ca.rewrite_text("u = 'https://serpapi.com/search.json?engine=google'\n", serpapi=True)
        self.assertIn("https://api.specstream.ai/serpapi/search.json?engine=google", out)

    def test_serpapi_doc_link_not_matched(self):
        self.assertEqual(ca.scan_text("see https://serpapi.com/search-api for docs"), [])

    def test_build_with_comment_left_alone(self):
        src = "s = build('customsearch', 'v1',  # don't touch\n    developerKey=KEY)\n"
        self.assertEqual(ca.rewrite_text(src), src)


class ScanTests(Base):
    def test_dry_run_writes_nothing(self):
        path = self.write("app/search.py", PY_REQUESTS)
        before = self.readb(path)
        report = ca.scan(self.dir)
        self.assertEqual(self.readb(path), before)
        self.assertFalse(report["applied"])
        self.assertIn("+URL = 'https://api.specstream.ai/customsearch/v1'", report["files"][0]["diff"])

    def test_apply_writes_patch(self):
        path = self.write("app/search.py", PY_REQUESTS + PY_CLIENT)
        report = ca.scan(self.dir, apply=True)
        text = self.readb(path).decode("utf-8")
        self.assertNotIn("googleapis.com/customsearch", text)
        self.assertIn("client_options", text)
        self.assertEqual(report["summary"]["files_patchable"], 1)

    def test_finds_kinds_and_counts(self):
        self.write("a.py", PY_REQUESTS + PY_CLIENT)
        self.write("web/b.ts", JS_FETCH + "const s = google.customsearch('v1');\n")
        self.write("requirements.txt", "requests==2.32.3\ngoogle-search-results==2.4.2\n")
        self.write("c.py", SERP)
        kinds = {x["kind"] for f in ca.scan(self.dir)["files"] for x in f["findings"]}
        self.assertTrue({"cse-endpoint", "python-googleapiclient", "cse-client-call",
                         "node-googleapis", "serpapi-google-search-results"} <= kinds)
        s = ca.scan(self.dir)["summary"]
        self.assertEqual(s["files"], 4)
        self.assertGreaterEqual(s["serpapi"], 2)

    def test_notebook_stays_valid_json(self):
        nb = {"cells": [{"cell_type": "code", "metadata": {}, "outputs": [], "execution_count": None,
                         "source": [PY_REQUESTS, PY_CLIENT]}],
              "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
        path = self.write("nb.ipynb", json.dumps(nb, indent=1))
        ca.scan(self.dir, apply=True)
        data = json.loads(self.readb(path).decode("utf-8"))
        joined = "".join(data["cells"][0]["source"])
        self.assertIn("https://api.specstream.ai/customsearch/v1", joined)
        self.assertNotIn("client_options", joined)

    def test_skips_node_modules(self):
        self.write("node_modules/x/index.js", JS_FETCH)
        self.assertEqual(ca.scan(self.dir)["summary"]["files"], 0)

    def test_langchain_wrapper_reported(self):
        self.write("agent.py", "from langchain_google_community import GoogleSearchAPIWrapper\n")
        f = ca.scan(self.dir)["files"][0]["findings"][0]
        self.assertEqual(f["kind"], "langchain-google-search")
        self.assertIn("searxng", f["fix"])


class CostAndReportTests(Base):
    def test_cost_math(self):
        c = ca.cost(100_000)
        self.assertEqual((c["google_usd"], c["specstream_usd"], c["saving_usd"]), (500.0, 100.0, 400.0))
        self.assertTrue(c["google_allowed"])
        self.assertEqual(c["free_credit_searches"], 2000)

    def test_cost_over_google_daily_cap(self):
        self.assertFalse(ca.cost(1_000_000)["google_allowed"])
        self.assertTrue(ca.cost(300_000)["google_allowed"])

    def test_days_left(self):
        self.assertEqual(ca.days_left(datetime.date(2026, 12, 3)), 29)
        self.assertEqual(ca.days_left(datetime.date(2027, 1, 1)), 0)

    def test_report_ends_with_links(self):
        self.write("a.py", PY_REQUESTS)
        out = ca.render(ca.scan(self.dir, monthly_queries=250_000))
        last = out.strip().splitlines()[-2:]
        self.assertIn(ca.MIGRATOR_URL, last[0])
        self.assertIn(ca.GUIDE_URL, last[1])
        self.assertIn("You save $1,000.00 a month", out)
        self.assertNotIn("—", out)

    def test_json_cli(self):
        self.write("a.py", PY_REQUESTS)
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = ca.main([self.dir, "--json", "--monthly-queries", "10000"])
        self.assertEqual(code, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["cost"]["saving_usd"], 40.0)
        self.assertEqual(data["summary"]["google_cse"], 1)

    def test_missing_path(self):
        self.assertEqual(ca.main([os.path.join(self.dir, "nope")]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
