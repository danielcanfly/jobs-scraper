# Changelog

## v1.8.16 — 2026-12-27

The test that guarded the release could not run where the release is verified.

Fixed

- **A test that asked git a question failed where there is no git.** `tests/test_proxy_resolution_v1815.py` enumerated the `ops/` files with `git ls-files ops`, so the suite only passed where a `.git` directory existed. The fresh-install harness copies the repository *without* `.git` and runs full pytest discovery in that copy — the way a fresh machine sees the repository — and the v1.8.15 tag's CI run stopped at `Fresh-install legacy verification` on exactly that: 6 passed, 2 failed (`CalledProcessError` from `git ls-files`). The test now walks the `ops/` directory on disk instead of asking git, so it passes in the checkout and in the git-less copy alike. Nothing about the proxy resolution changed; the source and the resolver are the same as v1.8.15.

The v1.8.15 tag is kept as it was pushed — the release flow does not move a published tag object — and this release carries the same resolution with a suite that runs in both places.

Frozen-blob movement: none.

## v1.8.15 — 2026-12-27

Sixteen files guessed the machine's proxy port, and the machine had moved on.

Fixed

- **Every ops script carried its own proxy default, and the default went stale.** Sixteen files under `ops/` — the six frozen supervisors, `run_china_city.sh`, `run_hangzhou_complete.sh` and eight `probe_*.py` — wrote `http://127.0.0.1:12000` as the fallback for when `JOBS_SCRAPER_PROXY` was unset. That port was the local proxy when the default was written; the VPN client has since moved its listener (12001 → 12002) and a failover listener was added, so the fallback pointed at nothing. A supervisor launched without the variable set — a manual `bash ops/run_tw_chunked.sh 7d`, a launchd job that does not inherit the submitting shell's environment — sent every request to a dead port and reported a network outage that did not exist. The eight probes went further and overwrote `os.environ["JOBS_SCRAPER_PROXY"]` unconditionally, so even an operator who had set the variable correctly was sent to the dead port.
- **One resolution point, read from the place the operator configures the proxy.** `ops/_proxy.sh` (sourced by the shell scripts) and `ops/_proxy.py` (used by the probes) resolve `JOBS_SCRAPER_PROXY` in the order the plugin resolves it: the environment first, then `JOBS_SCRAPER_PROXY` in the plugin's `.env`, then nothing — and with nothing set, `resolve_proxies()` falls back to the standard `HTTPS_PROXY` / `HTTP_PROXY` / `ALL_PROXY` or a direct connection. Every ops script that reaches the network sources the resolver; no ops script carries a proxy port any more. A caller that exports `JOBS_SCRAPER_PROXY` still wins, so a chain that passes one value down keeps it.
- **A probe no longer overwrites a proxy the operator set.** `apply_proxy_env()` only fills the variable when the resolution finds a value; it never clears or replaces a value already in the environment.

`tests/test_proxy_resolution_v1815.py` pins the order on both sides and fails if any tracked file under `ops/` states a loopback proxy port again.

Frozen-blob movement: the six supervisors whose proxy block changed (`ops/release.sh`, `ops/run_chain.sh`, `ops/run_sg_chunked.sh`, `ops/run_sg_jobstreet.sh`, `ops/run_tw_cake.sh`, `ops/run_tw_chunked.sh`) are re-pinned; the freeze moves 25 → 26.

## v1.8.14 — 2026-12-26

The MCP crawl asked the engine for something the engine had never been asked to produce, and the engine answered the only way it could: it refused.

Fixed

- **The MCP service layer asked for a summary the CLI never learned to print.** `jobs_scraper/mcp_services/crawl.py` builds the CLI invocation and appends `--json-summary` to it — in the crawl path and in the sheet-sync path alike — and then reads the answer back through `runtime_core.parse_machine_summary`, which looks for a line beginning `JOBS_SCRAPER_SUMMARY=`. The CLI had no such flag: `sg_product_jobs.py` never declared it, `git log -S"json-summary" -- sg_product_jobs.py` finds nothing, and no code path in the repository printed the prefix. The contract had a reader and no writer, so every MCP `crawl_jobs` and every MCP `sync_jobs_to_sheet` ended the same way — argparse rejected the unknown argument, the process exited 2, and the tool answered `SCRAPER_EXIT_NONZERO` with `error: unrecognized arguments: --json-summary`. The engine, the four source adapters, the health check and the CLI itself were all fine: the same crawl run without the flag went through and wrote its results file. The broken half was the half the MCP entrypoints reach, so the tool that was supposed to be the easy way in was the one that could not run at all.
- **The engine now speaks the summary contract.** `sg_product_jobs.py` accepts `--json-summary` and prints one `JOBS_SCRAPER_SUMMARY={...}` line after the results file is written and the sheet write has been attempted. It carries `output_file`, `jobs_found`, `jobs_enriched`, `jobs_failed`, `written`, `skipped_dup` and `skipped_no_jd` — the key names `crawl.py` and `sheet_sync_payload` already read, so the consumer did not change; only the producer arrived. `written`, `skipped_dup` and `skipped_no_jd` come from the same `push_to_sheet` stats the CLI already prints, so the MCP result and the CLI output cannot disagree about what a sync did. The summary is opt-in: a run without the flag prints exactly what it printed before, and the sheet write path is untouched.
- **A run that could not read its whole list still reports what it collected.** The summary is printed before the non-zero exit that a partial JobStreet list triggers, so a caller that asked for a machine-readable answer gets one even when the exit code says the range needs another pass: the counts describe what was collected, and the exit code still says the list was incomplete.

`tests/test_json_summary_contract_v1814.py` pins the contract from both sides — the CLI's own parser accepts the arguments the service layer builds for it, and the summary it prints carries every key the payloads read. A rename on either side has to be made in the test as well.

Frozen-blob movement: none. The summary is a CLI output contract, and no frozen blob changed, so the v1.3.0 equivalence freeze stays where it is.

## v1.8.13 — 2026-12-16

A source that had never blocked anything was reported as blocked, and two ranges were skipped for it.

Fixed

