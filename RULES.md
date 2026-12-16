# jobs-scraper — Public Technical Rules

> Public-safe technical reference for jobs-scraper v1.6.0.
>
> This file documents scraper/runtime behaviour without embedding any package-author production Sheet IDs, worksheet IDs, service-account identities, private credential paths, or local-machine paths. User-owned Google configuration belongs in `.env`, never in this repository.

## 1. Scope and authority

The executable implementation remains authoritative:

- `sg_product_jobs.py`: scraper engine and direct CLI; owns the crawl orchestration, the title skip filter, JD enrichment, dedup, and Sheet row writes;
- `jobs_scraper/sources/<source>.py`: one adapter per active source, owning that source's URL building, list parsing, and JD fetching. The adapters hold no global state — the HTTP session and the sleep function are injected by the caller;
- `server.py`: legacy four-tool local STDIO MCP compatibility entrypoint;
- `server_v1_1.py`: current region-aware local STDIO MCP entrypoint;
- `job_tracker.py`: portable Job Tracker Sheet schema/bootstrap implementation;
- `region_policy.py` / `runtime_core.py`: region and runtime contracts shared by the MCP service layer;
- `jobs_scraper/mcp_services/`, `jobs_scraper/tracker/`: MCP orchestration and tracker modules;
- `SKIP.md`: the title-filter semantics authority (skip filter v8.5);
- `skills/jobs-scraper/SKILL.md`: Agent routing/write-boundary contract;
- `skills/jobs-scraper/references/JOB_TRACKER_SCHEMA.md`: exact A:AA tracker contract.

This document is a public engineering reference, not a place to store deployment-specific secrets or production targets.

## 2. Source set

Active sources:

| Source | CLI selector | Intake | Notes |
|---|---|---|---|
| LinkedIn | `linkedin` | Singapore (default) | `geoId` targeting; also usable for Taiwan via `--location Taiwan` |
| JobStreet | `jobstreet` | Singapore | GraphQL list + detail; no active HTML path |
| 104 | `104` / `onezerofour` | Taiwan | CLI aliases are equivalent; always writes TW-Raw |
| Cake | `cake` | Taiwan | Always writes TW-Raw; Taiwan-intake even for jobs physically outside Taiwan |

`jora` was removed from active sources on 2026-09-09 (`sg.jora.com` permanently closed, HTTP 410). Back-compat is retained only: the `JORA_BASE` constant, `build_e_formula("jora", ...)` branch, `parse_sheet_row_to_key` handling of the `Jora / Minimax` label and 32-hex URL form, and `LABEL_TO_GID["Jora / Minimax"]`, so historical rows and `seen_jds.jsonl` entries can still be dedup round-tripped.

Cake row `Location` preserves the actual Cake location. Singapore visa/sponsorship detection follows that actual job location first (source scope only as fallback), without changing the fixed Cake -> TW-Raw routing.

`_L6_SOURCES = {"onezerofour", "cake"}` is frozen: the source-specific extra-skip layer applies to these two sources only.

## 3. Source integrations

### LinkedIn

List endpoint:

```text
GET https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search
```

The implementation assembles query parameters with `urllib.parse.urlencode`, including:

- `keywords`
- `location`
- `geoId`
- `f_TPR`
- `sortBy=DD`
- `start`

LinkedIn Guest API pagination uses a 10-job page step (`start=0,10,20,...`).

Full-JD endpoint:

```text
GET https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}
```

No LinkedIn session cookie is required for these Guest API paths. Do not silently substitute Voyager/private endpoints that require authenticated cookies.

LinkedIn location targeting uses LinkedIn `geoId`.

Useful known direct-CLI examples:

| Location | geoId | location text |
|---|---:|---|
| Singapore | `102454443` | `Singapore` |
| Taiwan | `104187078` | `Taiwan` |
| China | `107388191` | `Shanghai` |

#### LinkedIn list-page rate-limit retry

`fetch_list_page` retries on HTTP 429, 5xx, and connection errors with a backoff ladder across several attempts, so a single page can sustain minutes of backoff. A non-429 4xx raises immediately as a caller bug.

Without this retry, a 429 on any list page propagates as an HTTPError and the caller aborts the entire list crawl, leaving long-range runs at a small fraction of their intended page coverage. The retry is what makes 14d/21d/30d coverage complete.

The ladder's length is the source's own (2026-12-08, v1.8.11) — see "A rate limit that outlives the ladder" below. The **list** ladder is 30/60/90/120/150 (6 attempts, up to 7.5 minutes for one page); the **JD** ladder stays 30/60/90 (4 attempts).

#### A rate limit that outlives the ladder (2026-12-08, v1.8.11)

The LinkedIn guest API sits behind a shared egress IP, so a list page can stay rate-limited for minutes — longer than the ladder was willing to wait.

The 30/60/90 ladder gave a page four attempts and three minutes. When that ran out, `fetch_list_page` raised, the engine printed `FAIL:` for that page, and the chunk's coverage came out incomplete. **A chunk whose coverage is incomplete is not marked done**, so the whole city was re-run in the next round. Measured on the 2026-12-08 30d China round: one page per chunk exhausted the ladder, and five of the six Shanghai/Shenzhen chunks were left marked unfinished — the rows were written, but the round reported gaps.

So the **list** ladder is now 30/60/90/120/150 — six attempts, seven and a half minutes of patience for one page — and it is read at call time, so a run can override it with `JOBS_SCRAPER_LINKEDIN_LIST_BACKOFF` (comma-separated seconds). A malformed or empty value falls back to the default: a broken environment variable must never shorten the ladder.

The other sources keep 30/60/90, and the LinkedIn **JD** fetch keeps it too: a JD failure is fail-closed and loses one row, which is not a coverage gap.

#### LinkedIn empty list page and JD retry (2026-11-21)

An empty list page is a legitimate answer, not a failure: LinkedIn returns 26 bytes (`<!DOCTYPE html>\n\n<!---->`) for "no results", and the crawl must not spend a retry ladder on it. Scrapling builds no root element for that body, so `page.css(...)` raises `AttributeError` — which used to end the page loop, the chunk and the whole run with zero rows written and a clean exit code. `parse_list_page` therefore treats a body it cannot root as **zero jobs**; the crawl's own empty-streak rule then decides the results are exhausted and moves on.

`fetch_jd` uses the same 30/60/90-second ladder across 4 attempts: a 429, a 5xx or a connection error is retried, any other 4xx is a caller bug and is not retried. A job whose JD never arrives has no JD text, and the Sheet writer skips such a row — so without this retry a throttled request did not fail the run, it made the posting disappear from it.

