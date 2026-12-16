# v1.8.12 Behaviour Equivalence Contract

This gate protects the five-source public source contract and the per-source
adapter split.

The harness file names (`test_v130_equivalence.py`, `v130_golden.json`) are kept because CI pins
that path; the frozen baseline asserted inside the harness is the **v1.4.0** five-source restore,
which is the behaviour the split had to preserve.

## Active-source invariants

1. The CLI accepts exactly five active sources: `linkedin`, `jobstreet`, `cake`, `104`, `onezerofour`.
2. `jora` is retired from active sources (the site closed) and is rejected by the CLI as a source
   choice; unknown sources are rejected the same way.
3. Every active source's URL building, list parsing, JD fetch, and crawl dispatch lives in its own
   adapter under `jobs_scraper/sources/`. `sg_product_jobs.py` keeps the public names as thin
   wrappers over those adapters, so each behaviour has exactly one implementation. An AST check
   enforces that: a wrapper that grew its own body fails the gate.
4. LinkedIn Guest API list URL construction, list parsing, JD URL construction, and JD parsing
   remain stable.
5. The `jobs_scraper/sources/` package holds one adapter per active source. No adapter may exist
   for the retired `jora` source and nothing may import one.

## List-page retry invariants

6. Every source adapter's list fetch retries a transient failure instead of ending the crawl: a
   429, a 5xx, a connection error or a JSON decode error sleeps 30/60/90s and retries, for four
   attempts in total. Any other 4xx is raised without retrying.
7. A page that legitimately contains zero jobs is an answer, not a failure: it is never retried.
8. A run counts as successful only when the list crawl actually produced pages. The process exit
   code alone is not evidence that any job was collected — an empty crawl ends the run with exit
   code 0 by design, so acceptance has to look at the crawl itself.

## Historical-data compatibility invariants

9. Existing Jora and JobStreet Sheet rows remain parseable for audit/dedup only.
10. The Jora read-only dedup helpers (`JORA_BASE`, `build_e_formula("jora", ...)`,
    `parse_sheet_row_to_key`, job-id source inference) remain available; the Jora *network*
    adapters stay absent.
11. Existing source-aware cache keys remain readable.
12. Historical compatibility must never be used to authorize a fresh retired-source network request.

## Shared behavior invariants

13. Title filtering stays skip filter v8.5 (`SKIP.md` is the semantics authority); work-mode
    detection and machine-summary parsing remain stable. Visa-signal detection keeps its
    Singapore/Taiwan coverage, but no longer judges China-specific citizenship wording — see
    the China-region invariants below.
14. The MCP / tracker layer stays LinkedIn-only: its source enum, source labels, and region
    policies are shared with `region_policy.py`, and it fails closed for every non-LinkedIn
    source. The region set may grow a city, but only together with a tab-base rule that keeps
    the Sheet target unambiguous.
15. Tracker schema and write-safety contracts are unchanged.

## Sheet-write invariants

21. A write never overwrites a row that holds data. The write start is resolved once the number
    of rows is known: a blank row in the middle of the sheet is reused only when the whole write
    fits into blank rows, otherwise the run appends at the end. A hole that fits is still filled.
    The rule exists because the opposite happened: on 2026-11-24 a run that wrote 159 rows into a
    one-row hole destroyed 415 rows of collected jobs, and the destroyed jobs were then fetched
    again because they were no longer in the sheet to be de-duplicated against.

## Generated-worker invariants

16. Code that generates a Python worker must embed its arguments as Python literals, never as
    JSON. `json.dumps(None)` is the bare token `null`, an undefined name in Python: a worker
    built that way dies with `NameError` before it reaches Google, and silently costs the run
    the subprocess timeout guard that protects the Sheet write.
17. A generated worker must not carry the jobs payload in its source. The payload travels in a
    separate JSON file the worker reads; a source that embeds it grows to megabytes and makes
    CPython pull the whole literal through its tokenizer before the write can start, which is a
    memory spike on a machine whose free-page count is already in the tens of megabytes.

## Egress invariants

