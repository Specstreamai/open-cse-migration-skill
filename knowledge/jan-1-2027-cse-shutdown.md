# Google Custom Search JSON API shutdown: January 1, 2027

## What happens

Google closed the Custom Search JSON API to new customers and ends it for existing customers on January 1, 2027. From that day every call to these addresses stops returning results:

- `https://www.googleapis.com/customsearch/v1`
- `https://customsearch.googleapis.com/customsearch/v1`
- the `/customsearch/v1/siterestrict` variant
- every client library built on them: `googleapiclient` `build("customsearch", "v1")`, Node `googleapis` `customsearch("v1")`, LangChain `GoogleSearchAPIWrapper` and `GoogleSearchRun`, and the many wrappers that call these underneath

Nothing in the request changes on the day: the call simply fails, so code that does not check status codes returns empty results without an error.

## Where you stand today

| | Google Custom Search JSON API | SpecStream drop in |
|---|---|---|
| Address | `www.googleapis.com/customsearch/v1` | `api.specstream.ai/customsearch/v1` |
| Response | Google JSON | Google JSON, same fields |
| Price | $5 per 1,000 queries | $1 per 1,000 searches |
| Daily cap | 10,000 queries a day | none; 1,800 a minute on a new account, more on paid plans |
| Results per call | up to 10, `start` up to 91 | up to 10 per page, any page |
| Image search | `searchType=image` | `searchType=image` |
| After January 1, 2027 | ends | runs |

At 100,000 searches a month the bill goes from $500 to $100. At 1,000,000 a month Google could not serve the volume at all (10,000 a day is about 300,000 a month); the drop in costs $1,000.

## The engine behind the drop in

The drop in runs SpecStream's fast web search on the live web and its own index of the web at once, with a median of 937 ms over 6,548 live calls in the week to December 1, 2026. SpecStream's Search API ranks first on WideSearch and scores 99 on SimpleQA Verified; scores and method at https://specstream.ai/benchmarks.

## Timeline that works

1. Today: run `scripts/cse_audit.py` on each repo that calls search. It takes seconds.
2. Same day: get a key (free $2 credit, no card) at https://specstream.ai/tools/google-cse-migrator and test one of your own query URLs there.
3. Next deploy: apply the patch, swap the key in your secret store, ship.
4. Keep the Google key until your logs show no calls to `googleapis.com/customsearch`, then delete it.

Guide per stack: https://specstream.ai/migrate/google-cse