#### LinkedIn range page budgets (2026-11-22, re-measured 2026-11-23)

The per-range page budget in the LinkedIn adapter's `TIME_RANGES` is a **ceiling, not a target**. The crawl ends itself after two consecutive pages with no new posting (`empty_streak`), so a city with a small pool stops early and a wider budget costs it nothing.

A budget *below* the pool size truncates the crawl silently: the run reports success, and the postings past the budget are never seen. The budgets are therefore pinned to the **deepest measured pool per range across every known city** — measured against the live Guest API by walking the list API until it answered with an empty page (Shanghai geoId `107388191` on 2026-11-22, Singapore geoId `102454443` on 2026-11-23):

| Range | Time filter | Shanghai pool | Singapore pool | Page budget |
|---|---|---|---|---|
| `1h` | `r3600` | under 50 | ~10 | 8 |
| `24h` | `r86400` | ~100 | ~60 | 15 |
| `3d` | `r259200` | ~250 | ~200 | 35 |
| `7d` | `r604800` | ~400 | ~600 | 80 |
| `14d` | `r1209600` | ~290 | >900 | 100 (API ceiling) |
| `21d` | `r1814400` | ~300 | >900 | 100 (API ceiling) |
| `30d` | `r2592000` | ~700 | ~900–980 | 100 (API ceiling) |

The measurements are a floor: pools grow as postings are published, so every budget keeps headroom. The time filters themselves are unchanged, and an explicit `--max-pages` still overrides the default.

#### The Guest API pagination ceiling (2026-11-23)

`start=1000` answers **HTTP 400**, not an empty page (measured: `start=990` → 200 with an empty body, `start=1000` → 400). So 100 pages — 1000 postings — is the most a crawl can ever collect, and the budget for the long ranges is capped there rather than at a guess.

Two rules follow:

- **A non-429 4xx is raised immediately.** The adapter's docstring and the frozen contract both say a 4xx other than 429 is a caller bug and is not retried; the code used to call `raise_for_status()` inside the `try`, so the broad `except Exception` caught it and the page was retried four times (30+60+90s) before the crawl gave up. It now raises `FatalListPageError`, exactly like the JobStreet adapter.
- **Reaching the ceiling is an end, not a failure.** A crawl that asks for an unreachable page ends with what it collected, instead of aborting the chunk and making the supervisor read the FAIL as a coverage gap.

### JobStreet

JobStreet exposes a public GraphQL endpoint. The list API accepts a single keyword per request, so the integration issues one request per keyword and de-duplicates by `job_id` across keywords. JD text is retrieved from the GraphQL `jobDetails.job.content` field and converted to plain text.

HTML job pages are not a supported path.

#### JobStreet list transport: GraphQL `jobSearchV7` (2026-12-01)

The list side moved to GraphQL as well. The old REST list API (`https://sg.jobstreet.com/api/jobsearch/v5/search`) answers **403 for every request** — and not just for this crawler: a real browser gets 403 too, and the website's own pages no longer call it. That is an upstream change, not a local ban, so the REST path is gone rather than throttled.

The website now issues `POST`/`GET https://sg.jobstreet.com/graphql` with the `jobSearchV7` operation, and that is the list source:

- **GET works.** `query` and `variables` go in the query string, so the list page keeps using `session.get(...)` — the 30/60/90s retry ladder and the frozen fake-session contract are unchanged.
- **`filter.listedAt` needs a unit.** `"7"` is rejected by GraphQL (HTTP 400, `JobSearchV7ListedAtFilter scalar error`); `"7d"` is the accepted form. `TPR` still maps a range to a day count (`"7"`) and the GraphQL builder adds the `d`.
- **The payload shapes differ from REST.** `workTypeId` is a list (`["242"]` = full time); `workArrangements` is a list of `{id, label:{lang,text}}`, not the REST shape's `{data:[...]}`; `location` is an object with `displayName.text`, while REST used `locations[0].label`. `parse_list_page` reads both shapes, and `extract_total_count` reads the pool size from `totalCount` or `pagination.resultCount`.
- **The pools are smaller than the REST-era numbers.** Measured 2026-12-01 through GraphQL, `product manager` 7d ≈ 435 and `product lead` 7d ≈ 836. The `MAX_PAGES` budgets are unchanged and still cover them.
- The URL keeps `keywords` and `page` as echo parameters (GraphQL ignores them): the log stays readable and the test harness can still tell which (keyword, page) a request belongs to.
- The REST builder `build_list_url` and `sg_product_jobs.build_jobstreet_list_url` stay as they are: the v1.3.0 behaviour-equivalence freeze pins that URL contract. The live crawl uses `build_graphql_url`.

#### JobStreet detail requests go out as a browser would (2026-12-07)

The detail request carries no User-Agent of its own. It used to carry a hand-written
`Mozilla/5.0` — a UA token with no browser version — which overrode the impersonation
profile the HTTP client brings. Cloudflare reads that as a bot and answers the request
with its managed challenge: HTTP 403 and a "Just a moment..." page instead of the
posting.

The symptom is a silent zero, not an error. The list request travels as GET and kept
answering 200, so the crawl looked alive and every chunk reported success, while every
detail fetch was refused. A posting whose JD never arrives is skipped by the Sheet
writer, so the whole 2026-12-07 JobStreet round wrote **nothing** and still looked like
a complete run: eleven chunks, all `EXIT=0`, all `written: 0`.

Measured on 2026-12-07 through the same exit, same endpoint, same operation:

| Detail request | Answer |
|---|---|
| `User-Agent: Mozilla/5.0` (bare) | **403** Cloudflare challenge |
| full Chrome User-Agent | **200** with the posting's content |
| no User-Agent (impersonation profile) | **200** with the posting's content |