18. Outbound proxy resolution lives in one place, `jobs_scraper.sources.resolve_proxies()`, and
    every adapter that talks to a third party uses it: `JOBS_SCRAPER_PROXY` first, then the
    standard `HTTPS_PROXY` / `HTTP_PROXY` / `ALL_PROXY`, and nothing set means a direct
    connection. A source must not reach for a proxy variable of its own — one resolver, one
    priority order, and the doctor reports exactly what the crawlers will use.
19. A proxy that is configured but dead fails every source at once. The doctor therefore probes
    the configured proxy and reports it, rather than letting the failure surface as an empty
    crawl much later.
20. Every adapter that talks to a third party sends the request the way a browser would. The
    104 adapter is the case in point: without the `sec-fetch-dest` / `sec-fetch-mode` /
    `sec-fetch-site` group (plus `x-requested-with` and `Origin`) the 104 jobs search API
    answers 403 while its homepage answers 200 — the source dies quietly as "no jobs", not as
    an error. A source-specific bot-protection requirement is part of the source's contract and
    must not be trimmed away; a source that is silently empty is worse than one that fails.

## China-region invariants

20. China is three crawlable places, not one: `Shanghai` (the `China` region), `Hangzhou` and
    `Shenzhen` (their own regions). Each city has a verified LinkedIn geoId in the LinkedIn
    adapter's preset table, and `--location <city>` resolves to exactly that geoId.
21. The two city regions write into the China sheet: a region resolves its tab through a
    tab-base rule, so `Hangzhou` and `Shenzhen` both land on `China-Raw` / `China-Selected`.
    The expected-tab list is de-duplicated, because two regions sharing a tab must not make the
    initializer create that tab twice.
22. The city regions are opt-in: the default region set stays `SG` / `TW` / `China`.
23. A China posting carries no visa judgement. China-specific citizenship wording (`Chinese
    citizens only`, `PRC nationals only`, `僅限中國公民`, `必須為中國公民`, `上海戶口優先`,
    `中國人優先`) produces no signal at all, because a Taiwan resident can take a permit into
    mainland China. The generic coverage stays: a Singapore or Taiwan posting that requires any
    citizenship — including `must be a Chinese citizen` — is still a hard blocker, and the
    Singapore-only gate on the Sheet's visa column is unchanged.

## LinkedIn resilience invariants

24. A legitimately empty list page is zero jobs, never an exception. LinkedIn answers "no results"
    with a 26-byte body that yields no parseable root; the list parser must return an empty list for
    it, so the crawl's empty-streak rule decides the results are exhausted and the next page is
    still crawled. An empty page is never retried — invariant 7 stays in force.
25. The LinkedIn JD fetch uses the same transient-failure ladder as the list fetch: a 429, a 5xx or
    a connection error sleeps 30/60/90s and retries, for four attempts in total; any other 4xx is
    not retried. A JD that never arrives must not make the posting disappear from the Sheet, so the
    ladder is part of the write contract rather than an optimisation.

## Crawl-budget invariants

26. A range's page budget must cover the pool that range actually has, in **every** known city, not
    only the one it was measured in first. The budget is a ceiling, not a target: `crawl_list` ends a
    crawl after two consecutive pages with no new posting, so a city with a small pool stops early and
    a wider budget costs it nothing. A budget below the pool size truncates the crawl silently — the
    run reports success and the postings past the budget are never seen. The LinkedIn budgets are
    pinned to the deepest measured pool per range (Shanghai geoId 107388191 on 2026-11-22, Singapore
    geoId 102454443 on 2026-11-23): 1h 8 pages, 24h 15, 3d 35, 7d 80, and 100 for 14d/21d/30d.
27. The JobStreet budgets are pinned to the totals the JobStreet API states for itself (Singapore,
    2026-11-23), sized for the largest keyword's pool plus headroom: 1h 20 pages, 24h 20, 3d 40, 7d 73,
    14d 120, 21d 168, 30d 220. The JobStreet `daterange` parameter takes a number of days, mapped
    through `JOBSTREET_TPR` — never the CLI range name.