- **The health check asks the source the way the crawl will ask it.** The canary that gated the crawl phases hand-wrote its request headers. 104 answers a request that lacks the `sec-fetch-dest` / `sec-fetch-mode` / `sec-fetch-site` group, `x-requested-with` and `Origin` with 403 while its homepage answers 200, so the check was reading a refusal that did not exist — and the earlier sweep that reported "54 of 62 egress nodes blocked, none usable" was the same false reading, not a blocklist. The check now lives in `jobs_scraper/health.py` and calls the adapters themselves (`onezerofour.build_list_url` with `onezerofour.headers()`, `cake.LIST_API` with `cake.headers()`, the LinkedIn guest API in the adapter's own shape, `jobstreet.fetch_list_page`), so it cannot drift from what the crawl will send. Measured 2026-12-16 over 61 Clash leaf nodes with the adapter's own headers: 57 answered 200 with 22 postings, 4 could not be connected to, 0 were blocked.
- **The health check retries on one session.** 104's Cloudflare answers the *first* request of a session with 403 and expects the client to take the challenge cookie — the body it serves is 104's own page carrying the text 「這個頁面看起來正透過自動化工具開啟」. Measured 2026-12-16 on one egress with the adapter's own headers: the same session answered `[403, 200 × 14]` over 15 requests at 0.8s apart, and a fresh session on every request answered 200/403 alternating. The engine crawls 104 with a persistent session, so its cookie survives the first challenge and the source was never blocked; a check that fires one request read that first 403 as a refusal and skipped the phase. The check now creates its session once and keeps it across attempts, because the cookie belongs to the session, and it distinguishes a challenge from a refusal: a 403 whose body carries a challenge is retried, and only a refusal without one is a block. When every attempt was a challenge and none resolved, the phase still stops — but the detail says `challenge unresolved` rather than `refused`, because the two need different answers from a human.
- **A throttled source is not a blocked source.** HTTP 429 means the source is alive and answering; it is throttling. The verdict `DEGRADED` is runnable and the phase runs.
- **A proxy test pins the resolution order, not the machine it runs on.** The resolver reads `JOBS_SCRAPER_PROXY` before the standard environment, so the 104 detail-fetch test — which set only `HTTPS_PROXY` and left `JOBS_SCRAPER_PROXY` alone — measured whatever the machine it ran on exported, and failed on a machine that exports it. This is not a theoretical defect: it is what stopped the v1.8.13 release guard on 2026-12-16. The test now clears `JOBS_SCRAPER_PROXY` before setting `HTTPS_PROXY`, so it measures the fallback position, and a second test sets the two to different values to pin the order. It passes with or without a proxy in the environment.

`jobs_scraper/health.py` and `ops/canary.sh` are new: the gate that decides whether a phase may run, with `exit 0` runnable, `exit 9` blocked (skip the phase and report the gap — never mark the range done), `exit 4` unreachable (the network is broken; stop the round). The gate lives in the repository because the crawl supervisors live there, and a gate that lives only in one operator's scratch directory is how a whole range gets skipped without anyone noticing. `tests/test_source_health_v1813.py` pins the behaviour: a challenge on the first attempt still ends `OK`, a plain refusal ends `BLOCKED`, a 429 ends `DEGRADED`, an unreachable source ends `DOWN`, and the 104 probe carries the header group 104 refuses a request without.

RULES.md §19 records the contract.

Frozen-blob movement: `tests/test_onezerofour_headers_proxy.py` and `tests/equivalence/BEHAVIOUR_EQUIVALENCE_CONTRACT.md` changed and are re-pinned; the contract gains two entries — one on the proxy resolution order, one on a challenge not being a refusal. The freeze moves 24 → 25.

## v1.8.12 — 2026-12-09

A range the engine can crawl was a range the supervisor could not.

Fixed

- **The JobStreet supervisor has a page span for every range.** It chunks on the keyword axis and gives each keyword a span — `keyword|1-16,17-32,33-60` — and that plan was written per range: 7d, 14d and 30d had one, 21d did not. The engine knows 21d (its own budget for that range is 168 pages), but the supervisor exited 2 with `PLAN 尚未定義 range=21d`, so a 21d JobStreet round was impossible. Every range the chain uses now has a plan and the error message names them all.
- **The plan is measured, and the margin is checked.** A keyword's span has to reach the bottom of its own pool — the number of results the API reports for that keyword and range — and the pool is read from the GraphQL adapter's `pagination.resultCount`, because the old REST `totalCount` field is gone: a probe that still reads it reports zero for every keyword and every range, which is how the 21d gap stayed invisible. Measured 2026-12-09 at 21d: product manager 1319, product director 942, director of product 964, head of product 517, product lead 2700. The last page of a span is deliberately deeper than the pool, because a pool grows daily and a span has no other margin; 14d's and 30d's `head of product` spans ended seven pages past their pools — less than the margin the supervisor's own comment claims — and both now end at least ten pages past, with the 21d plan at least fifteen. `tests/test_sg_jobstreet_plan_v1812.py` pins it: every range has a plan, every keyword is covered once, the spans leave no page gap, the last page reaches the pool and carries the headroom, and no span asks for more pages than the engine's budget.

Frozen-blob movement: `ops/run_sg_jobstreet.sh` and `tests/equivalence/BEHAVIOUR_EQUIVALENCE_CONTRACT.md` changed and are re-pinned; `tests/test_sg_jobstreet_plan_v1812.py` is pinned for the first time. The freeze moves 23 → 24.

## v1.8.11 — 2026-12-08

A rate limit that outlasted the ladder made a whole round report gaps.

Fixed

- **The LinkedIn list fetch waits longer.** The guest API sits behind a shared egress IP, so a list page can stay rate-limited for minutes — and the 30/60/90 ladder gave a page four attempts and three minutes. When that ran out, the fetch raised, the engine printed `FAIL:` for that page, and the chunk's coverage came out incomplete; a chunk whose coverage is incomplete is not marked done, so the city was re-run in the next round. Measured on the 2026-12-08 30d China round: one page per chunk exhausted the ladder, and five of the six Shanghai and Shenzhen chunks were left marked unfinished — the rows were written, but the round reported gaps. The list ladder is now 30/60/90/120/150 — six attempts, seven and a half minutes of patience for one page — and it is read at call time, so a run can override it with `JOBS_SCRAPER_LINKEDIN_LIST_BACKOFF`; a malformed or empty value falls back to the default, because a broken environment variable must never shorten the ladder. Every other ladder stays 30/60/90, including the LinkedIn JD fetch: a JD failure is fail-closed and loses one row, which is not a coverage gap.

Frozen-blob movement: `tests/equivalence/BEHAVIOUR_EQUIVALENCE_CONTRACT.md` changed and is re-pinned; `tests/test_linkedin_list_ladder_v1811.py` is pinned for the first time. The freeze moves 22 → 23.

## v1.8.10 — 2026-12-08

Cake's budget was a guess, and a tag was left with no Release at all.

Fixed

- **Cake's page budget is measured against Cake's own pool.** The budget used to be aligned to the 104 adapter's numbers: 15 pages at 7d and 14d, 20 at 21d, 25 at 30d. Cake's search API sorts by `latest`, so a keyword's time window closes on a page — the first page whose postings are older than the cutoff — and the budget has to reach that page. Measured 2026-12-08 by jumping straight to a page and reading its oldest `content_updated_at` (the API serves any page on request, so the boundary never has to be reached by scanning from page one): eight of the nine keywords close their window on page one, so a deeper budget costs them nothing, while "director of product" closes it on page 48 at 7d and past the last page the API serves at 14d, 21d and 30d. The old budgets stopped 33, 35, 30 and 25 pages short of it — 33 pages is roughly 330 raw postings, more than the whole 7d Cake round wrote into the tab. The deep ranges now budget the ceiling itself (50 pages per keyword), the crawl still stops at the boundary it measured, and `CAKE_LIST_PAGE_CEILING` is the engine's name for that ceiling. A keyword whose window is still open at page 50 has content the list API cannot serve at all: that is a ceiling of the source, not a gap in the crawl. `1h`, `24h` and `3d` keep their own small budgets — their windows close on page one, and a deeper budget would only cost time — and the budget without a range stays a throttle at 15, because without a cutoff there is no boundary to stop at.
- **A tag that got no Release can still be released.** The Release object for a tag is created by the `release` job in `.github/workflows/ci.yml`, and that job runs when GitHub starts a workflow for the tag push. On 2026-12-07 19:19Z GitHub's own Actions disruption was starting: the main push's run was created and died at startup (`startup_failure`, no jobs), the tag push produced no run record at all, and v1.8.9 ended with a pushed tag and no Release object. The tag is still there, and a Release is a record — it can be built afterwards without moving the published tag object and without a credential of anyone's. The workflow now takes a manual dispatch that names the tag: the dispatched run checks that tag out, so the tests that guard it are the tag's own tests, and the same release job releases the tag by name. The tag push path is unchanged, and the workflow reads only the token GitHub mints.

Frozen-blob movement: `tests/equivalence/BEHAVIOUR_EQUIVALENCE_CONTRACT.md` changed and is re-pinned; `tests/test_cake_depth_v1810.py` and `tests/test_ci_release_trigger_v1810.py` are pinned for the first time. The freeze moves 21 → 22.

## v1.8.9 — 2026-12-07

Cake was in the tab, and nothing was collecting it.

Added

- **`ops/run_tw_cake.sh` is Cake's supervisor, and the chain runs it.** Cake is a Taiwan-intake source that writes TW-Raw, the same tab as 104 — but until this release no supervisor ran it at all: `ops/run_tw_chunked.sh` crawls `--source onezerofour` only, `ops/run_chain.sh` calls only that supervisor for the three Taiwan ranges, and nothing under `ops/` mentioned Cake. The tab held no Cake rows because no run collected them, not because the source was broken.
- **Cake chunks on the keyword axis.** Its crawl cannot be given a page span — the adapter takes a keyword and a page budget and always starts at page one, so `--start-page` does nothing for it. Each process therefore crawls one keyword, through the same `CAKE_KEYWORDS` override the 104 and JobStreet supervisors use, up to the range's page budget. The budget is the engine's `CAKE_MAX_PAGES` read at run time rather than written out a second time in the script.
- **`ops/run_chain.sh` runs 104 and then Cake for every Taiwan range**, in that order: both write the same tab and cannot write it at the same time. Cake has no launchd label of its own — its supervisor runs inside the chain, so the chain stays the only thing that has to be torn down.
- **`ops/reset_state.sh` clears the Cake state.** The state file holds the keyword that has been crawled, and the plan is fixed — so a round that reuses it skips every keyword and the postings that grew in the pool since the last round are never picked up.

Fixed

- **A crawl that stops at its page budget is not an unfinished chunk.** A Cake crawl that reaches its budget with postings still fresh reports `TRUNCATED`: that is the budget's limit, and it is recorded in the log so an acceptance check can see it, but it does not make the chunk unfinished. A chunk is unfinished when the crawl failed, and then it is not written into the state file, so the next run starts that keyword again.
- **The new supervisor ran at all.** Its first run aborted on an unbound variable — the log line read a name that did not exist in the script — so the chunk never reached the state file and the supervisor exited 1 before it wrote a single row. The smoke test that caught it is a single keyword through `CAKE_KEYWORDS`, which is also how the supervisor is exercised on its own.

- **A regression test pins the shape.** `tests/test_tw_cake_supervisor_v189.py` (14 tests) asserts the keyword axis, the budget and keyword list read from the engine, the TW-Raw target, the keyword state key, `--with-jd`, `TRUNCATED` treated as the budget and not a gap, the chain's order for all three Taiwan ranges, the reset covering the Cake state, and the new supervisor being a frozen supervisor the runtime receives.

Frozen-blob movement: `ops/run_chain.sh` and `tests/test_plugin_sync_manifest_v183.py` changed and are re-pinned; `ops/run_tw_cake.sh` and `tests/test_tw_cake_supervisor_v189.py` are pinned for the first time. The freeze moves 20 → 21.

## v1.8.8 — 2026-12-07

Cake answered with nearly half its results, and the crawler threw them away.

Fixed

- **Both of Cake's posting shapes are kept.** The search API answers with two kinds of row and the payload asks for both (`job_source: ["cake", "external"]`): a native posting has a company page (`path` + `page.path`), an external posting — one Cake aggregates from another job board — has none, and carries `id` (a uuid), `job_page_path` (`/job-listings/{slug}-{uuid}`) and `external_company` instead. The parser kept only rows with both `path` and `page.path`, so every external posting was dropped on the floor.
- **The three differences between the shapes are fixed, and they are the whole of the adapter's knowledge of the shape.** An external posting's identity is its uuid, lowercased, read from `id` or from the uuid at the tail of `job_page_path`; its URL is `https://www.cake.me{job_page_path}`, carried in `detail_url` because there is no company page to build one from; its company is `external_company.name`. Its location is `locations[0]`, the same shape native rows use.
- **The detail fetch treats both shapes the same way.** It uses `detail_url` when the posting carries one and falls back to the list `description` exactly as it does for a native posting, so a posting whose page cannot be read still keeps a JD.
- **The Sheet round trip holds.** The E column holds the full `job-listings/...` URL and `parse_sheet_row_to_key` reads the uuid back out of it, so an external posting written to the tab still de-duplicates against the next run. A uuid is also inferred as source `cake` when a seen record carries no source field, so an external posting never falls back to the `unknown` identity.

Measured on 2026-12-07, 9 keywords × 3 pages, 270 raw rows:

| Row shape | Rows | Kept |
|---|---|---|
| native (`cake`) | 147 (54.4%) | **all** |
| external | 123 (45.6%) | **none — before this release** |

The symptom is a quiet zero rather than an error, which is why it is worth naming here. "director of product" and "產品總監" each returned a page of nothing but external rows and produced no postings at all, while the coverage verdict said `COMPLETE`: the cutoff boundary had been proved, because the boundary is proved by what the API returns, not by what the parser kept. A source that asks the API for two kinds of rows and then discards one of them is not collecting less than it was asked for — it is reporting a coverage it did not have.

- **A regression test pins it.** `tests/test_cake_external_postings.py` (12 tests) asserts both shapes survive the parser, that the external identity, URL and company are the fixed ones above, that a row with neither shape is still dropped, and that an external URL round trips to the same `(source, job_id)` key.

No frozen blob changed: the Cake adapter is not one of the pinned files. The freeze moves 19 → 20 to re-pin the contract and to include the new test.

## v1.8.7 — 2026-12-07

The JobStreet round wrote nothing, and every chunk said it had finished.

Fixed

- **The JobStreet detail request goes out as a browser would.** `DETAIL_HEADERS` carried a hand-written `User-Agent: Mozilla/5.0` — a UA token with no browser version — and that overrode the impersonation profile the HTTP client brings. Cloudflare reads it as a bot and answers with its managed challenge: HTTP 403 and a "Just a moment..." page instead of the posting. The adapter now sends `Accept` and `Content-Type` and lets the impersonation profile provide the browser identity.
- **A detail request that cannot be read is still a posting without a JD**, and the Sheet writer still skips it. What changed is that the request is now one the website answers 200 for, so the postings that were being collected and then discarded come back.

Measured on 2026-12-07, same exit, same endpoint, same operation:

| Detail request | Answer |
|---|---|
| `User-Agent: Mozilla/5.0` (bare) | **403** Cloudflare challenge |
| full Chrome User-Agent | **200** with the posting's content |
| no User-Agent (impersonation profile) | **200** with the posting's content |

- **A regression test pins it.** `tests/test_jobstreet_detail_ua.py` asserts the detail headers carry no hand-written User-Agent, so nobody puts the bare token back.

The symptom of getting this wrong is a silent zero rather than an error, which is why it is worth naming here. The list request travels as GET and kept answering 200, so the crawl looked alive and every chunk reported success, while every detail fetch was refused. A posting whose JD never arrives is skipped by the Sheet writer, so the whole JobStreet round wrote nothing and still looked like a complete run: eleven chunks, all `EXIT=0`, all `written: 0`. The same rule the 104 adapter already follows — a source-specific bot-protection requirement is part of the source's contract — applies to every request a source makes, not only to the one that happens to fail loudly.

## v1.8.6 — 2026-12-02

JobStreet's list API was gone, and the run said it had finished anyway.

Fixed

- **The JobStreet list is read through the GraphQL `jobSearchV7` operation on the website's own endpoint.** The REST list API the adapter used before (`/api/jobsearch/v5/search`) answers 403 for every request — and not just for this crawler: a real browser gets 403 too, and the website's own pages no longer call it. That is an upstream change, not a local block, so the REST path was replaced rather than retried. The GraphQL list answers 200, its page one returns the job ids in the same order the website's own page shows, and twelve consecutive requests produced no 429.
- **The list request travels as GET, with `query` and `variables` in the query string.** The list page therefore keeps using `session.get(...)`: the 30/60/90s retry ladder and the frozen fake-session contract are unchanged by the move, and a fake session that only implements `.get()` still drives the whole ladder.
- **The GraphQL filter carries its unit.** `listedAt` is `"7d"`, never `"7"` — GraphQL rejects the bare number with a `JobSearchV7ListedAtFilter scalar error`. The work type is a list, and the URL keeps `keywords` and `page` as echo parameters that GraphQL ignores, so the log stays readable and the harness can still tell which keyword and page a request was for.
- **The list parser reads both payload shapes.** A work arrangement is a list of labels in GraphQL and an object in REST; a location is an object with a display name in GraphQL and a list of labels in REST. Both parse into the same job dict, and the pool size is read from `totalCount` or from `pagination.resultCount`.
- **A GraphQL error body is a failure, not an empty page.** GraphQL reports errors with HTTP 200 and an `errors` key. Reading that as "this page has no postings" ends the crawl silently — the soft stop sees a short page and the keyword stops on page one — so the list fetch counts it as a failed attempt and walks the retry ladder.
- **A list that cannot be read is never reported as a pool that ran out.** On 2026-12-01 every one of the eleven JobStreet chunks printed "無資料，結束", exited 0, and was recorded as *pool 到底 / complete*, while the API had been answering 403 the whole time: the run looked successful and had collected nothing. `crawl_list` now returns the postings of the keywords that worked and names the keywords that failed; the engine raises `ListCrawlError` and exits 3 after writing what it has. A legitimately empty page still exits 0 — the end of a pool is an end, and a list that could not be read is a gap, so the supervisor retries the chunk instead of recording the gap as complete.

Added

- **`tests/test_jobstreet_graphql.py` (25 tests)** pins the new transport: the URL shape, the `listedAt` unit, the filter, the echo parameters, both payload shapes, the pool size from either shape, the GraphQL error body walking the retry ladder, and the difference between a pool that ran out and a list that could not be read.

Acceptance

- 983 passed, freeze v18 (29 pinned blobs — this release changed no frozen blob and added one), hygiene PASS, sync-manifest PASS, ruff/mypy clean.
- The SG 7d run against the live API: LinkedIn wrote 250 rows, JobStreet wrote 816 across eleven chunks, every chunk `EXIT=0` with no list failure and no false success, and the Sheet holds 7345 rows.

## v1.8.5 — 2026-11-26

A release was six things to remember, and the tag never matched the version.

Added

- **`ops/release.sh` makes a release one command.** It runs the guards, pushes, tags, syncs the plugin runtime and the working copy, and verifies all three byte for byte — in that order, and nothing is pushed or tagged before every guard has passed. A tree with uncommitted changes stops it before it does anything. `--dry-run` runs everything except the push and the tag.
- **`ops/check_version_line.py` fails closed when the version line disagrees with itself.** The version appears in the package metadata, the lock file, the engine, the two MCP server identities, the plugin manifests and the Agent Skill; any two of them drifting apart means the thing you are running is not the thing you think you are running, and a tag could land on a commit whose metadata says a different version. The check runs in CI and as the release's own preflight.
- **CI turns a pushed tag into a GitHub Release.** The tag itself is still created locally, by `ops/release.sh`, after the guards pass — whether a change is a release is a person's decision, not the pipeline's. The Release object needs no credential on this machine, so CI makes it, using the token GitHub mints for the run. The release notes are the matching section of `CHANGELOG.md`.

Changed

- The `v1.8.0` through `v1.8.4` tags now exist. They did not: the Releases page still showed `v1.2.1` from August, while `main` had moved six versions. Each tag is annotated the way the older ones are and points at the commit that carried that version.

Fixed

- **The release's own checks could be read as passes.** The first version read git status and treated a failure as "the working tree is clean" — so in a directory that is not a checkout at all (the fresh-install harness copies the repository without its `.git`) the release walked past its own first gate and carried on towards the push. A check that cannot read the tree is not the same answer as a tree that is clean. The release now refuses to start outside a checkout, refuses to start when it cannot read the git status, and refuses to start without a venv.
- **The scripts that run from a temporary copy of themselves could delete the original — and could run each other in a loop.** All three of them — the two syncs and the release — copy themselves to a temporary file and run that, because bash reads a running script incrementally and each of them overwrites the directory it lives in. The state that says "you are already the copy" is exported, so a child process inherits it. A child that inherited it skipped the re-exec and ran the original in place, where a cleanup naming the running script deleted the original: the release script's own pytest run left `ops/release.sh` gone from the repository. Worse, the same inherited state carries the path the script treats as its own origin, so that child resolved the *parent's* repository — and the release script ran its own release in a loop, each layer starting a pytest that started the next layer. The re-exec is now keyed on comparing the running script's own path with the temporary copy's path, so a child that inherits the state re-execs on its own terms and works on its own directory, and the cleanup names the temporary copy explicitly. The three scripts also use separate state names, so one cannot suppress another's re-exec.

- **The release did not check that an existing tag points at HEAD.** A tag is the record of which commit a release was, so a tag that points somewhere else means someone moved it — and the release would have carried on and reported that the tag was already there. The release now refuses to start when the tag for the version being released does not point at HEAD, and it says plainly that it will not move a published tag.

- **The plugin manifest drifts, and nothing kept up with it.** The manifest is a Mavis-specific file, so the plugin sync preserves it — which means a sync never updates it either, and it falls behind on its own. The plugin runtime was two versions behind by the time v1.8.5's own verification looked, and the version-line check is what said so. The release now updates the manifest before it syncs, and `ops/update_plugin_manifest_version.py` does it.

Acceptance

- `tests/test_version_line_v185.py` (6 tests) runs the checker against throwaway trees: a consistent tree passes, one drifted carrier fails and names both values, a missing carrier fails, the Mavis plugin manifest is optional because it lives in the plugin runtime, and it is checked when it is there.
- `tests/test_release_script_v185.py` (7 tests) covers the parts that end before anything is pushed or tagged: the usage, the rejection of an unknown argument, a dirty tree stopping the release, a directory that is not a checkout stopping it too, a tag that does not point at HEAD stopping it too, and the order of the script — the guards before the push.
- `tests/test_plugin_manifest_version_v185.py` (5 tests) covers the manifest updater: it moves the manifest to the engine's version, `--check` reports drift without writing, a missing manifest is not an error, and updating twice is stable.
- `tests/test_reexec_self_deletion_v185.py` (10 tests) covers all three re-exec scripts: a child that inherits the state does not delete the script, the temporary copy is cleaned up afterwards, each script keys its re-exec on its own path, and a copy of the release script works on its own directory rather than the parent's.
- 986 passed, freeze v17, hygiene PASS, sync-manifest PASS, ruff/mypy clean.

## v1.8.4 — 2026-11-25

The working copy was kept in sync by remembering to remember.

Fixed

- **The upstream→working-copy link was a hand-typed copy loop.** The three placements had a command for two of the three links — `git push` to GitHub, `scripts/sync-from-repo.sh` to the plugin runtime — while the third lived in someone's memory. v1.8.3 is how that showed up: the working copy was missing the whole `ops/` directory, 35 tracked files, until the loop was run by hand. `scripts/sync-working-copy.sh` makes the third link a command too, carrying the same rules the other two carry: the file list is the upstream checkout's tracked set and never the working copy's own `git ls-files`, the copy merges and never deletes a file the working copy owns alone, the private state (`.env`, `.secrets`, `seen_jds.jsonl`, the JD caches) neither travels nor is touched, and `--verify` reports a file that differs or is missing instead of passing.
- **The working-copy sync also runs from a temporary copy of itself**, for the same reason the plugin sync does: it copies `scripts/` over the working copy's own, and bash reads a running script incrementally.

Acceptance

- `tests/test_working_copy_sync_v184.py` (8 tests) runs the real script against a throwaway upstream and a throwaway working copy: the tracked files land, the private state does not, a file the working copy owns alone survives, `--verify` reports drift without touching anything, a missing file is drift, and the sync repairs drift.
- 958 passed, freeze v16, hygiene PASS, sync-manifest PASS, ruff/mypy clean.

## v1.8.3 — 2026-11-25

The repository held the supervisors, but the sync never carried them.

Fixed

- **The plugin runtime was never going to receive `ops/`.** v1.8.2 put the 33 crawl supervisors and the tooling around them into the repository, but `scripts/sync-from-repo.sh` merges only the directories on its manifest, and `ops` was not on it. Thirty-five tracked files — every supervisor, every pool probe, the chain runner, the state reset tool — existed in the repository and would never arrive in the runtime that actually executes them. The crawl supervisors are frozen baseline behaviour (contract item 42b), so a runtime copy that drifts from the repository's copy runs behaviour the baseline does not describe. `ops` is on the manifest now, and the manifest itself is frozen: it is the mechanism that gives the upstream repository, the plugin runtime and a working copy the same bytes for every tracked file, so a change to it would change what "the same build" means.
- **The sync overwrote the script it was running.** `scripts/` is on the merge manifest, so a sync rewrites `scripts/sync-from-repo.sh` while that script is still executing it. bash reads a running script incrementally, and the read offset does not move when the file's length changes, so the next segment was parsed from the wrong place and the run died on `syntax error near unexpected token '('` — after the merge, before the verify. It only showed up once the script itself changed, which is exactly when it was needed. The sync now runs from a temporary copy of itself, so the file on disk may change underneath it.

Added

- **`scripts/check_sync_manifest.py` fails CI when a tracked file is not covered by the manifest.** It runs where the tracked set is authoritative — the upstream checkout — and checks that every file `git ls-files` reports is either a named root file or inside a merged directory, that every manifest entry exists and is not empty, and that the private state (`.env`, `.secrets`, `seen_jds.jsonl`, `local_tools`, the Mavis-specific files) is on the preserve list rather than on the travel list. This is the check that would have caught v1.8.2. It recognises the upstream checkout by its origin remote and reports that it does not apply anywhere else: the plugin runtime and a working copy have their own tracked files, and judging those against the manifest would report files that are deliberately not carried.
- **`tests/test_plugin_sync_manifest_v183.py` (12 tests)** guards the same property from inside the test suite, and it reads the tree next to the manifest rather than git, because the same tree exists in three places with three different git histories: `ops` is on the merge manifest, every frozen supervisor travels with it, every merged directory exists and is not empty, every top-level directory of the tree is covered by the manifest, private state is never carried and always preserved, and the guard skips a checkout that is not the upstream one.

Changed

- **The stale script copies are gone from the runtime directory.** There were 33 of them, unversioned and with hard-coded paths, byte-different from the repository's copies only in how they resolved their paths. Two copies of a supervisor that can both be launched is one too many, and the repository's copy is the one that is version-controlled. The runtime directory now holds logs and state only.
- `RULES.md` gains a section on how the three placements are kept identical, including the two mistakes that cost this release: a tracked directory missing from the merge manifest, and comparing a placement against its own file list instead of the upstream one.

Unchanged

- The engine's behaviour is untouched. The contract gains three items (46–48) about how the sync carries the frozen supervisors and where a crawl is launched from; nothing about how a crawl fetches, paces, deduplicates or writes changed. The pacing budgets, the page spans, the parallel detail fetches and the Sheet write path are all as they were in v1.8.2.

## v1.8.2 — 2026-11-25

The operational half of the crawler was living on one machine and nowhere else.

Added

- **`ops/` — the crawl supervisors and the tooling around them are now in the repository.** 33 scripts that used to exist only in `~/.minimax-agent/projects/.runs/`: the SG and TW chunked supervisors, the JobStreet keyword-axis supervisor, the chain runner, the state reset tool, the China runners, and the pool-depth probes. They encode the things a live run taught us — the page-span chunk plans, the `tw_paused.flag` switch, the state-file key format, the "pool exhausted is an end, not a gap" rule, and how each source's pool depth was measured — and none of it was version-controlled. Losing one of those files meant re-deriving it from logs.
- Every path in those scripts is now resolved from the environment (`JOBS_SCRAPER_DIR`, `JOBS_SCRAPER_RUNTIME_DIR`, `UPSTREAM_DIR`, `SHEET_ID`) with the previous location as the default, so the same script runs on another machine. The two China runners used to carry a hard-coded spreadsheet ID; they now fail closed when `SHEET_ID` is unset, which is the same rule the engine itself follows.
- Scripts call each other relative to their own directory, so the repository copy is the single source of truth and the runtime directory holds only state.
- `ops/README.md` documents the layout, the state-file convention and the trap it carries, how to launch a crawl through `launchctl`, how to measure a pool, and how to back up the private state without putting it on GitHub.

Unchanged

- The engine's behaviour is untouched by this release: the contract, the pacing budgets, the page spans, the parallel detail fetches and the Sheet write path are all as they were in v1.8.1. The four crawl supervisors are added to the frozen baseline, because the contract already describes how a supervisor treats a span beyond the pool.

## v1.8.1 — 2026-11-25

The 104 budget was never applied to the requests that mattered.

Fixed

- **The 104 list was paced at the global 3–10s, not at the 1.0–2.0s v1.8.0 promised.** 104's list paging runs inside the adapter's own `ThreadPoolExecutor` workers, and a fresh thread in Python 3.11 starts with a clean context — so the source the engine had pinned in the main thread was invisible in the worker, and every 104 list page fell back to the global budget. A live TW 7d run showed it: list sleeps of 4.8s, 6.8s, 9.4s, 4.9s and 3.2s, while the detail fetches in the same run slept 1.5–1.7s, the 104 value. The contract already required a worker to set the source itself (items 36 and 44); the implementation did not, and v1.8.0's own test missed it because it stubbed `crawl_list` out entirely and therefore read the main thread's context variable. The pacing hook is now invoked inside the worker thread, which is where the source is pinned.
- **The 104 budget is chosen by aggregate request rate, not by the gap between two requests.** 104's list API is sensitive to how many requests are in flight at once: eight keyword workers at 1.0–2.0s each is an aggregate 2.1 req/s and was answered with 403 at the start of a run (recovered by the 30/60/90s ladder), while a single worker at 1.0–2.0s is an aggregate 0.5–1.0 req/s and walked 50 pages — 1,010 postings — with zero failures. One keyword in flight now uses the 104 budget; several keywords in flight keep the global budget, which is the aggregate rate 104 has always been crawled at.

Acceptance

- `tests/test_sleep_worker_propagation_v181.py` (6 tests) walks the adapter's real worker path: the pacing happens off the main thread, the source is visible there, a single keyword lands inside the 104 budget and not inside the global one, and a parallel crawl lands in the global budget. Reverting the engine fix fails three of them.
- 936 passed, freeze v13, hygiene PASS, ruff/mypy clean.

## v1.8.0 — 2026-11-24

The crawl was not slow because the network was slow. It was slow because the
engine waited.

Fixed

- **80% of a run's wall time was `time.sleep()`.** Measured 2026-11-24 against the live APIs: a JobStreet list page costs 0.80s of network time, a JobStreet JD 0.29s, a LinkedIn list page 0.92s — and the engine then slept 3–10s (6.5s on average) after *every* request. The sg 30d JobStreet phase made 1,750 requests over 3h51m: 80% sleeping, 6% on the wire, 14% on process start-up and the sheet read.
- **Every source now owns its pacing, and the adapter is where that budget lives.** JobStreet paces at 0.5–1.0s — its public list API and GraphQL endpoint survived a stress test of 0.5s between requests across 200 requests with zero failures, and 10 req/s with zero failures. LinkedIn paces at 1.5–3.0s: the Guest API really does return 429, so it stays conservative and keeps its 30/60/90s retry ladder. 104 paces at 1.0–2.0s: its detail API survived 59 requests at 0.3s apart with zero failures, and its list API — which had **no** general pacing at all, so eight keyword workers hit it without a pause — was answered with 403 after one dense burst. Cake stays at 3–10s, because Cake answers 429 at 2–5s. A budget can be overridden from the environment (`JOBS_SCRAPER_<SOURCE>_SLEEP_MIN` / `_MAX`) without touching the code.
- **Chunks crawl a page span instead of re-crawling the whole prefix.** The supervisors used the cumulative style — chunk *N* crawled pages 1..*N* — so every earlier page was fetched again on every chunk. The 30d JobStreet run made 2,179 page fetches for a pool that needs ~406: a 5.4× redundancy, and 7.5× for `product lead` alone (1,260 fetches for 169 pages). LinkedIn paid 3.55× the same way. A chunk now owns a span (`--start-page` / `--max-pages`) and crawls only its own pages; cross-chunk de-duplication is unaffected, because the seen file and the pre-detail dedup against the target tab both survive across processes.
- **Detail fetches run in a thread pool.** They were a sequential `for` loop, so every detail's sleep stacked into the wall time. The pool defaults to 3 workers (like Cake's) and can be set with `JOBS_SCRAPER_JD_WORKERS`. The threads do network I/O and nothing else — the seen file, the counters and the output order stay in the main thread, so `seen_jds.jsonl` cannot interleave and the Sheet's row order does not change.
- A span beyond the pool returns no data, and that is an end rather than a gap: the supervisor records it as "pool exhausted" instead of retrying it or reporting a coverage hole.
- The 104 adapter honours a page span as well, and it paces its list pages, not only its details.

Acceptance

- `tests/test_sleep_budget_v180.py` (12 tests) pins the per-source defaults, the environment override, the fallback on a malformed or inverted range, and that the engine's sleep follows the source being crawled.
- `tests/test_page_range_chunks_v180.py` (12 tests) pins that a span touches only its own pages, that consecutive spans cover every page exactly once, that the cumulative style demonstrably re-crawls, and that the soft stop still fires at the pool end.
- `tests/test_jd_parallel_v180.py` (11 tests) pins that the workers really overlap, that a single worker stays sequential, that the seen file is only written from the main thread, and that the output order matches the input order.
- 922 passed, freeze v12, hygiene PASS, ruff/mypy clean.

## v1.7.0 — 2026-11-24

A Sheet write never overwrites a row that holds data.

Fixed

- **415 collected rows were destroyed by the sg 14d run.** The write start was always "the first blank row in the sheet", and the run wrote its rows from there. The sheet carries a hole in the middle when a previous run was killed after writing part of a batch, and a write of 159 rows into a one-row hole overwrites the 158 rows of data below it. On 2026-11-24 that is exactly what happened: the LinkedIn 100-page chunk landed in a hole at row 2860, and the JobStreet chunks that followed landed at 3019 and overwrote rows that were already there — 415 rows of collected jobs gone.
- The destroyed jobs then cost more than the rows: they were no longer in the sheet, so the pre-detail dedup stopped skipping them and the next run fetched their JDs again for nothing.
- The write start is now resolved once the number of rows is known. A hole is used only when the whole write fits into blank rows; otherwise the run appends at the end. A hole that fits is still filled, so the normal case is unchanged, and a write can never destroy a row that holds data.

Acceptance

- `tests/test_sheet_write_start_v170.py` (8 tests) pins that a one-row hole is still filled when one row is written, that a hole too small for the write falls back to appending, that a run of blank rows is used only when it fits, that a hole at the tail is used, and that the key collection is unaffected by a hole.
- The write path resolves the start inside `push_to_sheet`, so the subprocess worker (which calls the same function) is covered too.

## v1.6.9 — 2026-11-24

The 104 source talks to 104 the way a browser does — or it talks to nobody.

Fixed

- **104's jobs search API was answering 403 and nobody noticed.** The homepage returned 200, but `/jobs/search/api/jobs` returned a block page for every request. Two things were missing: the `sec-fetch-dest` / `sec-fetch-mode` / `sec-fetch-site` header group (a browser's XHR always sends them and 104's bot protection looks at them), and the shared proxy resolution — a direct request from this machine is refused as well, the proxy is not. The adapter now sends both, together with `x-requested-with: XMLHttpRequest` and `Origin`.
- The 104 list and detail fetches now pass `proxies=resolve_proxies()`, so the 104 adapter obeys the same single resolver as LinkedIn, JobStreet and Cake. It has no source-specific proxy variable of its own.
- The symptom was the dangerous kind: an empty crawl, not an error. `無資料，結束` with exit 0 looked like "Taiwan has no product jobs this week". It did not — the request never reached the API.

Acceptance

- `tests/test_onezerofour_headers_proxy.py` (7 tests) pins the three `sec-fetch-*` headers, `x-requested-with` and `Origin`, that the detail request keeps its own referer, that the list and detail fetches pass the resolved proxy, that no proxy configured means a direct connection, and that the adapter reads no proxy variable of its own.
- Verified against the live API: the list page returns 22 postings and the detail API returns the full job description.

## v1.6.8 — 2026-11-23

A five-keyword crawl that crawled one keyword.

Fixed

- **Every JobStreet keyword now runs to the end of its own pool.** The list API takes one keyword per request, so the crawl runs the keyword set one after another and de-duplicates by `job_id` across them — but the soft stop that ended a keyword counted the postings that were new to the *whole crawl*. After the first keyword had filled the shared `seen` set, every later keyword saw almost nothing "new" on its first page and stopped there: four of the five keywords were abandoned on page 1, and the 7d run produced ~250 postings where the API's own totals promise ~2,600. The signal now measures the postings that are new to *that keyword*, so each keyword pages to the end of its own results, while a posting two keywords both match is still returned once.
- **The page budget follows the largest keyword.** Once every keyword crawls its own pool, a budget sized for the first keyword truncates the others. The budgets are re-pinned to the largest pool the API reports (Singapore, 2026-11-23: `product manager` 520, `product director` 382, `director of product` 394, `head of product` 184, `product lead` 1109 for 7d): `1h` 20 pages, `24h` 20, `3d` 40, `7d` 73, `14d` 120, `21d` 168, `30d` 220. v1.6.7's `1h` / `24h` / `3d` budgets were below even that, so they are raised together — otherwise the soft-stop fix would only trade one kind of truncation for another.
- **A failed keyword no longer costs the whole run.** A keyword that exhausted its retries ended the entire crawl, discarding the other keywords' postings. Per-keyword crawling multiplies the request count by five, so a single failure aborting everything is a regression the change itself introduces; the failure now ends that keyword only, and stays visible — the `FAIL` line is still printed, and the crawl ends with a summary of which keywords failed.

Cost

- JobStreet list requests multiply by about five (each keyword now pages to its own pool), and the unique postings multiply by about seven — the 7d run is expected to yield roughly 1,800 postings instead of ~250. The JD fetch is one request per unique posting, so the run gets longer in proportion. The list API tolerates the request rate (measured: 200 requests at 0.5s pacing, zero failures).

Acceptance

- `tests/test_jobstreet_per_keyword_v168.py` (8 tests) pins the per-keyword soft stop (a later keyword is not stopped by an earlier one, a keyword with a nearly empty page stops there, a keyword runs to its own pool end), the unchanged cross-keyword de-duplication, the failure isolation, and the budgets (they cover the largest measured pool, and no budget shrank). The three behavioural tests fail against the v1.6.7 adapter.
- The behaviour-equivalence freeze moves to `freeze_version 13` with a new keyword-coverage invariant section.

## v1.6.7 — 2026-11-23

Two budgets that were guesses, and a 400 that was retried for three minutes.

Fixed

- **The budgets now cover Singapore, not just Shanghai.** v1.6.6 pinned the LinkedIn page budgets to Shanghai's pool depths. Singapore's pools are deeper for every long range — 7d holds about 600 postings against Shanghai's 400 — so v1.6.6's budgets still truncated a Singapore run. The budgets are now pinned to the deepest measured pool per range across both cities: `1h` 8 pages, `24h` 15, `3d` 35, `7d` 80, and 100 for `14d`/`21d`/`30d` — where 100 is the Guest API's own pagination ceiling rather than a guess.
- **JobStreet's budgets were never measured at all.** The table carried a comment predicting ~600 unique postings for 7d; the actual result was ~250, because the five keywords share one `seen` set and the 50% soft-stop abandons four of them on their first page. The API states its own totals, and they are much larger than the budgets: 7d's largest keyword matches 955 postings, 14d's 1670, 30d's 3251 — against budgets of 15, 30 and 25 pages. The budgets are now sized for the largest keyword's pool plus headroom.
- **A non-429 4xx on a LinkedIn list page no longer burns the retry ladder.** The adapter's own docstring — and the frozen contract — say a 4xx other than 429 is a caller bug and is raised without retrying. The code did the opposite: `raise_for_status()` raised inside the `try`, the broad `except Exception` caught it, and the page was retried four times (30+60+90s) before the crawl gave up. It now raises `FatalListPageError` immediately, exactly like the JobStreet adapter.
- **The Guest API's pagination ceiling is an end, not a failure.** `start=1000` answers HTTP 400 rather than an empty page (measured: `start=990` → 200 with an empty body, `start=1000` → 400). A crawl that reached it aborted the whole chunk, and the supervisor read the FAIL as a coverage gap. It is now recognised as "there is nothing more to page", so the crawl ends with what it collected.

Acceptance

- `tests/test_crawl_budget_v167.py` (11 tests) pins every LinkedIn budget to its measured pool, every JobStreet budget to the API's own totals, that no budget shrank, that the time filters are unchanged, that a non-429 4xx is not retried, that a 429 still is, and that a crawl reaching the pagination ceiling ends with what it collected and without a FAIL.
- The behaviour-equivalence freeze moves to `freeze_version 12` with a new pagination-ceiling invariant section.

## v1.6.6 — 2026-11-22

A crawl that stops early still reports success, and a dedup pass that reads the wrong tab still looks like it worked. Both happened.

Fixed

- **A range's page budget now covers the pool that range actually has.** The LinkedIn range table gave `30d` a 25-page budget — 250 postings — while Shanghai's 30-day pool holds about 700. The crawl stopped at the budget, the run reported success, and the postings past the budget were never seen at all: the 2026-11-22 Shanghai 30d run collected 700 postings where the default would have collected 250. The same held for every other range. Measured against the live Guest API on 2026-11-22 by walking the list API until it answered with an empty page (Shanghai, geoId `107388191`): `1h` under 50, `24h` about 100, `3d` about 250, `7d` about 400, `14d` about 290, `21d` about 300, `30d` about 700 postings. The budgets are now `5 / 15 / 35 / 55 / 40 / 45 / 95` pages. A budget is a ceiling, not a target — the crawl ends itself after two consecutive pages with no new posting — so a city with a small pool still stops early and a wider budget costs it nothing. The time filters themselves are unchanged, and an explicit `--max-pages` still overrides the default.
- **The pre-detail dedup reads the tab the run is about to write to.** The dedup pass that skips postings already on the Sheet *before* fetching their JD resolved its worksheet from a label→gid table in which `"LinkedIn / Minimax"` always pointed at `SG-Raw`. A China run therefore compared its postings against Singapore's tab, kept every one of them, and paid for a full JD fetch round that the Sheet writer was going to discard anyway. Only the cross-run JSON cache hid the cost; a cache miss meant a whole extra JD crawl for postings that were never new. The target gid is now resolved with the same precedence the writer uses — explicit `--gid`, then the `#gid=` inside `--to-sheet`, then the label mapping — and threaded into the loader, into the generated worker and into `main()`. With no target given, the label mapping still applies, so the Singapore and Taiwan flows behave exactly as before.
- **The release pipeline is green again.** v1.6.5 bumped `pyproject.toml` but not `uv.lock`, so CI failed at its first gate (`uv lock --check`) and stayed red on GitHub. The lockfile is regenerated and the Agent Skill's version line — which had been left behind at v1.6.4 — moves with the rest of the build.

Acceptance

- `tests/test_linkedin_range_pages_v166.py` (7 tests) pins every range's budget to its measured pool depth, that no budget shrank, that the time filters are unchanged, that the engine uses the adapter's table, and that an explicit `--max-pages` still wins.
- `tests/test_pre_dedup_target_gid_v166.py` (17 tests) pins that an explicit gid beats the label mapping, that the label mapping still applies without one, that an unknown label is still rejected without one, that the gid reaches the loader and the generated worker (as a Python literal), that a job already on the target tab is dropped before any JD fetch, and that `main()` hands the resolved target to the dedup pass.
- The behaviour-equivalence freeze moves to `freeze_version 11` with new crawl-budget and Sheet-target invariant sections; the frozen v1.3.0 golden stays untouched.

## v1.6.5 — 2026-11-21

Two LinkedIn Guest API failures that could end a run quietly.

Fixed

- **A legitimately empty list page no longer kills the crawl.** LinkedIn's "no results" page is 26 bytes: `<!DOCTYPE html>\n\n<!---->`. Scrapling builds no root element for that body, so the list parser raised `AttributeError: 'NoneType' object has no attribute 'xpath'` — inside the parser, outside the crawl's own error handling. One empty page ended the page loop, the chunk and the run: on 2026-11-21 all three chunks of the Hangzhou crawl died this way and **zero** rows reached the Sheet, while the run still reported a clean exit. The parser now treats a body it cannot root as **zero jobs**, so the crawl's own empty-streak rule decides the results are exhausted and moves on to the next page. An empty page stays a legitimate answer — it is *not* retried, exactly as before.
- **A throttled JD fetch no longer makes a posting disappear.** `fetch_jd` gave up on the first HTTP 429. A job whose JD never arrived has no JD text, and the Sheet writer skips such a row entirely — so a rate-limited request did not fail the run, it just dropped a posting (4 of the first 10 Shanghai jobs on 2026-11-21). The JD fetch now uses the same 30/60/90s ladder as the list fetch: 429, 5xx and connection errors are retried (four attempts), any other 4xx is still a caller bug and is not retried.

Neither fix is China-specific — the empty page and the 429 are properties of the Guest API and hit every source and every region the same way.

Acceptance

- `tests/test_linkedin_resilience_v165.py` (12 tests) pins the empty page parsing to zero jobs, that a crawl keeps going past an empty page and still collects the jobs of the next one, that an empty page is not retried, and the JD ladder: a 429, a 5xx and a connection error are retried and then succeed, four 429s report the rate limit, a 200 and a non-429 4xx are not retried, and the engine still injects the sleep hook.
- The behaviour-equivalence freeze moves to `freeze_version 10` with a new LinkedIn-resilience invariant section; the frozen v1.3.0 golden stays untouched.

## v1.6.4 — 2026-11-19

China is three cities now, and a China posting carries no visa judgement.

Added

- **Hangzhou and Shenzhen are regions of their own.** `China` was Shanghai; it now is one of three. `region="Hangzhou"` and `region="Shenzhen"` crawl their own city and write into the same `China-Raw` tab, resolved through a new tab-base rule in `region_policy.py` (`REGION_TAB_BASE`) instead of the plain `<REGION>-Raw` naming. Aliases work too: `hz` / `杭州`, `sz` / `深圳`.
- **Both geoIds were verified against the live Guest API**, not copied from a list: `Hangzhou` is `101821877` and `Shenzhen` is `106750182` (LinkedIn GEO typeahead), and a real list fetch for each returns postings located in that city. They sit in the LinkedIn adapter's preset table, so `--location Hangzhou` and `--location Shenzhen` work on the CLI as well.
- The city regions are **opt-in**: the default region set stays `SG` / `TW` / `China`, and the expected-tab list is de-duplicated so initializing several China regions never creates `China-Raw` twice.

Changed

- **China-specific visa judgement is gone.** `Chinese citizens only`, `PRC nationals only`, `must be a Chinese citizen`, `僅限中國公民`, `必須為中國公民`, `上海戶口優先`, `中國人優先` and `大陸人優先` no longer produce any visa signal, because a Taiwan resident can take a permit into mainland China.
- The generic coverage was deliberately kept and strengthened: a Singapore or Taiwan posting that requires any citizenship is still a HARD signal. A nationality-agnostic `must be a <nationality> citizen/national` pattern replaces the deleted Chinese/PRC-specific one so a Singapore posting that asks for a Chinese citizen is not silently downgraded. The Singapore-only gate on the Sheet's visa column is unchanged, and China rows were never evaluated in the first place.

Acceptance

- `tests/test_china_regions_v164.py` (12 tests) pins the two geoIds and that they stay distinct, the CLI preset resolution, the city aliases, the tab-base rule, the de-duplicated expected-tab list, the initializer plan that creates `China-Raw` once, the seven China phrases that now produce no signal, and the Singapore/Taiwan citizenship phrases that must still be HARD.
- The MCP contract tests and the frozen golden region enum grow to `SG | TW | China | Hangzhou | Shenzhen`.
- The behaviour-equivalence freeze moves to `freeze_version 9` with a new China-region invariant section.

## v1.6.3 — 2026-11-19

The crawl path can be told which way out to take.

Fixed

- The LinkedIn Guest API started answering a direct request with **HTTP 451** ("Unavailable For Legal Reasons") from this machine, so every LinkedIn chunk ended with `無資料，結束` and the run collected nothing. The Google Sheets API times out on a direct connection here for the same reason: the egress IP is filtered.
- Both work through the local proxy. The resolution now lives in one shared helper, `jobs_scraper.sources.resolve_proxies()`, and every adapter that talks to a third party uses it. `JOBS_SCRAPER_PROXY` wins when set, then the standard `HTTPS_PROXY` / `HTTP_PROXY` / `ALL_PROXY`. Nothing is set → direct.
- `CAKE_HTTP_PROXY` keeps its own priority for the Cake source and now falls back to the shared resolution instead of duplicating it.
- The LinkedIn adapter passes the resolved proxy on both its list fetch and its JD fetch, so the crawl does not depend on libcurl picking the variable up implicitly.

Acceptance

- `tests/test_source_proxy.py` pins the priority order, the `host:port` normalisation, the empty-variable fall-through, Cake's own override, that the LinkedIn list and JD fetches pass the resolved proxy, and that the doctor's proxy check reports a direct connection, a reachable proxy and a dead proxy differently.
- `doctor` now reports which proxy is in effect and probes whether it is still reachable — a dead proxy fails every source at once, which is much harder to diagnose than a direct connection.

Also in this release

- `.env.example` documents the proxy variables and why they exist.
- The version line moves to 1.6.3 across the engine, both MCP entrypoints, both plugin manifests, the Agent Skill, `pyproject.toml`, `uv.lock` and the three READMEs.
- The behaviour-equivalence freeze moves to `freeze_version 8`.

## v1.6.2 — 2026-11-19

The Sheet-write worker stops being a multi-megabyte Python file.

Fixed

- `push_to_sheet` builds its worker by generating a Python source file, and the jobs payload used to be serialised into that source as a string literal. A 30-page run serialises to megabytes, and CPython had to pull the whole literal through its tokenizer before the worker could start — a memory spike that lands exactly on the Sheet write.
- On this 8 GB machine that spike is not academic. The box runs with roughly 60 MB of free pages and about 10 GB of swap in use, and macOS's jetsam is actively killing processes — 2026-11-19 12:45:55 `Process knowledgeconstructiond [65607] killed by jetsam reason per-process-limit`.
- The payload now lives in its own JSON file that the worker reads with `json.load()`. The generated worker stays a few kilobytes whatever the run size, so the write path no longer adds a memory spike of its own.

Acceptance

- `tests/test_push_worker_code_gen.py` asserts the generated source stays under 4 KB for a 500-job payload, and that the worker still forwards `gid`, `location` and job titles containing quotes and newlines correctly.

Also in this release

- The version line moves to 1.6.2 across the engine, both MCP entrypoints, both plugin manifests, the Agent Skill, `pyproject.toml`, `uv.lock` and the three READMEs.
- The behaviour-equivalence freeze moves to `freeze_version 7`.

## v1.6.1 — 2026-11-19

The Sheet-write subprocess stops dying before it ever reaches Google.

Fixed

- `sg_product_jobs.py` generated the worker that performs the Sheet write by embedding its arguments with `json.dumps`. That is JSON syntax, but it was being written into generated **Python** source — and `json.dumps(None)` is the bare token `null`, an undefined name in Python.
- `--gid` defaults to `None` (the SG runs carry the worksheet id in the URL's `#gid=`), so **every** run built a worker that died on startup with `NameError: name 'null' is not defined`. The same applied to any `None` argument, such as a `None` location.
- The visible symptom was one line per run: `[PUSH SUBPROCESS WARN] worker fail: NameError: name 'null' is not defined`, immediately followed by `fallback 到 in-process (可能 hang)`.
- The damage was silent. That subprocess exists to put a hard timeout around the gspread write: `timeout_s` cannot interrupt a hung urllib3 socket from inside the process, only `subprocess.terminate()` can. Every run therefore lost the guard and wrote the Sheet in-process, where a hung write blocks the whole run with no bound. The guard had been inert since it was added on 2026-08-29.
- Arguments are now embedded as Python literals (`_py_literal`), so `None` stays `None`, `True` stays `True`, and strings are escaped by Python rather than by a JSON encoder.

Acceptance

- `tests/test_push_worker_code_gen.py` pins the behaviour: the generated code compiles with the default `gid=None` and with a `None` location, it never contains a bare `gid=null`, and executing it against a stubbed engine forwards `gid=None`, an explicit gid, and a title containing quotes and newlines without breaking out of the generated literal.
- The two worker templates moved into `_build_pre_dedup_worker_code` / `_build_push_worker_code`, so the generated source can be tested directly instead of only through a live Sheet write.

Also in this release

- The version line moves to 1.6.1 across the engine, both MCP entrypoints, both plugin manifests, the Agent Skill, `pyproject.toml`, `uv.lock` and the three READMEs.
- The behaviour-equivalence freeze moves to `freeze_version 6`: the five-source contract, the one-adapter-per-source split and the JobStreet retry ladder stay frozen, and the generated-worker literal rule plus its regression test are added to the frozen blobs.

## v1.6.0 — 2026-10-31

The JobStreet list page gets the retry ladder LinkedIn has had since v1.3.1.

Fixed

- A JobStreet list page had no retry at all. Any failure — a connection error, a non-200 status, or a JSON decode error — ended the keyword crawl immediately.
- When the very first page failed, the crawl produced zero jobs, `main()` printed "無資料，結束" and exited 0. The caller therefore saw a **successful** run that had silently collected nothing. The real instance: on 2026-10-30 the 7d run's first JobStreet page hit curl error 56 ("Connection closed abruptly"), wrote zero rows, and still exited 0 — a false success that a supervising runner nearly accepted as a finished chunk.
- Now a 429, a 5xx, a connection error or a JSON decode error sleeps 30/60/90s and retries (four attempts in total), and any other 4xx is raised immediately instead of burning three minutes of backoff on a caller bug. The JobStreet adapter mirrors LinkedIn's ladder exactly.

Acceptance

- A run counts as successful only when the list crawl actually produced pages. The process exit code alone is not evidence that any job was collected — `RULES.md` §3 now states this for JobStreet, and the same rule applies to every source.
- `tests/test_jobstreet_list_retry.py` pins the behaviour: connection error, 429, 5xx and JSON decode error each retry and recover; the ladder stops after four attempts; a non-429 4xx is never retried; a legitimate empty page is an answer, not a failure; and a crawl whose first page recovers keeps its jobs.

Also in this release

- The version line moves to 1.6.0 across the engine, both MCP entrypoints, both plugin manifests, the Agent Skill, `pyproject.toml`, `uv.lock` and the three READMEs.
- The behaviour-equivalence freeze moves to `freeze_version 5`: the v1.5.0 five-source / one-adapter-per-source contract stays frozen, and the JobStreet retry ladder is added to the frozen blobs so it cannot drift either.

## v1.5.0 — 2026-10-26

Stage 2 of the unification: the fetching layer moves out of the engine into per-source adapters.

Structure

- Each active source's URL building, list parsing, and JD fetching now lives in `jobs_scraper/sources/<source>.py` — `linkedin.py`, `jobstreet.py`, `cake.py`, `onezerofour.py`.
- The adapters hold no global state. The HTTP session, the sleep function, and any function one adapter calls from another are injected by the caller, so the retry ladders stay observable and every adapter is exercisable without touching the network.
- `sg_product_jobs.py` keeps the public names as thin wrappers. The wrappers read the session, sleep, and hit function at call time, so patching `sg_product_jobs._cc_session`, `sg_product_jobs.time`, or a source-level function keeps working exactly as before. The engine shrinks from ~3400 to ~2870 lines and keeps what belongs to it: the title skip filter, dedup, Sheet writes, the crawl orchestration, and the CLI.
- The engine's constants alias the adapter's, so `sg_product_jobs.LINKEDIN_*`, `CAKE_*`, `JOBSTREET_*`, and `ONEZEROFOUR_*` keep working.

Contract

- Nothing observable changed. Every source's existing contract tests pass unchanged, and each move was additionally checked by diffing the old implementation against the new one across its whole branch surface — the retry ladder and its trigger conditions, the request payloads and headers, every response and error branch, the per-keyword crawl and cross-keyword de-duplication, the Cake coverage state machine, the 104 slug and work-mode mapping, and the LinkedIn JD fallback.
- The frozen behaviours are untouched: title filter v8.5, the three-phase Sheet write order, cross-source identity, the work-mode values, the retry ladders, and `seen_jds.jsonl` as the single source of truth.
- The equivalence contract moves with the code. `tests/equivalence/test_v130_equivalence.py` now expects the sources package to exist, and an AST check asserts the engine keeps only wrappers — so no behaviour ends up implemented twice.

Also in this release

- The four one-off 104 migration helpers move out of the published tree into `local_tools/`, which the gitignore and the sync preservation list both keep.

## v1.4.0 — 2026-10-26

Single version line. The plugin runtime, working copies, and this repository now carry one identical build.

Restored sources (the v1.3.0 release was LinkedIn-only; all five sources are back):

- `linkedin`, `jobstreet`, `cake`, `104` / `onezerofour` all live in `sg_product_jobs.py`, which owns URL building, list parsing, JD fetch, the title skip filter, dedup, and Sheet row writes.
- `jora` stays retired from active sources (the site closed in 2026) and is kept only for back-compat dedup of historical rows.

Fixed regressions:

- Sheet write order. `_write_rows_to_sheet` now writes `A:D RAW` -> `F:K RAW` -> `E USER_ENTERED`, so the E-column HYPERLINK is the last phase. Previously the formula was written first in the plugin build, and the working copy wrote all of `A:K` in a single `USER_ENTERED` call — which weakened the formula-injection boundary and could leave a live hyperlink behind when a data phase failed.
- LinkedIn list-page 429 hard abort. `fetch_list_page` retries on 429 / 5xx / connection error with 30/60/90s backoff across 4 attempts; a non-429 4xx raises immediately. Without it, one 429 aborted the whole list crawl and long-range runs covered only a fraction of their pages.

Title filtering:

- Skip filter v8.5 (Repair7, qualified) is the shipped default. `SKIP.md` is the semantics authority; the filter logic is a frozen contract and is not changed by this release.

State:

- `seen_jds.jsonl` is now a single source of truth shared by every execution context. Independent copies caused silent duplicates: a job fetched in one context was not recognised in the other and was written to the Sheet twice.

Removed:

- `jobs_scraper/sources/` — an unused duplicate of the LinkedIn adapter with no importer.

Also in this release:

- Version metadata unified to `1.4.0` across `sg_product_jobs.py`, `pyproject.toml`, `.minimax-plugin/plugin.json`, `.codex-plugin/plugin.json`, `server.py`, `server_v1_1.py`, and the Agent Skill.
- `RULES.md` merged into a single public-safe technical reference covering all five sources.

# Changelog

## v1.3.1 — 2026-10-09

LinkedIn list page 429 hard-abort fix.

- Added 30/60/90s backoff retry to `jobs_scraper/sources/linkedin.py::fetch_list_page`.
- Without retry, list page 429 → `r.raise_for_status()` → HTTPError → caller hard abort, leaving 14d/21d/30d runs at 6-12 pages (~57 jobs) instead of the full 30 pages (~286 jobs).
- Retry triggers on 429, 5xx, or connection error; 4 attempts; 4xx (non-429) raises immediately.
- Single page can now sustain up to 3.5 min of backoff (30+60+90s) before giving up.

## v1.3.0 — 2026-09-20

LinkedIn-only source release.

- Removed active Jora and JobStreet network adapters, crawl branches, configuration, and source-specific tests.
- Narrowed CLI and MCP source contracts to linkedin.
- Removed the JobStreet-only BeautifulSoup dependency.
- Preserved read-only parsing of historical Jora/JobStreet tracker/cache rows so existing audits and deduplication continue to work.
- Rebased the active behaviour-equivalence gate on the v1.3.0 LinkedIn-only contract.
- Updated public docs, Agent Skill metadata, CI assertions, and plugin/package version metadata.

## v1.1.1 — 2026-08-24

Narrow repository-hygiene hardening release. Scraper business behaviour is unchanged from v1.1.0.

- Replaced the private-workbook-oriented `RULES.md` with a public-safe technical reference.
- Removed package-author production worksheet metadata from current tracked text, including a legacy CLI help example and historical test literals.
- Added `scripts/check_repo_hygiene.py`, which scans the entire Git-tracked tree for known production identifiers, concrete Google Sheet URLs, service-account identities, and private-key material.
- Replaced the previous hand-picked CI production-ID grep with the repository-wide hygiene guard.
- Updated package, plugin, Agent Skill, MCP server, and `uv.lock` patch-version identity to `1.1.1`.
- Corrected the dependency-file MCP tool-count comment to include `initialize_job_tracker`.
- Moved the stale v1.0 repair-stage status report out of the repository root into `docs/history/v1.0-repair-result.md`, with an explicit historical-only banner.

Explicitly unchanged:

- LinkedIn/Jora/JobStreet URL construction and source crawling behaviour.
- JobStreet GraphQL JD retrieval.
- JD parsing, title filters, dedup, work-mode and visa semantics.
- Google Sheet row-write ordering and A:K scraper ownership.
- Legacy `server.py` behaviour.

## v1.1.0 — 2026-08-23

Added portable Region-Raw / Region-Selected Google Sheet onboarding, the A:AA Job Tracker Schema v1, atomic tracker initialization, and region-aware v1.1 MCP tools without requiring users to configure a worksheet GID.

## v1.0.0 — 2026-08-23

First independently qualified release of the multi-source scraper, local Agent Skill, and local STDIO MCP workflow.
