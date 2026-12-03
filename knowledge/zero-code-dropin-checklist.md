# Zero code drop in checklist

The change in every stack is the host and the key. The request and the JSON you parse stay as they are.

## The change per stack

**curl or any HTTP client**

```
https://www.googleapis.com/customsearch/v1?key=GOOGLE_KEY&cx=CX&q=coffee
https://api.specstream.ai/customsearch/v1?key=SPECSTREAM_KEY&cx=CX&q=coffee
```

**Python, requests**

```python
URL = "https://api.specstream.ai/customsearch/v1"
r = requests.get(URL, params={"key": os.environ["SPECSTREAM_KEY"], "q": q, "num": 10})
```

**Python, googleapiclient**

```python
service = build(
    "customsearch", "v1",
    developerKey=os.environ["SPECSTREAM_KEY"],
    client_options={"api_endpoint": "https://api.specstream.ai"},
)
service.cse().list(q=q, cx=CX).execute()  # unchanged
```

**Node.js, googleapis**

```js
const customsearch = google.customsearch({ version: "v1", rootUrl: "https://api.specstream.ai/" });
await customsearch.cse.list({ auth: process.env.SPECSTREAM_KEY, cx, q });
```

**Go, net/http:** replace the base URL string with `https://api.specstream.ai/customsearch/v1`.

**LangChain:** `GoogleSearchAPIWrapper` calls Custom Search through `googleapiclient`. Swap it for `SearxSearchWrapper(searx_host="https://api.specstream.ai/searxng/<SPECSTREAM_KEY>/search")`. Full example: https://specstream.ai/migrate/google-cse/langchain

**SerpApi clients** (not part of Google's shutdown, same swap if you want the price): with `google-search-results` set `GoogleSearch.BACKEND = "https://api.specstream.ai/serpapi"`; with the newer `serpapi` package set `client.BASE_DOMAIN = "https://api.specstream.ai/serpapi"`. Pass your SpecStream key as `api_key`.

## Before you deploy

- [ ] `python3 -I scripts/cse_audit.py .` reports 0 Google Custom Search call sites left.
- [ ] The SpecStream key is in the same secret or env var the Google key used, and no key sits in the code.
- [ ] One real query from your logs returns `items[]` with `link` and `snippet` filled.
- [ ] Code that reads `queries.nextPage` still pages (it does: the field is returned whenever the page is full).
- [ ] Error handling reads the status code: the drop in answers 401 for a missing or wrong key and 429 with Retry-After when busy, in Google's error shape.
- [ ] Your logs show no calls to `googleapis.com/customsearch` after deploy.

Live tester: https://specstream.ai/tools/google-cse-migrator