28. The time filter of every range is unchanged (`r3600`, `r86400`, `r259200`, `r604800`, `r1209600`,
    `r1814400`, `r2592000`); only the budget moves. An explicit `--max-pages` still overrides the
    default, and no budget ever shrinks.

## Pagination-ceiling invariants

29. The Guest API refuses to paginate past `start=1000`: it answers HTTP 400 rather than an empty
    page. A budget beyond 100 pages buys nothing, and a crawl that asks for an unreachable page ends
    with what it collected instead of aborting — the ceiling is an end, not a failure, so a supervisor
    never reads it as a coverage gap.
30. A non-429 4xx on a LinkedIn list page is raised immediately. The retry ladder is for transient
    failures (429, 5xx, connection error); a 4xx that is not a rate limit is a caller bug, and
    retrying it only burns the backoff ladder. The LinkedIn adapter raises `FatalListPageError` for
    it, exactly as the JobStreet adapter does.

## Keyword-coverage invariants

33. Every JobStreet keyword is crawled to the end of its own pool. The soft stop that ends a keyword
    measures the postings that are new to **that keyword**, never the postings that are new to the whole
    crawl: the five keywords share one `seen` set, and a signal measured against that set stops every
    keyword after the first one on its first page — a five-keyword crawl that crawls one keyword, and a
    seven-day run that yields ~250 postings where the API's own totals promise ~2,600. The shared set
    decides only what is returned: a posting two keywords both match is still returned once.
34. The JobStreet page budget is sized for the largest keyword's pool plus headroom, because every
    keyword now pages to its own pool end: 1h 20 pages, 24h 20, 3d 40, 7d 73, 14d 120, 21d 168, 30d 220
    (Singapore, 2026-11-23). A keyword that exhausts its retries ends that keyword only — the failure
    stays visible (the `FAIL` line, and a summary of the failed keywords) while the other keywords'
    postings are not discarded with it. Per-keyword crawling multiplies the request count by about five,
    so a single failure aborting everything would be a regression the change itself introduces.

## Sheet-target invariants

31. The pre-detail dedup reads the tab the run is about to write to. The target gid is resolved with
    the same precedence the writer uses — explicit `--gid`, then the `#gid=` inside `--to-sheet`,
    then the source-label mapping — and it is threaded into the loader, into the generated worker and
    into `main()`. A label→gid table alone is not a target: "LinkedIn / Minimax" points at SG-Raw,
    so a China run compared its postings against Singapore's tab and paid for a JD fetch round that
    the writer was going to discard.
32. With no target given, the label→gid mapping still applies, so the Singapore and Taiwan flows
    behave exactly as before. An explicit target is authoritative and does not require a known label.

Any future source expansion or retirement is an explicit public-contract change and requires a new
authorized equivalence baseline.

## Pacing invariants (v1.8.0)

35. Every source owns its own request pacing, and the adapter is where that budget lives: the
    JobStreet adapter paces at 0.5–1.0s, the LinkedIn adapter at 1.5–3.0s, the 104 adapter at
    1.0–2.0s, Cake stays at 3–10s.
    Measured 2026-11-24: the pure network time of a JobStreet list page is 0.80s, of a JobStreet
    JD 0.29s, of a LinkedIn list page 0.92s — while the old 3–10s sleep between every request made
    80% of a run's wall time waiting. A shared budget across sources with very different bot
    protection is over-conservative for the tolerant ones.
35a. The 104 adapter paces too, and it paces its list pages as well as its details. 104's list API
    had no general pacing at all — only a retry backoff — so eight keyword workers hit it without a
    pause between pages; a dense burst was answered with 403 (measured 2026-11-24: eight concurrent
    requests and ten back-to-back requests both answered 200, but a burst that followed a detail run
    answered 403). Its detail API tolerates far more (59 requests at 0.3s apart, zero failures), so
    the 104 budget is 1.0–2.0s: four times faster than the global budget, still conservative.
