#!/usr/bin/env python3
"""Audit a repo for Google Custom Search JSON API calls and patch them to a drop in endpoint.

Google ends the Custom Search JSON API for existing customers on January 1, 2027.
SpecStream answers the same request at https://api.specstream.ai/customsearch/v1 in
Google's own response shape (items[], searchInformation, queries.nextPage), so a client
moves by changing its host and its key.

The audit also finds SerpApi clients (the google-search-results package and the newer
serpapi package). They are not part of Google's shutdown; they are listed because the
same swap applies to them at https://api.specstream.ai/serpapi.

Usage:
    python3 cse_audit.py [PATH]                          dry run: report and diff, writes nothing
    python3 cse_audit.py [PATH] --monthly-queries 250000 price the move for your volume
    python3 cse_audit.py [PATH] --apply                  rewrite endpoint URLs and client calls
    python3 cse_audit.py [PATH] --json                   machine readable report

Python 3.8+ standard library only.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import difflib
import json
import os
import re
import sys

__version__ = "1.0.1"

NEW_HOST = "https://api.specstream.ai"
SERPAPI_HOST = NEW_HOST + "/serpapi"
SHUTDOWN = _dt.date(2027, 1, 1)

# Prices per 1,000 calls of up to 10 results, in USD.
GOOGLE_PER_1000 = 5.0
GOOGLE_DAILY_CAP = 10_000
SPECSTREAM_FAST_PER_1000 = 1.0
SPECSTREAM_FREE_CREDIT_USD = 2.0
SPECSTREAM_FREE_RPM = 1_800

MIGRATOR_URL = "https://specstream.ai/tools/google-cse-migrator"
GUIDE_URL = "https://specstream.ai/migrate/google-cse"

# A Google host and the Custom Search path in the same literal.
CSE_URL_RE = re.compile(
    r"(?P<scheme>https?://)(?P<host>www\.googleapis\.com|customsearch\.googleapis\.com)"
    r"(?P<path>/customsearch/v1(?:/siterestrict)?)\b"
)
SERPAPI_URL_RE = re.compile(r"https?://serpapi\.com(?P<path>/search(?:\.json)?)(?![\w-])")

# googleapiclient: build("customsearch", "v1", ...). Patched by adding client_options.
PY_BUILD_RE = re.compile(r"""\bbuild\(\s*(['"])customsearch\1""")
CLIENT_OPTIONS = '{"api_endpoint": "%s"}' % NEW_HOST

ADVICE = {
    "cse-endpoint": "Host swap to %s, same path and query, same JSON back." % NEW_HOST,
    "python-googleapiclient": (
        'Add client_options=%s to build(); the discovery client then calls '
        "%s/customsearch/v1 with the same parameters." % (CLIENT_OPTIONS, NEW_HOST)
    ),
    "node-googleapis": (
        "Pass rootUrl: '%s/' in the customsearch({ version: 'v1', rootUrl }) options, "
        "or call GET %s/customsearch/v1 directly." % (NEW_HOST, NEW_HOST)
    ),
    "cse-client-call": "Same request and response at %s/customsearch/v1." % NEW_HOST,
    "langchain-google-search": (
        "GoogleSearchAPIWrapper calls Custom Search through googleapiclient. Swap it for "
        'SearxSearchWrapper(searx_host="%s/searxng/<SPECSTREAM_KEY>/search"), see '
        "%s/langchain." % (NEW_HOST, GUIDE_URL)
    ),
    "serpapi-endpoint": ("Optional: host swap to %s, SerpApi's own response shape, with a SpecStream "
                         "key in api_key. Rewritten only with --serpapi." % SERPAPI_HOST),
    "serpapi-google-search-results": (
        'google-search-results (from serpapi import GoogleSearch): set GoogleSearch.BACKEND = '
        '"%s" once at startup and pass your SpecStream key as api_key.' % SERPAPI_HOST
    ),
    "serpapi-client": (
        'serpapi package: set client.BASE_DOMAIN = "%s" and pass your SpecStream key as '
        "api_key." % SERPAPI_HOST
    ),
}

LINE_PATTERNS = [
    ("python-googleapiclient", PY_BUILD_RE),
    ("node-googleapis", re.compile(r"\bcustomsearch\(\s*(?:['\"]v1['\"]|\{)")),
    ("cse-client-call", re.compile(r"\.cse\(\)\s*\.(?:list|siterestrict)\b|\bcse\.(?:list|siterestrict)\(")),
    ("langchain-google-search", re.compile(r"\bGoogleSearchAPIWrapper\b|\bGoogleSearchRun\b")),
    ("serpapi-google-search-results", re.compile(
        r"\bfrom\s+serpapi\s+import\s+GoogleSearch\b|^\s*google-search-results\b|"
        r"['\"]google-search-results(?:-nodejs)?['\"]")),
    ("serpapi-client", re.compile(r"\bserpapi\.Client\(")),
]
GOOGLE_KINDS = {"cse-endpoint", "python-googleapiclient", "node-googleapis",
                "cse-client-call", "langchain-google-search"}
PREFILTER = ("customsearch", "cse", "GoogleSearch", "serpapi", "google-search-results")

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", "__pycache__",
    "dist", "build", ".next", ".nuxt", "target", "vendor", ".tox", ".mypy_cache",
    ".pytest_cache", "site-packages", "bower_components", "coverage",
}
TEXT_EXTS = {
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rb", ".php", ".java",
    ".kt", ".kts", ".scala", ".cs", ".rs", ".swift", ".dart", ".sh", ".bash", ".zsh",
    ".ps1", ".r", ".jl", ".lua", ".pl", ".ex", ".exs", ".clj", ".vue", ".svelte",
    ".astro", ".html", ".htm", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".conf", ".env", ".properties", ".md", ".mdx", ".txt", ".ipynb", ".sql", ".tf",
    ".gs", ".c", ".cc", ".cpp", ".h", ".hpp", ".groovy", ".gradle", ".lock",
}
TEXT_NAMES = {"Dockerfile", "Makefile", "Procfile", "Pipfile", "requirements.txt"}
SKIP_NAMES = {"cse_audit.py", "test_cse_audit.py"}
MAX_BYTES = 2_000_000


def _close_paren(text: str, open_idx: int) -> int:
    """Index of the parenthesis closing the one at open_idx, skipping quoted strings."""
    depth, i, quote = 0, open_idx, None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def patch_build_calls(text: str) -> str:
    """Add client_options to each googleapiclient build("customsearch", ...) call. Idempotent."""
    out, pos = [], 0
    for m in PY_BUILD_RE.finditer(text):
        open_idx = text.index("(", m.start())
        close_idx = _close_paren(text, open_idx)
        if close_idx < 0 or close_idx < pos:
            continue
        call = text[open_idx:close_idx]
        if "client_options" in call or "api.specstream.ai" in call or "#" in call:
            continue
        body = call.rstrip()
        sep = " " if body.endswith(",") else ", "
        out.append(text[pos:open_idx] + body + sep + "client_options=" + CLIENT_OPTIONS)
        pos = close_idx
    out.append(text[pos:])
    return "".join(out)


def rewrite_text(text: str, python: bool = True, serpapi: bool = False) -> str:
    """Point Custom Search literals (and SerpApi ones with serpapi=True) at SpecStream. Idempotent.

    googleapiclient build() calls are patched only in Python source (python=True), so a notebook
    or a JSON file is never given raw Python inside a string.
    """
    text = CSE_URL_RE.sub(lambda m: NEW_HOST + m.group("path"), text)
    if serpapi:
        text = SERPAPI_URL_RE.sub(lambda m: SERPAPI_HOST + m.group("path"), text)
    return patch_build_calls(text) if python else text


def scan_text(text: str) -> list:
    """One finding per match: the line, the kind, what matched and the fix."""
    findings = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in CSE_URL_RE.finditer(line):
            findings.append({"line": lineno, "kind": "cse-endpoint", "match": m.group(0),
                             "fix": NEW_HOST + m.group("path")})
        for m in SERPAPI_URL_RE.finditer(line):
            findings.append({"line": lineno, "kind": "serpapi-endpoint", "match": m.group(0),
                             "fix": SERPAPI_HOST + m.group("path")})
        for kind, pattern in LINE_PATTERNS:
            if pattern.search(line):
                findings.append({"line": lineno, "kind": kind, "match": line.strip()[:160],
                                 "fix": ADVICE[kind]})
    return findings


def is_candidate(path: str) -> bool:
    name = os.path.basename(path)
    if name in SKIP_NAMES:
        return False
    if name in TEXT_NAMES or name.startswith(".env") or name.startswith("requirements"):
        return True
    return os.path.splitext(name)[1].lower() in TEXT_EXTS


def iter_files(root: str):
    if os.path.isfile(root):
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = os.path.join(dirpath, name)
            if is_candidate(path):
                yield path


def read_text(path: str):
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return None
        with open(path, "r", encoding="utf-8", newline="") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return None


def cost(monthly_queries: int) -> dict:
    """Monthly cost of the same volume on Google Custom Search and on SpecStream's fast tier."""
    n = max(0, int(monthly_queries))
    google = round(n / 1000 * GOOGLE_PER_1000, 2)
    specstream = round(n / 1000 * SPECSTREAM_FAST_PER_1000, 2)
    return {
        "monthly_queries": n,
        "google_usd": google,
        "specstream_usd": specstream,
        "saving_usd": round(google - specstream, 2),
        "google_allowed": n <= GOOGLE_DAILY_CAP * 30,
        "free_credit_searches": int(SPECSTREAM_FREE_CREDIT_USD / SPECSTREAM_FAST_PER_1000 * 1000),
    }


def days_left(today=None) -> int:
    return (SHUTDOWN - (today or _dt.date.today())).days


def scan(root: str, apply: bool = False, monthly_queries=None, today=None, serpapi: bool = False) -> dict:
    files = []
    for path in iter_files(root):
        text = read_text(path)
        if text is None or not any(word in text for word in PREFILTER):
            continue
        findings = scan_text(text)
        if not findings:
            continue
        new_text = rewrite_text(text, python=path.endswith(".py"), serpapi=serpapi)
        rel = os.path.relpath(path, root) if os.path.isdir(root) else os.path.basename(path)
        rel = rel.replace(os.sep, "/")
        diff = "".join(difflib.unified_diff(
            text.splitlines(True), new_text.splitlines(True),
            fromfile="a/" + rel, tofile="b/" + rel,
        ))
        if apply and new_text != text:
            with open(path, "w", encoding="utf-8", newline="") as fh:
                fh.write(new_text)
        files.append({"path": rel, "findings": findings, "diff": diff, "changed": new_text != text})
    kinds = [x["kind"] for f in files for x in f["findings"]]
    report = {
        "tool": "open-cse-migration", "version": __version__, "applied": apply,
        "shutdown": SHUTDOWN.isoformat(), "days_left": days_left(today),
        "summary": {
            "files": len(files),
            "google_cse": sum(1 for k in kinds if k in GOOGLE_KINDS),
            "serpapi": sum(1 for k in kinds if k not in GOOGLE_KINDS),
            "files_patchable": sum(1 for f in files if f["changed"]),
        },
        "files": files,
        "links": {"migrator": MIGRATOR_URL, "guide": GUIDE_URL},
    }
    if monthly_queries is not None:
        report["cost"] = cost(monthly_queries)
    return report


def _n(count: int, noun: str) -> str:
    return "%d %s%s" % (count, noun, "" if count == 1 else "s")


def _usd(x: float) -> str:
    return "${:,.2f}".format(x)


def render(report: dict) -> str:
    s = report["summary"]
    lines = [
        "open-cse-migration %s" % report["version"],
        "Google ends the Custom Search JSON API on %s (%d days left)."
        % (report["shutdown"], report["days_left"]),
        "",
        "Found %s and %s in %s; %s can be patched automatically." % (
            _n(s["google_cse"], "Google Custom Search call site"), _n(s["serpapi"], "SerpApi call site"),
            _n(s["files"], "file"), _n(s["files_patchable"], "file")),
    ]
    for f in report["files"]:
        lines.append("")
        lines.append(f["path"])
        for x in f["findings"]:
            lines.append("  line %d  %s  %s" % (x["line"], x["kind"], x["match"]))
            lines.append("    fix: %s" % x["fix"])
    diffs = [f["diff"] for f in report["files"] if f["diff"]]
    if diffs:
        lines += ["", "Patch (%s):" % ("applied" if report["applied"] else "dry run, nothing written; add --apply"), ""]
        lines.append("".join(diffs).rstrip("\n"))
    c = report.get("cost")
    lines.append("")
    if c:
        lines.append("Cost at %s searches a month: Google %s, SpecStream %s (fast tier, $1 per 1,000). "
                     "You save %s a month." % ("{:,}".format(c["monthly_queries"]), _usd(c["google_usd"]),
                                                _usd(c["specstream_usd"]), _usd(c["saving_usd"])))
        if not c["google_allowed"]:
            lines.append("Google caps Custom Search at 10,000 queries a day, so it could not serve "
                         "this volume; SpecStream has no daily cap.")
    else:
        lines.append("Cost: Google charges $5 per 1,000 queries with a 10,000 a day cap. SpecStream's "
                     "drop in runs at $1 per 1,000 with no daily cap. Add --monthly-queries N for your number.")
    if s["google_cse"] or s["serpapi"]:
        lines += [
            "",
            "Keys: use a SpecStream API key where the Google key was (key=, X-Goog-Api-Key or Bearer). "
            "cx is accepted and not needed. $2 free credit on sign up (2,000 fast searches), no card.",
        ]
    lines += [
        "",
        "Test the drop in live and get a key: %s" % MIGRATOR_URL,
        "Migration guide per stack: %s" % GUIDE_URL,
    ]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Find and patch Google Custom Search JSON API calls.")
    ap.add_argument("path", nargs="?", default=".", help="repo or file to scan (default: .)")
    ap.add_argument("--apply", action="store_true", help="write the patch (default is a dry run)")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    ap.add_argument("--serpapi", action="store_true",
                    help="also rewrite serpapi.com URLs (SerpApi is not part of Google's shutdown)")
    ap.add_argument("--monthly-queries", type=int, default=None, metavar="N",
                    help="searches a month, to price the move")
    ap.add_argument("--version", action="version", version=__version__)
    args = ap.parse_args(argv)
    if not os.path.exists(args.path):
        print("No such path: %s" % args.path, file=sys.stderr)
        return 2
    report = scan(args.path, apply=args.apply, monthly_queries=args.monthly_queries, serpapi=args.serpapi)
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
