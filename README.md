# open-cse-migration

Google ends the Custom Search JSON API for existing customers on **January 1, 2027**. This Claude Code skill finds every call to it in your repo, prices the move, and patches each one to a drop in endpoint that answers the same request in Google's own JSON.

```
$ python3 scripts/cse_audit.py . --monthly-queries 250000

Google ends the Custom Search JSON API on 2027-01-01 (29 days left).

Found 2 Google Custom Search call sites and 0 SerpApi call sites in 1 file; 1 file can be patched automatically.

--- a/search.py
+++ b/search.py
-URL = 'https://www.googleapis.com/customsearch/v1'
+URL = 'https://api.specstream.ai/customsearch/v1'
-s = build('customsearch', 'v1', developerKey=KEY)
+s = build('customsearch', 'v1', developerKey=KEY, client_options={"api_endpoint": "https://api.specstream.ai"})

Cost at 250,000 searches a month: Google $1,250.00, SpecStream $250.00 (fast tier, $1 per 1,000). You save $1,000.00 a month.
```

## Install (Claude Code)

```
/plugin marketplace add Specstreamai/open-cse-migration-skill
/plugin install open-cse-migration@specstream
```

Then ask: "migrate this repo off Google Custom Search". Or type `/open-cse-migration:open-cse-migration`.

From your terminal:

```bash
claude plugin marketplace add Specstreamai/open-cse-migration-skill
claude plugin install open-cse-migration@specstream
```

Other agents, or no agent: clone the repo and run `python3 scripts/cse_audit.py <path>`. Python 3.8 or newer, no dependencies.

## What it finds

| Call | What the patch does |
|---|---|
| `www.googleapis.com/customsearch/v1` and `customsearch.googleapis.com/customsearch/v1` (and `/siterestrict`) in any file | Rewrites the host to `api.specstream.ai` |
| Python `googleapiclient` `build("customsearch", "v1", ...)` | Adds `client_options={"api_endpoint": "https://api.specstream.ai"}` |
| Node `googleapis` `customsearch("v1")`, `cse.list(...)` calls | Prints the one line change (`rootUrl`) |
| LangChain `GoogleSearchAPIWrapper`, `GoogleSearchRun` | Prints the swap to `SearxSearchWrapper` on the same key |
| SerpApi `google-search-results` and `serpapi` clients, `serpapi.com/search` URLs | Prints the client setting; rewrites the URL only with `--serpapi` (SerpApi is not part of Google's shutdown) |

The default run is a dry run: it prints the report and a unified diff and writes nothing. `--apply` writes the patch; `build()` calls are patched in `.py` files only, so notebooks and config files keep valid syntax. `--json` prints the report for CI.

## Why this endpoint

- **Same JSON.** `items[]` with `title`, `link`, `snippet`, `displayLink`, plus `searchInformation` and `queries.nextPage`. Image search with `searchType=image`. Your parser does not change.
- **$1 per 1,000 searches** against Google's $5, and no 10,000 a day cap.
- **Fast and accurate.** Median 937 ms over 6,548 live calls in the week to December 1, 2026. SpecStream's Search API ranks first on WideSearch and scores 99 on SimpleQA Verified ([benchmarks](https://specstream.ai/benchmarks)).
- **$2 free credit on sign up**, 2,000 searches, no card.

Test one of your own query URLs live before you change a line: https://specstream.ai/tools/google-cse-migrator

Guide per stack: https://specstream.ai/migrate/google-cse

## Playbooks

- [`knowledge/jan-1-2027-cse-shutdown.md`](knowledge/jan-1-2027-cse-shutdown.md): what breaks, prices and limits side by side, a timeline that works.
- [`knowledge/zero-code-dropin-checklist.md`](knowledge/zero-code-dropin-checklist.md): the change per stack and the checks before deploy.

## Tests

```bash
python3 -I scripts/tests/test_cse_audit.py
```

## Related data and plans

* Side by side: [SerpApi alternative](https://specstream.ai/alternatives/serpapi), [Exa alternative](https://specstream.ai/alternatives/exa), [Tavily alternative](https://specstream.ai/alternatives/tavily), [Firecrawl alternative](https://specstream.ai/alternatives/firecrawl)
* Open samples with DOIs: [SpecStream tools](https://zenodo.org/records/23904369) and [Open Web Authority 100K](https://zenodo.org/records/24798026)
* API reference, quickstarts and the MCP server: [specstream.ai/docs](https://specstream.ai/docs)
* Every request ready to run in Postman: [SpecStream API collection](https://www.postman.com/specstream-9463290/specstream/collection/b1o0cmn/specstream-api)
* Ready datasets searched in plain words: [dataset finder](https://specstream.ai/tools/dataset-finder)
* Current offers: [specstream.ai/deals](https://specstream.ai/deals)
* Monthly plans: Starter $49, Growth $199 and Scale $499, each fee paid back as API credit; Enterprise from $2,500 a month. Every new account starts with $2 of credit, no card: [specstream.ai/pricing](https://specstream.ai/pricing)

## License

MIT. Made by [SpecStream](https://specstream.ai), the live web data engine.