35b. The 104 list pacing is chosen by **aggregate request rate**, not by the gap between one
    request and the next. 104's list API is sensitive to how many requests are in flight at once:
    eight keyword workers at 1.0–2.0s each is an aggregate 2.1 req/s and was answered with 403 at
    the start of a run, while a single worker at 1.0–2.0s is an aggregate 0.5–1.0 req/s and walked
    50 pages (1,010 postings) with zero failures. So one keyword in flight uses the 104 budget
    (1.0–2.0s) and several keywords in flight keep the global budget (3–10s, an aggregate ~1.2
    req/s, the rate 104 has always been crawled at). The pacing hook is invoked inside the adapter's
    own worker thread, so that is where the source is pinned — a context variable set in the main
    thread is not visible in a worker, and the 104 list budget silently fell back to the global one
    for an entire release before this was caught by a live run.
36. The engine keeps **one** sleep injection point, `human_sleep`, and the source being crawled
    selects the range through a context variable. A test that replaces `human_sleep` therefore
    replaces every source's pacing, and a worker thread has to set the source itself — a fresh
    thread starts with a clean context.
37. A source's budget can be overridden from the environment
    (`JOBS_SCRAPER_<SOURCE>_SLEEP_MIN` / `_MAX`) without touching the code. A malformed value falls
    back to the default and an inverted range is swapped, never rejected.
38. The retry ladders are unchanged by the pacing change: JobStreet and LinkedIn still retry a
    transient 429/5xx/connection/JSON failure with 30/60/90s and still raise a non-429 4xx
    immediately. The lower per-request budget is a pacing change, not a retry change.

## Page-range invariants (v1.8.0)

39. A crawl may be given a page **span** (`--start-page` / `--max-pages`), and a chunk that owns a
    span crawls only its own pages. The cumulative style — chunk *N* crawls pages 1..*N* — re-crawled
    every earlier page on every chunk: 2,179 page fetches for a 30d JobStreet pool that needs ~406,
    a 5.4× redundancy (7.5× for one keyword), and 355 for a 100-page LinkedIn pool, a 3.55× one.
40. Consecutive spans cover every page exactly once: no page is fetched twice and none is skipped.
    Cross-chunk de-duplication does not depend on the span — it is the seen file plus the
    pre-detail dedup against the target tab, both of which survive across processes.
41. `--start-page` defaults to 1, so a crawl without a span behaves exactly as before.
42. A span that lies beyond the pool returns no data. That is an end, not a gap: the supervisor
    records it as "pool exhausted" rather than retrying it or reporting a coverage hole.
42a. The 104 adapter honours a span as well: its keyword worker crawls only its own pages, so a
    chunk that owns a span never re-crawls the prefix.
42b. The crawl supervisors live in the repository, under `ops/`, and are part of the frozen
    baseline. The rules above about how a supervisor treats a span beyond the pool, about
    which chunk keys the state file holds, and about a failed chunk not being recorded as
    done are the supervisors' behaviour, so the scripts that implement them are frozen with
    the rest of the baseline. A supervisor resolves its paths from the environment and never
    carries a spreadsheet id, a service-account identity or a private key: the repository's
    hygiene guard scans the whole tracked tree for exactly those, and the China runners fail
    closed when no spreadsheet id is configured.

## Parallel-detail invariants (v1.8.0)

43. Detail fetches run in a thread pool (`JOBS_SCRAPER_JD_WORKERS`, default 3). The threads do
    network I/O and nothing else: the seen file, the counters and the output list are written by the
    main thread after the pool drains, so the seen file cannot interleave and the output order
    still matches the input order. The Sheet's row order therefore does not change.
44. A worker sets the source's pacing context itself, because a fresh thread starts with a clean
    context and would otherwise fall back to the global budget.
45. A worker count of 1 keeps the fully sequential behaviour, and the detail fetch still reports a
    failure as a failed row instead of raising.

## Plugin-sync invariants (v1.8.3)

46. The plugin runtime receives the repository's `ops/` directory on every sync. The crawl
    supervisors in there are frozen baseline behaviour (item 42b), so a runtime that kept a
    private copy of them would run behaviour the baseline does not describe. `ops` is one of
    the merged directories in the sync manifest, and the manifest itself is frozen (item 47).