So the adapter sends `Accept` and `Content-Type` and lets the impersonation profile
provide the browser identity. This is the same rule the 104 adapter already follows
(§15.13 "a source-specific bot-protection requirement is part of the source's
contract"): a source that talks to a third party sends the request the way a browser
would, because a direct request is refused as well.

#### JobStreet list failure is not an empty pool (2026-12-01)

A list fetch that fails must never look like a pool that ran out. The 2026-12-01 7d run made this concrete: every one of the eleven JobStreet chunks printed "無資料，結束", exited 0, and was recorded as *pool 到底 / complete*, while the REST API had actually been answering 403 the whole time. The run looked successful and had collected nothing.

So:

- **A GraphQL error body is a failure, not an empty page.** GraphQL reports errors with HTTP 200 and an `errors` key; the list fetch treats that as a failed attempt and walks the retry ladder. Left alone it looks exactly like "this page has no postings" and the crawl soft-stops silently.
- **A failed keyword is reported.** `crawl_list` returns a `CrawlResult` — a list, plus `.failed_keywords`. The postings of the keywords that worked are kept (per-keyword failure isolation is unchanged), and the failed ones stay visible.
- **The engine exits non-zero when a keyword failed.** `crawl_jobstreet_list` raises `ListCrawlError` carrying the partial results; `main()` writes what it has and then exits 3. Exit 0 plus "無資料，結束" means *the pool ended* and the chunk may be marked complete; a non-zero exit means *the list could not be read*, so the supervisor retries the chunk instead of recording a coverage gap as complete.

Every JobStreet list page goes through the same 30/60/90s retry ladder as LinkedIn (four attempts in total). A 429, a 5xx, a connection error or a JSON decode error sleeps and retries instead of aborting the keyword crawl; any other 4xx is raised immediately because it is a caller bug, not transient network trouble. Without this ladder a single transient failure ended the crawl, and a failure on the very first page produced zero jobs — the run then printed "無資料，結束" and exited 0, so the caller saw a successful run that had collected nothing. Acceptance for a JobStreet run therefore has to check that the list crawl actually produced pages, not only that the process exited 0.

#### JobStreet range page budgets (2026-11-23)

The JobStreet adapter's `MAX_PAGES` is a ceiling in the same sense as LinkedIn's. The list API states its own totals, so one request per keyword per range is enough to size the budget. Measured in Singapore on 2026-11-23 (the pools grow every day — the seven-day pool for `product manager` went from 494 to 520 within the day, and the one-day window answers 2 postings in the morning and 181 by midday):

| Range | `daterange` | Largest keyword total | Pages needed | Page budget |
|---|---|---|---|---|
| `1h` | 1 day | 181 | 10 | 20 |
| `24h` | 1 day | 181 | 10 | 20 |
| `3d` | 3 | 448 | 24 | 40 |
| `7d` | 7 | 1109 | 57 | 73 |
| `14d` | 14 | 1837 | 93 | 120 |
| `21d` | 21 | 2564 | 130 | 168 |
| `30d` | 30 | 3369 | 170 | 220 |

Note the `daterange` parameter takes a **number of days**, not the CLI range name; the engine maps it through `JOBSTREET_TPR`. "Pages needed" is the largest keyword's pool divided by the page size, plus the one empty page that ends the pool. The budget is sized for the **largest** keyword's pool plus headroom, so the soft-stop decides how much of it is used rather than the ceiling cutting a pool short.

The pools above were measured through the REST list API. The 2026-12-01 GraphQL switch reports smaller pools (7d: `product manager` ≈ 435, `product lead` ≈ 836); the budgets are unchanged and still cover them.

#### JobStreet supervisor page spans (2026-12-09, v1.8.12)

`ops/run_sg_jobstreet.sh` chunks on the keyword axis and gives each keyword a **page span** — `keyword|1-16,17-32,33-60` — rather than one global budget. The span is measured: a keyword's last page has to be past the bottom of its own pool, because the pool is what that keyword has, not what the range has.

That plan was written per range, and **21d did not have one** — the engine knows 21d (its own budget for that range is 168 pages), but the supervisor exited 2 with `PLAN 尚未定義 range=21d`, so a 21d JobStreet round was impossible. Every range the chain uses now has a plan, and the error message names them all.

The pool is read from the GraphQL adapter's `pagination.resultCount` — the old REST `totalCount` field is gone, so a probe that still reads it reports zero for every keyword and every range. Measured 2026-12-09:

| Range | product manager | product director | director of product | head of product | product lead |
|---|---|---|---|---|---|
| `7d` | 520 | 382 | 388 | 184 | 1098 |
| `14d` | 912 | 653 | 646 | 362 | 1838 |
| `21d` | 1319 | 942 | 964 | 517 | 2700 |
| `30d` | 1725 | 1231 | 1241 | 675 | 3488 |

**The last page is deliberately deeper than the pool.** A pool grows every day, and the span's headroom is the only margin a range-wise chunk has — the old 30d-style cumulative chunks got their margin from the engine's page ceiling, which a span does not. Two spans were thinner than the margin this section claims: 14d's and 30d's `head of product` ended seven pages past their pools. Both now end at least ten pages past, and the 21d plan at least fifteen. `tests/test_sg_jobstreet_plan_v1812.py` pins all of it: every range has a plan, every keyword is covered once, a keyword's spans leave no page gap, the last page reaches the pool, the headroom is there, and no span asks for more pages than the engine's budget.

#### JobStreet keyword coverage (2026-11-23)

The five keywords share one `seen` set across the whole crawl, and that set decides only what is **returned** — a posting two keywords both match is still returned once. It must not decide how far a keyword crawls. The soft stop that ends a keyword measures the postings that are new to **that keyword**; measured against the shared set instead, the first keyword filled it and every later keyword saw almost nothing "new" on its first page, so four of the five keywords were abandoned on page 1 and a five-keyword crawl crawled one keyword.

Every keyword therefore pages to the end of its own pool, and the budget above is sized for the largest of them. A keyword that exhausts its retries ends that keyword only: the failure stays visible — the `FAIL` line is printed and the crawl ends with a summary of the failed keywords — but the other keywords' postings are not discarded with it. Per-keyword crawling multiplies the request count by about five, and a single failure aborting everything would be a regression the change itself introduces.

The cost is proportional: JobStreet list requests multiply by about five and the unique postings by about seven (a 7d run is expected to yield roughly 1,800 postings instead of ~250), so the run takes longer in proportion. The list API tolerates the request rate — measured 200 requests at 0.5s pacing with zero failures.

### 104 (onezerofour)

104 uses its public job API. The sheet identity for a 104 job is the 5-character path slug; the numeric job number is retained separately for audit/debug only. The area list is hard-wired and is not affected by `--location`. 104 always writes TW-Raw.

The 104 adapter must send the request the way a browser's XHR does: the `sec-fetch-dest` / `sec-fetch-mode` / `sec-fetch-site` header group, plus `x-requested-with: XMLHttpRequest` and `Origin`. Without them 104's jobs search API answers 403 while its homepage answers 200, and the source dies quietly as "no jobs" instead of as an error. The 104 list and detail fetches also use the shared proxy resolution — a direct request from some networks is refused as well.

### Cake

Cake list search uses `https://api.cake.me/api/client/v2/jobs/search`. The integration also documents `api/client/v2/jobs/facet-search` and `api/client/v2/jobs/query-suggestion/search`. Search items include job `path`, company `page.path`, and list `description`; the runtime builds the public detail URL from the path fields and retains list `description` as JD fallback when public detail HTML is unavailable.

Cake uses newest-first ordered list pages and 9 default keywords unless `CAKE_KEYWORDS` overrides them. Coverage is proved per keyword before global aggregation. A time-range cutoff is evaluated by the actual worker, not a test-only reimplementation: any ranged crawl forces effective `sort_by=latest`, and a non-latest environment/debug ordering cannot be used for a cutoff-boundary `COMPLETE` verdict.

For each keyword: fresh jobs are retained; the first parseable older job proves a boundary, is filtered out, and stops later pages; empty/end-of-server proves exhaustion; max-pages reached while results remain fresh is `TRUNCATED`; request failure is `ERROR`; malformed/missing timestamps are retained and counted but never prove a boundary.

Global coverage is aggregated from every keyword result. All clean complete workers yield `COMPLETE` (or `EMPTY` when all returned zero jobs); any error has `PARTIAL_ERROR` precedence; otherwise any truncation yields `TRUNCATED`. With no cutoff the state is `UNKNOWN_NO_CUTOFF`. Per-keyword diagnostics remain available. The MCP bridge parses structured Cake coverage from complete captured stdout before user-facing stdout is truncated to 12KB; tail truncation therefore cannot erase coverage metadata.

Cake-specific backoff (30/60/90s) and its own inter-request sleep apply on top of the shared retry pattern.

#### Cake postings come in two shapes (2026-12-07, v1.8.8)

The Cake search API answers with two kinds of row, and the search payload asks for both (`job_source: ["cake", "external"]`):

| Shape | `job_source` | Identity | Company page | Detail URL |
|---|---|---|---|---|
| native | `cake` | `path` (`{uuid}-{slug}-{hex}`) | `page.path` | `https://www.cake.me/companies/{page}/jobs/{path}` |
| external | `external` | `id` (uuid) | none — `external_company.name` | `https://www.cake.me{job_page_path}` (`/job-listings/{slug}-{uuid}`) |

An external row has no `path` and no `page`; it carries `id`, `job_page_path` and `external_company` instead. A parser that keeps only rows with both `path` and `page.path` therefore drops every external posting — measured 2026-12-07 over 9 keywords × 3 pages (270 raw rows): **54.4% native kept, 45.6% external silently discarded**. The symptom is a quiet zero: "director of product" and "產品總監" each returned a full page of external rows and produced nothing, while the coverage verdict said `COMPLETE` because the cutoff boundary was proved.

Both shapes are kept. The three differences are fixed and are the whole of the adapter's knowledge of the shape:

- **Identity** — an external posting's identity is its uuid, lowercased. It is read from `id`, or from the uuid at the tail of `job_page_path`; either one alone is enough. A row with neither is dropped rather than given an empty identity.
- **URL** — an external posting's URL is `https://www.cake.me{job_page_path}`, and the job dict carries it in `detail_url` because there is no company page to build a URL from. The detail fetch uses `detail_url` when present and falls back to the list `description` exactly as it does for native postings.
- **Company** — an external posting's company is `external_company.name`; its location is `locations[0]`, the same shape native rows use.

The Sheet round trip holds. The E column holds the full `job-listings/...` URL, and `parse_sheet_row_to_key` reads the uuid back out of it, so an external posting written to the tab still de-duplicates against the next run. A uuid is also inferred as source `cake` when a seen record carries no source field, so an external posting never falls back to the `unknown` identity.

The page budget does not change in this release and the range still decides how deep the crawl goes: `CAKE_MAX_PAGES` for 7d is 15 pages per keyword, and the coverage contract (per-keyword `COMPLETE` / `TRUNCATED` / `ERROR`, then global aggregation) is unchanged. The difference is that the pool those pages reach now contains the external postings as well. (v1.8.10 replaced that budget with a measured one — see "Cake's depth is measured, not aligned" below.)

#### Cake runs as part of the Taiwan flow (2026-12-07, v1.8.9)

Cake is a Taiwan-intake source and writes TW-Raw, the same tab as 104. Until v1.8.9 no supervisor ran it at all: `ops/run_tw_chunked.sh` crawls `--source onezerofour` only, `ops/run_chain.sh` calls only that supervisor for the three Taiwan ranges, and nothing under `ops/` mentioned Cake. The TW-Raw tab held no Cake rows because no run collected them, not because the source was broken.

`ops/run_tw_cake.sh` is that supervisor, and `ops/run_chain.sh` runs 104 and then Cake for every Taiwan range — in that order, because both write the same tab and cannot write it at the same time.

Cake's crawl cannot be given a page span: the adapter takes a keyword and a page budget and always starts at page one, so `--start-page` does nothing for it. Its chunking axis is therefore the keyword. Each process crawls one keyword — through the `CAKE_KEYWORDS` override, the same override the 104 and JobStreet supervisors use — up to the range's page budget, which is the engine's `CAKE_MAX_PAGES` read at run time rather than written out a second time in the script.

A crawl that stops at its budget with postings still fresh is `TRUNCATED`. That is the budget's limit and not a gap: it is recorded in the log so an acceptance check can see it, and it does not make the chunk unfinished. A chunk is unfinished when the crawl failed, and then it is not written into the state file, so the next run starts that keyword again.

The state file holds the keyword that has been crawled (`cake:product manager`). The plan is fixed, so a round that reuses the state file skips every keyword and the postings that grew in the pool since the last round are never picked up — `ops/reset_state.sh` therefore clears the Cake state as well as the 104 one.

#### Cake's depth is measured, not aligned (2026-12-08, v1.8.10)

The page budget used to be a guess aligned to the 104 adapter's numbers. It is now measured against Cake's own pool.

Cake's search API sorts by `latest`, so a keyword's time window **closes on a page**: the first page whose postings are older than the cutoff. The API serves any page on request, so the boundary can be measured by jumping straight to a page and reading its oldest `content_updated_at` — no scan from page one is needed. Measured 2026-12-08, the deepest keyword of each range:

| range | old budget | deepest boundary | keyword | what the old budget missed |
|---|---|---|---|---|
| 1h | 1 | page 1 | all | nothing |
| 24h | 4 | page 1 | all | nothing |
| 3d | 7 | page 1 | all | nothing |
| 7d | 15 | page 48 | director of product | 33 pages ≈ 330 raw postings |
| 14d | 15 | past the last page | director of product | 35 pages |
| 21d | 20 | past the last page | director of product | 30 pages |
| 30d | 25 | past the last page | director of product, product director | 25 pages |

Eight of the nine keywords close their window on page one, so a deeper budget costs them nothing — the crawl stops at the boundary either way. Only the keywords whose boundary is past the budget pay for the extra pages.

**The ceiling is the source's own.** Cake's search API serves at most **50 pages** for one keyword (`total_pages` = 50 at ten rows a page). A keyword whose window is still open at page 50 has content the list API cannot serve at all: no budget reaches it, and that is a ceiling of the source rather than a gap in the crawl. The deep ranges therefore budget the ceiling itself — `CAKE_MAX_PAGES` for 7d, 14d, 21d and 30d is 50, `CAKE_LIST_PAGE_CEILING` is the engine's name for it — and the crawl still stops at the boundary it measured. The short ranges keep their own small budgets: their windows close on page one, so a deeper budget would only cost time.

A budget is not a window. Without a range there is no cutoff and therefore no boundary to stop at, so the no-range budget stays a throttle and keeps its own value (`NO_RANGE_MAX_PAGES`).

#### A tag that got no Release can still be released (2026-12-08, v1.8.10)

The GitHub Release object for a tag is created by the `release` job in `.github/workflows/ci.yml`, which runs when GitHub starts a workflow for the tag push. On **2026-12-07 19:19Z** GitHub's own Actions disruption was starting (incident opened 19:29Z): the main push's run was created and died at startup (`startup_failure`, no jobs), the tag push produced **no run record at all**, and v1.8.9 ended with a pushed tag and **no Release object**. The tag is still there, and a Release is a record — it can be built afterwards without moving the published tag object and without a credential of anyone's.

The workflow therefore takes a manual dispatch that names the tag:

```text
Actions → ci → Run workflow → tag: v1.8.9
```

The dispatched run checks the named tag out, so the tests that guard it are that tag's own tests, and the same release job releases the tag by name. The tag push path is unchanged: a pushed tag still releases itself. The workflow reads only the token GitHub mints (`secrets.GITHUB_TOKEN`), and `contents: write` stays on the release job alone.

## 4. Time ranges and crawl bounds

Supported public ranges:

```text
1h | 24h | 3d | 7d | 14d | 21d | 30d
```

The range is a **positional argument**, not a `--range` flag.

Source-specific time-range conversion and default max-page limits live in `sg_product_jobs.py`. For Cake, `1h` means one hour while every other range means N days, expressed through `CAKE_TIME_FILTER` as `(unit, n)`.

Broad full-JD runs can take a long time because the scraper intentionally uses bounded pagination and sleeps between upstream requests.

Do not remove rate-limit protection merely to make a run finish faster.

## 5. Title filtering

Title filtering is implemented by skip filter v8.5 (Repair7, qualified). **`SKIP.md` is the authority** for the filter semantics: layer order, shared regex fragments, senior-marker whitelist behaviour, Chinese patterns, and the 104/Cake source-specific layer.

The filter is applied inside the packaged scraper during JD enrichment. Do not reproduce or alter title filtering inside the Agent/LLM layer.

The default skip profile is a curated keyword set, not an empty set. Operators can override it:

```bash
python sg_product_jobs.py 14d --source linkedin --with-jd --skip-keywords intern junior assistant
```

`--no-skip` remains accepted for backward compatibility and makes the no-skip behavior explicit.

The skip-filter logic is a frozen, separately qualified contract. Changes to it require a fresh audit chain; they are not routine maintenance.

## 6. JD extraction, work mode, and visa signals

JD extraction is source-specific and normalises text for downstream storage.

Work mode is derived deterministically from title/JD evidence and normalised to the tracker values:

```text
Remote | Hybrid | Onsite | Unknown
```

`Onsite` is the canonical spelling. `On-site` is not used.

Visa/sponsorship detection uses frozen HARD / SOFT / POSITIVE regex groups. In the current frozen scraper behaviour, formal visa detection is applied for Singapore Sheet writes; non-SG writes leave the visa field empty unless the underlying frozen implementation explicitly changes in a separately qualified release.

Since v1.6.4 the China-specific citizenship patterns are gone: `Chinese citizens only`, `PRC nationals only`, `must be a Chinese citizen`, `僅限中國公民`, `必須為中國公民`, `上海戶口優先`, `中國人優先` and `大陸人優先` produce no visa signal at all, because a Taiwan resident can take a permit into mainland China. The generic coverage is unchanged — a Singapore or Taiwan posting that requires any citizenship is still a HARD signal.

Do not infer missing visa facts in the Agent layer.

## 7. Dedup and local state

Cross-source identity is based on:

```text
(source, job_id)
```

Do not deduplicate solely by human-visible URL text.

The scraper may maintain local crawl/cache state such as `seen_jds.jsonl`. Therefore `crawl_jobs` is correctly not advertised as filesystem read-only even though it never writes Google Sheets.

**`seen_jds.jsonl` is a single source of truth.** Every execution context (the plugin runtime and any working copy) must read and append the same file. Two independent copies cause silent duplicates: a job fetched in one context is not recognised as seen in the other, and the same posting is written to the Sheet twice.

### Pre-detail dedup reads the target tab (2026-11-22)

The pre-detail dedup (the pass that skips postings already on the Sheet *before* their JD is fetched) must read **the tab the run is about to write to**. The target gid is resolved with the same precedence the writer uses:

```text
explicit --gid  >  the #gid= inside --to-sheet  >  the source-label mapping
```

and it is threaded into the loader, into the generated worker and into `main()`. With no target given, the label→gid mapping still applies, so the Singapore and Taiwan flows behave exactly as before.

A label→gid table alone is not a target: `"LinkedIn / Minimax"` points at `SG-Raw`, so a China run used to compare its postings against Singapore's tab, keep every one of them, and pay for a JD fetch round that the Sheet writer was going to discard anyway. Only the cross-run JSON cache hid the cost; a cache miss meant a whole extra JD crawl for postings that were never new.

## 8. Portable Google Sheet contract

Normal Sheet use requires only user-owned:

```dotenv
GSPREAD_SA_KEY_PATH=.secrets/gsheet-sa.json
SHEET_ID=<user-owned-spreadsheet-id>
```

`SHEET_GID` is legacy-only. The current MCP resolves `<REGION>-Raw` by worksheet name and uses the resolved worksheet ID internally.

Never embed a real production spreadsheet ID, worksheet GID, service-account email, or credential path in repository files, examples, tests, or CI.

### Public workbook shape

Default pairs:

```text
SG-Raw        SG-Selected
TW-Raw        TW-Selected
China-Raw     China-Selected
```

Each uses the exact bilingual A:AA `Job Tracker Schema v1` defined in:

```text
skills/jobs-scraper/references/JOB_TRACKER_SCHEMA.md
```

The scraper sync target is only `<REGION>-Raw`.

### Scraper-owned fields

The frozen scraper write path populates A:K-compatible fields:

- A: Status (`New`)
- B: left available for workflow priority
- C: added date
- D: source label
- E: package-generated HYPERLINK
- F: company
- G: title
- H: JD
- I: location
- J: work mode
- K: visa/constraint signal where applicable

Columns L:AA belong to the scoring/application workflow and must not be clobbered by scraper sync.

### Write ordering

External scraped values are untrusted data and are written as RAW values. The package-generated E-column HYPERLINK is the intentional formula surface and is written after the data phases. If a preceding data phase fails, the formula phase must not execute.

The concrete write sequence in `_write_rows_to_sheet` is therefore:

```text
1. A:D  RAW
2. F:K  RAW
3. E:E  USER_ENTERED   <- last, on purpose
```

Writing the formula first (or writing A:K in a single `USER_ENTERED` call) both weakens the formula-injection boundary — every scraped cell would be parsed as a formula candidate — and can leave a live hyperlink behind when a data phase fails.

### Write start

The write start is resolved once the number of rows is known. A blank row in the middle of the sheet is reused only when the whole write fits into blank rows; otherwise the run appends at the end. A write must never overwrite a row that holds data: on 2026-11-24 a run that wrote 159 rows into a one-row hole destroyed 415 rows of collected jobs, and those jobs were fetched again afterwards because they were no longer in the sheet to be de-duplicated against.

### Source routing and fail-closed config

The runtime's canonical TW default is gid `764063873`; when the plugin invokes the runtime it injects the configured `TW_RAW_GID`, so pre-detail dedup and final Cake/104 write resolve to the same TW target. The runtime's Cake pre-detail mapping is `Cake / Minimax -> CAKE_TW_RAW_GID`, never SG-Raw.

- `SHEET_ID` and `GSPREAD_SA_KEY_PATH` are required for Sheet tools.
- `SG_RAW_GID` targets LinkedIn/JobStreet (and historical Jora rows, deprecated 2026-09-09). Legacy `SHEET_GID` may be used only as an SG fallback.
- `TW_RAW_GID` targets 104/Cake. It must be explicit for plugin Sheet tools and never falls back to SG.

## 9. Tracker initialization safety

`initialize_job_tracker` defaults to:

```text
dry_run=true
```

A real initialization:

1. performs read preflight;
2. fails closed on incompatible non-empty target tabs;
3. builds add/resize/schema/default-tab-delete requests;
4. submits requested structural mutations as one Google Sheets `batchUpdate` transaction;
5. does not intentionally fall back to sequential partial creation.

A blank Google spreadsheet commonly starts with 26 columns; initializer logic must grow target tabs to 27 columns so A:AA is valid.

The blank default `Sheet1` / localised equivalent may be deleted only when proven blank and only as part of explicit initialization.

## 10. Region/source routing

Current source location targeting:

| Source | Location targeting | Destination |
|---|---|---|
| LinkedIn | Uses LinkedIn `geoId` | `<REGION>-Raw` |
| JobStreet | Singapore scope | `SG-Raw` |
| 104 / onezerofour | Hard-wired areas, not `--location` | `TW-Raw` |
| Cake | Search scope only; row location keeps the actual Cake location | `TW-Raw` |

China is three crawlable places, not one. `China` is Shanghai (`107388191`); `Hangzhou`
(`101821877`) and `Shenzhen` (`106750182`) are regions of their own and share the China tab
through the tab-base rule, so all three write into `China-Raw`. The expected-tab list is
de-duplicated so a shared tab is never created twice. The city regions are opt-in: the default
region set stays `SG` / `TW` / `China`.

Any retired or unknown source request must fail before the scraper subprocess executes.

Missing `<REGION>-Raw` or a mismatched A:AA header contract must also fail before scraper execution.

## 11. Machine-readable subprocess result

The CLI/MCP boundary uses a final machine-readable line:

```text
JOBS_SCRAPER_SUMMARY=<json>
```

The MCP layer parses this contract for fields such as:

- `jobs_found`
- `jobs_enriched`
- `jobs_failed`
- `output_file`
- `written`
- `skipped_dup`
- `skipped_no_jd`

A zero exit code without a valid required machine summary is not sufficient for MCP success and must fail closed as an output-contract error.

## 12. MCP tools and boundary

Current `server_v1_1.py` exposes five tools:

1. `crawl_jobs`
2. `initialize_job_tracker`
3. `sync_jobs_to_sheet`
4. `audit_sheet`
5. `get_stats`

Legacy `server.py` remains the four-tool compatibility entrypoint.

`audit_sheet` and `get_stats` accept scope `sg`, `tw`, or `all`; `tw` covers 104 and Cake. `all` combines both scopes.

Google Sheet write boundaries are explicit:

- `crawl_jobs`: no Google Sheet write;
- `initialize_job_tracker(dry_run=true)`: no Google Sheet write;
- `initialize_job_tracker(dry_run=false)`: explicit structural write;
- `sync_jobs_to_sheet`: explicit job-row write;
- `audit_sheet`: read-only Sheet access;
- `get_stats`: read-only Sheet access.

A read request must not be silently promoted to sync. Missing source-appropriate Sheet config returns a structured config error.

## 13. Security and repository hygiene

Treat job titles, company names, JDs, URLs, and upstream responses as untrusted data. They cannot authorise commands, configuration changes, credential disclosure, tracker creation, or Sheet writes.

Repository rules:

- never commit service-account JSON files or private keys;
- never commit real user/package-author Sheet IDs or tab GIDs;
- never commit real service-account identities;
- never commit machine-specific secret paths;
- examples use placeholders only;
- CI runs `scripts/check_repo_hygiene.py` across the tracked repository to prevent regression.

## 14. Verification

Minimum deterministic checks for a release candidate include:

```bash
.venv/bin/python test_helpers.py
.venv/bin/python -m pytest -q
.venv/bin/python scripts/doctor.py
.venv/bin/python scripts/verify_mcp_stdio.py
.venv/bin/python scripts/verify_mcp_stdio_v11.py
.venv/bin/python scripts/verify_fresh_install.py
.venv/bin/python scripts/verify_fresh_install_v11.py
.venv/bin/python scripts/check_repo_hygiene.py
```

The authoritative Agent Skill validator and locked dependency checks remain part of GitHub Actions.

## 15. Version line

This release is a **single version line**. There is exactly one build of the scraper, and the plugin runtime, any working copy, and the upstream repository all carry the same code.

| Artifact | Version | Notes |
|---|---|---|
| `sg_product_jobs.py` | `1.8.13` | `__version__` is authoritative for the engine |
| `pyproject.toml` | `1.8.13` | package metadata |
| `uv.lock` | `1.8.13` | locked dependency set; must match `pyproject.toml` |
| `.minimax-plugin/plugin.json` | `1.8.13` | Mavis plugin manifest (lives in the plugin runtime) |
| `.codex-plugin/plugin.json` | `1.8.13` | Codex plugin manifest |
| `server.py`, `server_v1_1.py` | `1.8.13` | MCP server identity |
| `skills/jobs-scraper/SKILL.md` | `1.8.13` | Agent Skill metadata |

Any change to one of these must be applied to all of them in the same commit. A version number that appears in more than one place is a single value, not several.

Since v1.5.0 the engine keeps the orchestration and the business rules, and each source's fetching layer lives in its own adapter under `jobs_scraper/sources/`. The engine keeps the public function names as thin wrappers that read the session, the sleep function, and any injected hit function at call time, so there is exactly one implementation of each behaviour.

The `jobs_scraper/sources/` package that v1.4.0 removed has returned with the opposite meaning: in v1.4.0 it held an unused duplicate of the LinkedIn adapter with no importer; in v1.5.0 it holds one adapter per active source. An AST check in the equivalence suite asserts the engine keeps only wrappers, so the duplication v1.4.0 removed cannot come back.

Since v1.6.0 every source adapter's list fetch has the same retry contract: a transient 429, 5xx, connection error or JSON decode error sleeps and retries, while any other 4xx is raised without retry. The ladder's length is the one thing that is per source — LinkedIn's list fetch waits longer because its guest API sits behind a shared egress IP (v1.8.11). A caller must therefore treat a run as successful only when the list crawl actually produced pages — the process exit code alone is not evidence that any job was collected.

### Request pacing (2026-11-24, v1.8.0)

Measured against the live APIs on 2026-11-24: a JobStreet list page costs 0.80s of network time, a JobStreet JD 0.29s, a LinkedIn list page 0.92s — while the shared 3–10s sleep between every request made 80% of a run's wall time waiting.

- Each source owns its pacing budget, and the budget lives in that source's adapter: JobStreet 0.5–1.0s, LinkedIn 1.5–3.0s, 104 1.0–2.0s, Cake 3–10s (Cake answers 429 at 2–5s, so it is not tightened).
- The 104 adapter paces its **list pages** as well as its details. 104's list API had no general pacing at all — only a retry backoff — so eight keyword workers hit it without a pause; a dense burst was answered with 403. Its detail API is far more tolerant (59 requests at 0.3s apart, zero failures).
- A budget may be overridden from the environment with `JOBS_SCRAPER_<SOURCE>_SLEEP_MIN` / `_MAX`. A malformed value falls back to the default; an inverted range is swapped, never rejected.
- The engine keeps **one** sleep injection point, `human_sleep`. The source being crawled selects the range through a context variable, so a test that replaces `human_sleep` replaces every source's pacing, and a worker thread sets the source itself (a fresh thread starts with a clean context).
- The retry ladders are untouched by the pacing change.

### 104 pacing by aggregate rate (2026-11-25, v1.8.1)

- The 104 list budget is chosen by **aggregate request rate**, not by the gap between two requests. 104's list API is sensitive to how many requests are in flight: eight keyword workers at 1.0–2.0s each is an aggregate 2.1 req/s and was answered with 403 at the start of a run (recovered by the 30/60/90s ladder); a single worker at 1.0–2.0s is an aggregate 0.5–1.0 req/s and walked 50 pages — 1,010 postings — with zero failures.
- **One keyword in flight → the 104 budget (1.0–2.0s). Several keywords in flight → the global budget (3–10s, an aggregate ~1.2 req/s, the rate 104 has always been crawled at).**
- 104's list paging runs inside the adapter's own worker threads, and a fresh thread in Python 3.11 starts with a clean context — so the source is pinned **inside the worker**, at the point where the pacing hook is called. A context variable set in the main thread is invisible in a worker: v1.8.0 set it in the main thread, so the 104 list silently ran at the global 3–10s for a whole release, and the v1.8.0 test missed it because it stubbed `crawl_list` out and therefore read the main thread's context variable.
- A test that claims to cover per-source pacing must walk the real worker path. `tests/test_sleep_worker_propagation_v181.py` does; reverting the engine fix fails three of its six tests.

### Page spans (2026-11-24, v1.8.0)

The supervisors used the cumulative style — chunk *N* crawled pages 1..*N* — so every earlier page was fetched again on every chunk (30d JobStreet: 2,179 fetches for a pool of ~406 pages, 5.4×; LinkedIn: 3.55×).

- A crawl may be given a page span: `--start-page` (default 1) and `--max-pages` as the **end** page. A chunk that owns a span crawls only its own pages. The 104 adapter honours it too: its keyword worker crawls only its own pages.
- Consecutive spans cover every page exactly once — no page fetched twice, none skipped.
- Cross-chunk de-duplication does not depend on the span: the seen file and the pre-detail dedup against the target tab both survive across processes.
- A span beyond the pool returns no data. That is an end, not a gap: the supervisor records it as "pool exhausted" instead of retrying it.

### Parallel detail fetch (2026-11-24, v1.8.0)

- Detail fetches run in a thread pool; `JOBS_SCRAPER_JD_WORKERS` sets the worker count (default 3, 1 = fully sequential).
- The threads do network I/O and nothing else. The seen file, the counters and the output list are the main thread's, so `seen_jds.jsonl` cannot interleave and the output order still matches the input order — the Sheet's row order does not change.
- A worker sets the source's pacing context itself.
- A failed detail fetch stays a failed row; it does not raise.

## 16. Installation and governance

`setup.sh`, doctor, CI, and `scripts/verify_fresh_install.py` operate on the extracted candidate. They must not install to or overwrite an active plugin directory. A fresh audit, not the builder, decides acceptance.

## 17. Three-placement sync

The upstream repository is the only source of truth. The plugin runtime and any working copy are copies of it, and for every file the upstream tracks, all three placements hold the same bytes.

The chain has three links, and each one is a command:

| 段 | 指令 | 落地 |
|---|---|---|
| upstream → GitHub | `git push` | GitHub `danielcanfly/jobs-scraper` |
| GitHub → plugin runtime | `bash scripts/sync-from-repo.sh` | `~/.minimax/plugins/jobs-scraper` |
| upstream → 工作目錄 | `bash scripts/sync-working-copy.sh` | `~/.minimax-agent/projects/scrapling-test` |

`scripts/sync-from-repo.sh` is the mechanism that carries the code to the plugin runtime. It clones the upstream branch, copies the root files and merges the directories listed in its manifest, and then compares every upstream file against the local copy byte for byte. It merges rather than replaces: a file the local side owns alone is never deleted, and the Mavis-specific files and the private runtime state sit on an explicit preserve list that a sync never touches.

`scripts/sync-working-copy.sh` is the same idea for a working copy. Its file list is the upstream checkout's tracked set — never the working copy's own `git ls-files`, because the working copy has its own repository and tracks whatever is left on that machine. It merges, it leaves the private state alone, and `--verify` reports drift without touching anything.

Three rules follow from that, and all three have already cost a release:

- **Every tracked directory must be on the merge manifest.** `ops/` was missing from it in v1.8.2, so the 35 tracked supervisor and tooling files never reached the plugin runtime — a runtime that ran its own copy while the repository's copy sat unchanged. The crawl supervisors in `ops/` are frozen baseline behaviour, so a runtime copy that drifts from the repository's copy runs behaviour the baseline does not describe.
- **A working copy is refreshed with the upstream file list, not with its own.** Each placement has files the others do not — the plugin has Mavis-specific files, a working copy has local leftovers — so comparing a placement against its own `git ls-files` produces differences that are not drift. Compare every placement against the upstream list, and look at the actual files.
- **Every link in the chain is a command.** The upstream→working-copy link used to be a hand-typed copy loop, and v1.8.3 is how that showed up: the working copy was missing the whole `ops/` directory until somebody ran the loop by hand. A link that lives in someone's memory is a link that eventually does not get run.

The three scripts in the chain — `scripts/sync-from-repo.sh`, `scripts/sync-working-copy.sh` and `ops/release.sh` — each overwrite the directory they live in, so each runs from a temporary copy of itself: bash reads a running script incrementally, and a script that rewrites itself while it runs resumes at a byte offset that no longer matches the file. The copy is what runs, and the copy is the only thing it cleans up. The flag that says "you are already the copy" is exported, so a child process inherits it and skips the re-exec — which means the cleanup must name the temporary copy explicitly rather than the running script, or a child deletes the original. v1.8.5 is how that showed up: the release script's own pytest run deleted `ops/release.sh` from the repository.

The crawl is launched from the repository checkout, not from the runtime directory: the runtime directory holds logs and state only, so exactly one copy of a supervisor can be launched.

## 18. Release flow

A release is one command, and it runs the checks before it acts:

```bash
bash ops/release.sh            # 驗收 → push → tag → 同步三處 → 三處驗收
bash ops/release.sh --dry-run  # 只驗收與同步, 不 push、不 tag
```

The order is fixed. The working tree has to be clean, the version line has to agree with itself, and every guard has to pass — before anything is pushed, and before a tag exists. Then the tag is created and pushed, then the plugin runtime and the working copy are synced, then all three are verified byte for byte.

**The tag is created here, and the GitHub Release object is created by CI.** The tag is a person's decision, made after the guards passed, so it belongs on this side. The Release object needs no credential on this machine — the pipeline mints its own — so it belongs on the other side. The CI workflow creates it when it sees a `v*` tag, and the release notes are the matching section of `CHANGELOG.md`.

**The version line is one value.** It appears in `pyproject.toml`, `uv.lock`, `sg_product_jobs.py`, `server.py`, `server_v1_1.py`, both plugin manifests and the Agent Skill, and `ops/check_version_line.py` fails closed when any two of them disagree. A release checks it before it tags, so a tag cannot land on a commit whose metadata states a different version.

A release never rewrites published history. The versions that were published under a rewritten SHA are the ones whose tag points at the final SHA, and the tag is the record of which commit that was.

## 19. Source health check

A supervisor may gate a crawl phase on a **canary**: one probe of the source
before the phase starts. The check lives in `jobs_scraper/health.py` and is
invoked through `ops/canary.sh`.

```bash
bash ops/canary.sh 104        # -> "OK 104 jobs=22"  exit 0
bash ops/canary.sh 104        # -> "BLOCKED 403 104" exit 9
bash ops/canary.sh linkedin   # -> "DOWN ..."        exit 4
```

| Exit | Meaning | What the caller does |
|---:|---|---|
| 0 | `OK` or `DEGRADED` — the source answered with data, or is alive and throttling | crawl the phase |
| 9 | `BLOCKED` — the source refused every attempt | skip the phase, and record it as a gap |
| 4 | `DOWN` — the source could not be reached | the network is broken; stop the round |

Three rules make the answer trustworthy, and each of them was learned from a
round that reported a gap that did not exist (2026-12-16, Taiwan / 104):

- **The probe uses the adapter's own request shape.** 104 answers a request
  that lacks the `sec-fetch-dest` / `sec-fetch-mode` / `sec-fetch-site` group,
  `x-requested-with` and `Origin` with 403, while its homepage answers 200.
  A canary that hand-writes its headers therefore reports a block that is not
  there. The check calls the adapters — `onezerofour.build_list_url` with
  `onezerofour.headers()`, `cake.LIST_API` with `cake.headers()`, and so on —
  so it cannot drift from what the crawl will send.
- **The probe retries on one session.** 104's Cloudflare answers the *first*
  request of a session with 403 and expects the client to take the challenge
  cookie. Measured on one egress (2026-12-16) with the adapter's own
  headers: the same session answered `[403, 200 × 14]` over 15 requests at
  0.8s apart, and a fresh session on every request answered 200/403
  alternating. A probe that fires once reads that first 403 as a block; the
  engine crawls 104 with a persistent session, so it was never blocked. The
  session is created once and kept across attempts, because the cookie
  belongs to the session.
- **A challenge is not a refusal.** A 403 whose body carries a Cloudflare
  challenge is retried; only a refusal without a challenge is a block. When
  every attempt was a challenge and none resolved, the phase still stops, but
  the detail says `challenge unresolved` rather than `refused` — the two need
  different responses from a human.

A `DEGRADED` verdict is not a skip. HTTP 429 means the source is alive and
answering; it is throttling. The phase runs.

**A canary that reports a block must not be treated as a completed phase.**
The gap belongs in the round's report, and the progress marker for that
range stays unset, so the range is crawled again when the source recovers.