47. The sync manifest is part of the frozen baseline. It is the mechanism that gives the three
    placements — the upstream repository, the plugin runtime and a working copy — the same
    bytes for every tracked file, so a change to it would change what "the same build" means.
    It merges rather than replaces: a directory upstream owns is merged file by file, a file
    the local side owns alone is never deleted, and the Mavis-specific files and the private
    runtime state sit on an explicit preserve list that a sync never touches. The sync runs
    from a temporary copy of itself: it merges the repository's `scripts/` directory over its
    own location, and bash reads a running script incrementally, so a script that rewrites
    itself while it runs resumes at a byte offset that no longer matches the file and dies on
    a syntax error. The copy is what runs, so the file on disk may change underneath it.
    The guard that checks the manifest runs in the upstream checkout, where the tracked set is
    authoritative. The plugin runtime and a working copy have their own tracked files — the
    Mavis-specific ones and whatever is left on that machine — so the guard recognises a
    checkout that is not the upstream one and reports that it does not apply, rather than
    failing on a file set it was never meant to judge.
48. The sync carries the frozen supervisors but does not run them. A crawl is launched from
    the repository checkout, and the runtime directory holds only logs and state, so there is
    exactly one copy of a supervisor that can be launched.

## Working-copy sync invariants (v1.8.4)

49. The working copy is reached from the upstream checkout by
    `scripts/sync-working-copy.sh`, not by a hand-typed copy loop. The file list is the
    upstream checkout's tracked set — never the working copy's own `git ls-files`, because the
    working copy has its own repository and tracks whatever is left on that machine. The
    script merges: a file the working copy owns alone is never deleted, and the private state
    (`.env`, `.secrets`, `seen_jds.jsonl`, the JD caches) neither travels nor is touched. A
    file that differs from the upstream, or is missing from the working copy, is drift, and
    the check reports it instead of passing.

## Release-flow invariants (v1.8.5)

50. A release is one command. `ops/release.sh` runs the guards, pushes, tags, syncs the
    plugin runtime and the working copy, and verifies all three. The order is the contract:
    nothing is pushed or tagged before every guard has passed, and a tree with uncommitted
    changes stops the release before it does anything at all. Every check in that flow fails
    closed: a check that cannot read the tree is not the same answer as a tree that is
    clean. The release refuses to start outside a git checkout, refuses to start when the
    tree has uncommitted changes, and refuses to start when it cannot read the git status at
    all — a failure is not a pass. A tag that already exists has to point at HEAD: a tag is
    the record of which commit a release was, and the release does not move a published one
    silently.
51. The tag is created locally, after the guards, because whether a change is a release is
    a person's decision and not the pipeline's. The GitHub Release object is created by CI
    when it sees the tag, because that needs no credential on the machine — the pipeline
    mints its own. The two steps are separated on purpose.
52. The version line is one value across every carrier: the package metadata, the lock
    file, the engine, the two MCP server identities, the plugin manifests and the Agent
    Skill. A release checks it before it tags, so a tag cannot land on a commit whose
    metadata states a different version.
54. The plugin manifest is part of the version line. It is a Mavis-specific file, so the
    sync preserves it and a sync never updates it — it drifts on its own, and v1.8.5's own
    verification found the plugin runtime two versions behind because of it. The release
    updates the manifest before it syncs, so a plugin never reports a version other than the
    one its code carries.

53. The scripts that copy themselves to run from a temporary file — the two syncs and the
    release — delete only that temporary copy, and they re-exec on their own terms even when
    a child process inherits their state. That state is exported, so a child inherits it; a
    child that inherited it and skipped the re-exec would run the original in place, where a
    cleanup naming the running script would delete the original, and where the inherited
    origin would resolve the parent's repository — the release script ran its own release in
    a loop that way, each layer starting a pytest that started the next layer. The re-exec is
    keyed on comparing the running script's own path with the temporary copy's path, and the
    cleanup names the temporary copy explicitly.


## JobStreet transport invariants (v1.8.6)

55. The JobStreet list is read through the GraphQL `jobSearchV7` operation on the
    website's own endpoint. The REST list API the adapter used before answers 403 for
    every request — a real browser gets 403 too, and the website's own pages no longer
    call it — so that is an upstream change and not a local block. The website's
    transport is the contract, not the one the crawler happened to use.
56. The list request travels as GET with `query` and `variables` in the query string,
    so the list page keeps using `session.get(...)`: the 30/60/90s retry ladder and the
    frozen fake-session contract are unchanged by the move. The GraphQL filter carries
    its unit (`listedAt` is "7d", never "7"), the work type is a list, and the URL keeps
    `keywords` and `page` as echo parameters that GraphQL ignores — the log stays
    readable and the harness can still tell which keyword and page a request was for.
57. The list parser reads both payload shapes — the REST one and the GraphQL one — so a
    payload from either transport parses into the same job dict, and the pool size is
    read from `totalCount` or from `pagination.resultCount`. The GraphQL shape is a
    different shape, not a different meaning: a work arrangement is a list of labels
    there and an object here, and a location is an object with a display name there and
    a list of labels here.
58. A GraphQL error body is a failure, not an empty page. GraphQL reports errors with
    HTTP 200 and an `errors` key, and reading that as "this page has no postings" ends
    the crawl silently — the soft stop sees a short page and the keyword stops on page
    one. The list fetch counts it as a failed attempt and walks the retry ladder.
59. A list that cannot be read is never reported as a pool that ran out. `crawl_list`
    returns the postings of the keywords that worked and names the keywords that
    failed; the engine raises `ListCrawlError` and exits non-zero after writing what it
    has. Exit 0 together with "無資料，結束" is how a run that collected nothing once
    looked successful while the API was answering 403 the whole time: every chunk
    reported the end of its pool and was recorded as complete. A legitimately empty
    page still exits 0 — the end of a pool is an end, and a list that could not be read
    is a gap.
60. The REST list URL builder and the engine's `build_jobstreet_list_url` stay as they
    are, because the v1.3.0 equivalence freeze pins that URL contract and this release
    changes no frozen blob. The live crawl uses the GraphQL builder; the frozen
    builder is the record of what the endpoint used to be.


## JobStreet detail transport invariants (v1.8.7)

61. A source that talks to a third party sends the request the way a browser would, and
    that includes the User-Agent. The JobStreet detail request no longer carries a
    hand-written `Mozilla/5.0`: a UA without a browser version overrides the
    impersonation profile the HTTP client brings, and Cloudflare answers the request
    with its managed challenge — HTTP 403 and a "Just a moment..." page instead of the
    posting. The request the website answers 200 for is the one that looks like a
    browser, and the adapter has to look like one too.
62. The symptom of getting this wrong is a silent zero rather than an error. The list
    request travels as GET and kept answering 200, so the crawl looked alive and every
    chunk reported success, while every detail fetch was refused; a posting whose JD
    never arrives is skipped by the Sheet writer, so a whole JobStreet round wrote
    nothing at all and still looked like a complete run.
63. The detail request therefore sends no User-Agent of its own and lets the
    impersonation profile provide the browser identity. The rule is measured the way
    the list request is measured: a detail request with a browser-shaped User-Agent
    answers 200 with the posting's content, and the same request with a bare UA token
    answers 403.
64. The detail fetch keeps its fail-closed shape — a detail request that cannot be read
    leaves the posting without a JD, and the Sheet writer skips it — and the list
    fetch keeps its own shape. What changed is that the request is now one a browser
    would send, so the postings that were being collected and then discarded come back.


## Cake posting-shape invariants (v1.8.8)

65. A source asks the API for what it wants and keeps what comes back. The Cake search
    payload asks for `job_source: ["cake", "external"]`, and the API answers with two
    shapes: a native posting that has a company page (`path` + `page.path`), and an
    external posting — one Cake aggregates from another job board — that has none and
    carries `id` (a uuid), `job_page_path` and `external_company` instead. Both shapes
    are kept. A parser that keeps only the rows carrying both `path` and `page.path`
    discards every external posting while reporting a coverage it does not have:
    measured 2026-12-07 over 9 keywords × 3 pages, 54.4% of the rows were native and
    45.6% were external and dropped.
66. The three differences between the shapes are fixed, and they are the whole of the
    adapter's knowledge of the shape. An external posting's identity is its uuid,
    lowercased, read from `id` or from the uuid at the tail of `job_page_path` — either
    one alone is enough, and a row with neither is dropped rather than given an empty
    identity. Its URL is `https://www.cake.me{job_page_path}`, carried in `detail_url`
    because there is no company page to build one from. Its company is
    `external_company.name`. Its location is `locations[0]`, the same shape native rows
    use.
67. The detail fetch treats both shapes the same way: it uses `detail_url` when the
    posting carries one and falls back to the list `description` exactly as it does for
    a native posting, so a posting whose page cannot be read still keeps a JD. The page
    budget, the per-keyword coverage states and the global aggregation are unchanged;
    what changed is the size of the pool those pages reach.
68. The Sheet round trip holds for both shapes. The E column holds the full
    `job-listings/...` URL of an external posting and `parse_sheet_row_to_key` reads
    the uuid back out of it, so an external posting written to the tab still
    de-duplicates against the next run; a uuid is also inferred as source `cake` when a
    seen record carries no source field, so an external posting never falls back to the
    `unknown` identity.


## Cake in the Taiwan flow (v1.8.9)

69. A source that cannot be given a page span chunks on its keyword axis instead. The
    Cake adapter takes a keyword and a page budget and always starts at page one, so
    the Cake supervisor gives each process one keyword — through the `CAKE_KEYWORDS`
    override — and a page budget, and the keyword is the unit of work. The budget is
    the engine's `CAKE_MAX_PAGES` for the range, read from the engine rather than
    written out a second time in the script.
70. A crawl that stops at its page budget with postings still fresh is `TRUNCATED`,
    which is the budget's limit and not a gap. It is recorded in the log so that an
    acceptance check can see it, and it does not make the chunk an unfinished one. A
    chunk is unfinished when the crawl failed, and then it is not written into the
    state file, so the next run starts that keyword again.
71. The state file holds the keyword that has been crawled. The plan is fixed, so a
    round that reuses the state file skips every keyword — and the postings that grew
    in the pool since the last round are never picked up. Every round of new crawling
    therefore clears the state first, and the reset covers the Cake state as well as
    the 104 one.
72. Cake is part of the Taiwan flow: the chain runs 104 and then Cake for every
    Taiwan range, in that order, because both write the same tab and cannot write it
    at the same time. Cake has no launchd label of its own — its supervisor runs
    inside the chain, so the chain is the only thing that has to be torn down.

## Cake page depth and a tag that got no Release (v1.8.10)

73. A source's page budget is measured against its own pool, not aligned to
    another source's numbers. Cake's search API sorts by `latest`, so a
    keyword's time window closes on a page — the first page whose postings are
    older than the cutoff — and the budget has to reach that page. Measured
    2026-12-08: eight of the nine keywords close their window on page one, so
    a deeper budget costs them nothing, while "director of product" closes it
    on page 48 at 7d and past the last page the API serves at 14d, 21d and 30d.
    The old budgets — 15 pages at 7d and 14d, 20 at 21d, 25 at 30d — stopped
    33, 35, 30 and 25 pages short of it.
74. The ceiling is the source's own. Cake's search API serves at most 50 pages
    for one keyword (`total_pages` = 50 at ten rows a page), so a keyword whose
    window is still open at page 50 has content the list API cannot serve at
    all: no budget reaches it, and that is a ceiling of the source rather than
    a gap in the crawl. The deep ranges therefore budget the ceiling itself,
    and the crawl still stops at the boundary it measured.
75. A budget is not a window. Without a range there is no cutoff and therefore
    no boundary to stop at, so the budget there stays a throttle and keeps its
    own small value; the range budgets and the no-range budget are separate
    numbers.
76. A tag that got no Release can still be released. The release job turns a
    tag into a Release, and it runs when GitHub starts a workflow for the tag
    push; when GitHub starts none — the 2026-12-07 Actions disruption left
    v1.8.9 with a pushed tag and no Release object at all — the tag is still
    there and the Release can be built afterwards. The workflow takes a manual
    dispatch that names the tag: the run checks that tag out, so the tests
    that guard it are the tag's own tests, and the release job releases the
    tag it was given. No credential of anyone's is read, and the published tag
    object is not moved.

## A rate limit that outlives the ladder (v1.8.11)

77. A retry ladder has to outlast the rate limit it is there for. The LinkedIn
    guest API sits behind a shared egress IP, so a list page can stay
    rate-limited for minutes: with the 30/60/90 ladder a page had four attempts
    and three minutes, and when that ran out the fetch raised, the engine
    recorded the page as a failure, and the chunk's coverage came out
    incomplete — and an incomplete chunk is not marked done, so the city is
    re-run in the next round. Measured 2026-12-08 on the 30d China round: one
    page per chunk exhausted the ladder, and five of the six Shanghai and
    Shenzhen chunks were left marked unfinished. The list ladder is now
    30/60/90/120/150 — six attempts, seven and a half minutes for one page.
78. The patience belongs to the source that needs it, and it can be turned
    without a release. The other sources keep the 30/60/90 ladder, and the
    LinkedIn JD fetch keeps it too: a JD failure is fail-closed and loses one
    row, which is not a coverage gap. The list ladder is read at call time and
    `JOBS_SCRAPER_LINKEDIN_LIST_BACKOFF` overrides it; a malformed or empty
    value falls back to the default, because a broken environment variable
    must never shorten the ladder.

## A plan for every range the engine knows (v1.8.12)

79. A range the engine can crawl is a range the supervisor can crawl. The
    JobStreet supervisor chunks on the keyword axis and gives each keyword a
    page span, and that plan was written per range: 7d, 14d and 30d had one and
    21d did not, so a 21d JobStreet round died on "PLAN 尚未定義" while the
    engine's own budget for that range was 168 pages. Every range the chain
    uses now has a plan, and the error message names them all.
80. The plan is measured, not guessed. A keyword's span has to reach the
    bottom of its own pool — the number of results the API reports for that
    keyword and range — and the pool is read from the GraphQL adapter's
    `pagination.resultCount`, because the old REST `totalCount` field is gone
    and a probe that still reads it reports zero for every keyword. Measured
    2026-12-09 at 21d: product manager 1319, product director 942, director of
    product 964, head of product 517, product lead 2700.
81. The last page is deliberately deeper than the pool, and that margin is
    checked. A pool grows every day, and the span's headroom is the only
    margin a range-wise chunk has. Two spans were thinner than the margin the
    supervisor's own comment claims — 14d's and 30d's "head of product" ended
    seven pages past their pools — so every span now ends at least ten pages
    past its pool, and the 21d plan at least fifteen.
82. A proxy test pins the resolution order, not the machine it runs on. The
    resolver reads `JOBS_SCRAPER_PROXY` before the standard environment, so a
    test that sets only `HTTPS_PROXY` measures the machine it runs on rather
    than the fallback: on a machine that exports `JOBS_SCRAPER_PROXY` it
    fails, and the release guard fails with it — measured 2026-12-16, where
    the v1.8.13 release stopped on exactly this. The 104 proxy test now clears
    `JOBS_SCRAPER_PROXY` before setting `HTTPS_PROXY`, and a second test sets
    both to different values to pin the order. One resolver, and the health
    check resolves through it rather than reaching for a variable of its own.
83. A challenge is not a refusal. A source behind a managed challenge answers
    the first request of a session with 403 and expects the client to take the
    challenge cookie; that same session answers 200 afterwards. Measured
    2026-12-16 on one egress with the adapter's own headers: the same session
    answered `[403, 200 × 14]` over 15 requests at 0.8s apart, and a fresh
    session on every request answered 200/403 alternating. A health check that
    fires one request reads that first 403 as a block and skips a whole phase
    of a round — which is how a source that had never refused anything was
    reported as blocking, and two ranges were skipped for it. The check
    retries on one session, tells a challenge apart from a refusal by the body
    it carries, treats HTTP 429 as throttling rather than a block, and never
    lets a refused phase be recorded as a completed one.
