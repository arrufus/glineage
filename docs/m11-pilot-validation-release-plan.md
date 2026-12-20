# M11 · Pilot validation and release 0.2.0 · Plan

**Status** Closed without the pilot. Steps 1 to 4 and step 7 are done. `0.2.0` was published on 3 December 2026, before the pilot, as the product owner decided. `0.2.1`, which installs on Python 3.12 and later, was published on 4 December 2026. The pilot owner, Aegis Solutions Ltd, agreed the pilot profile on 5 December 2026. On 20 December 2026 the product owner closed Phase 2 before the pilot had started. Steps 5 and 6 and AC-23 moved into Phase 3, where the pilot runs on the newest release once its owner settles its open decisions, as the [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#the-pilot-in-phase-3) records · 20 December 2026

M11 closes Phase 2. It runs GLineage against a real pilot source for an agreed period. It shows that the agreed targets hold, and that an operator can explain a contract finding in the browser from retained evidence. Then it publishes `0.2.0`. The [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#m11--pilot-validation-and-release-020) defines the milestone, and its exit is:

> The pilot meets its agreed targets. Operators explain a contract finding from retained evidence in the browser. `0.2.0` is published under the canonical schema host.

M7 to M10 needed only the product owner's decisions. M11 needs other people too:
- The pilot owner chooses the source and agrees the targets.
- The pilot source team runs the producer and the monitor.
- The product owner chooses where `0.2.0` is published.

So the plan has two halves. Steps 1 to 4 prepare the pilot and the release, and they can start now. Steps 5 to 7 run the pilot, validate it and publish, and each waits for the decisions it needs.

## Where M11 starts

| Input | State on 1 December 2026 |
| --- | --- |
| Pilot decisions | The [M6 runbook](m6-pilot-readiness.md#pilot-decisions) proposes them:<br>• a source that emits column lineage<br>• a 28-day period<br>• a peak hour of 2,400 runs<br>• 30-day raw and 395-day normalized retention<br>• ingest p95 of 1 s and report p95 of 2 s<br>• catch-up within 60 s<br><br>The pilot owner hasn't agreed them, so the `pilot` profile in [reference-workload.json](../conformance/reference-workload.json) is `proposed` and can't qualify the pilot. |
| Pilot deployment | Rehearsed locally with the pilot's own token issuer. Not deployed. The runbook predates M7 to M10, so it doesn't register contracts, set a classification list or sign people in through a browser. |
| Projection at pilot scale | With four workers, the M6 rehearsal met the proposed budgets for one peak hour. But projection slows as the ledger grows. The local reference missed its catch-up budget on a stack that had already carried the pilot workload. M8's upgrade rebuild took 3.8 s for 592 entries and 99 s for 5,296, one peak hour. Nobody has measured a ledger of 28 days. |
| The interface at scale | On the reference workload, the graph opens in 44 to 76 ms at p95 on a laptop, and in 181 to 522 ms on CI. That workload's environments are small. A report carries every observation in its window, and no page has been timed at pilot scale. |
| Interface sessions | Tokens stay in memory and aren't renewed. When one expires, reads fail until the person reloads the page. |
| Facet schemas | Version `0-2-0` is defined, packaged and served by the service, under the canonical host `https://arrufus.github.io/glineage/`. It isn't published there, because Pages isn't enabled for the private repository. |
| Packages and repository | Version `0.1.0rc1`, assembled locally. Nothing is published, and the names aren't claimed. The repository is private. |

A ledger of 28 days could be large. If an average hour carries a tenth of the peak hour, 28 days add about 350,000 entries. That is 67 times the peak hour that M8 rebuilt in 99 s, and rebuild time grows faster than the ledger.

## Decisions

The product owner confirmed four decisions on 1 December 2026.

| Decision | Choice | Why |
| --- | --- | --- |
| Who signs people in during the pilot | The enterprise identity provider, if its team can register a public client for GLineage in time. Otherwise a self-hosted [Keycloak](https://www.keycloak.org/), pinned by digest and run beside the pilot service, with a group for each role. Step 3 rehearses with Keycloak either way. | Keycloak supports public clients with PKCE, group claims and the CORS a browser client needs, and it runs in one container. |
| Where `0.2.0` is published, and the repository's visibility | The repository becomes public at `0.2.0`, which also enables Pages without a paid plan. The package is `glineage` on PyPI and the image `ghcr.io/arrufus/glineage`, both published from CI. Step 4 claims both names. If the pilot's events carry GLineage facets, the schemas must be on Pages before step 5, so the repository becomes public by then, or Pages runs on a paid plan. | PyPI names go to whoever uploads first. A public repository lets anyone check the published schemas and the release's provenance. |
| What `0.2.x` receives after `0.2.0` | Security and correctness fixes for six months, as the README will say. The product owner names the maintainer in the README before step 7. | Pilot users and early adopters need to know what support to expect before the release is public. |
| When to raise the facets with the OpenLineage community | After the pilot validates, with the pilot's evidence of the facets in use, and no later than `0.2.0`. Replaced on 5 December 2026: the facets stay GLineage's own custom facets, and are proposed for promotion once the pilot and adopters show them in use, as the [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#m11--pilot-validation-and-release-020) records. | Evidence of use makes a stronger case than a specification alone. |

These decisions belong to the pilot owner. The product owner can't confirm them on the pilot owner's behalf. On 5 December 2026 the pilot owner, Aegis Solutions Ltd, agreed the M6 proposals unchanged, and the `pilot` profile is now `agreed`. The host, the two targets this plan adds, the names of the producer's deployment and the monitor, and the feedback sessions are still open. Step 5 records them in the workload profile, with the date and the record of the pilot owner's agreement, as `measure_m5.py` already requires before a profile qualifies.

| Decision | Recommendation | Needed before |
| --- | --- | --- |
| The pilot source, monitor, period, workload, retention, and the host the pilot runs on | Confirm or replace the M6 proposals. Choose a source that emits column lineage, so the attribute checks have evidence. State how often people and dashboards read reports, because report load decided the M6 latency results. | Step 5 |
| The pilot's targets, now including page loads and recovery | Keep the M6 proposals, and add two. A report page and the graph open within 2 s at p95, or within 4 s on a first open, which also loads the interface. A full rebuild of the pilot's ledger finishes within 30 minutes, so a restore or an upgrade doesn't keep readers waiting for long. | Step 5. Step 1 measures against the proposals. |
| Who gives feedback on the interface, and how | Two to four stewards and reviewers from the pilot's provider and consumer teams. Each has a 45-minute session in the pilot's third week, working through set tasks on the pilot's own findings. | Step 6 |

The product owner also confirmed the plan's eleven [design choices](#design-choices) on the same day.

## Scope

**In M11**

- Projection and rebuild that scale with a long ledger, and report and page loads measured at pilot scale
- Expired sign-ins handled in the interface
- The pilot runbook brought up to Phase 2: contracts, the classification list, people signing in through a provider, and daily checks of contract evidence
- The release candidate `0.2.0rc1`, a release workflow, an upgrade guide from `0.1.0rc1`, and release notes
- The pilot: deployment, the agreed period, daily checks and retention, and a backup, restore, retention and rebuild drill on pilot data
- Validation: the targets measured, contract findings on pilot evidence or the reason they can't be shown, an operator's explanation of a contract finding in the browser, and feedback on the interface
- Publishing `0.2.0`, and closing Phase 2

**Not in M11**

- **Features the feedback asks for.** They go to the scoping of Phase 4.
- **An enterprise token issuer for producers and monitors.** The pilot keeps its own, as M6 decided.
- **A hosted or replicated deployment.** The pilot runs on one host, as the M6 runbook deploys it.
- **Removing normalized evidence by age.** No command removes it yet, and its proposed 395-day retention outlasts the pilot. It goes to the backlog.
- **Fine-grained read controls and read auditing** (Phase 5), and **harvesters** (Phase 3).

## How it works

### Before the pilot: scale, sessions and the runbook

- **Projection at scale.** A generator builds ledgers at the pilot profile's rates, from one peak hour up to an estimated 28 days. Step 1 profiles both live projection and a full rebuild on them, finds what grows faster than the ledger, and fixes it. The aim is constant throughput per entry, a catch-up time that doesn't depend on the ledger's length, and a rebuild of the 28-day estimate within the proposed 30 minutes.
- **Reports and pages at scale.** Step 1 also times previews, report reads, and the browser's report page, edge detail and graph on the long ledger. The page timings use marks like the graph's. M6's cheaper encoding of previews follows only if the agreed load needs it ([design choice 3](#design-choices)).
- **Expired sign-ins.** When the API refuses an expired token, the interface keeps the page's address and says the sign-in has expired. Signing in again returns to the same page. The browser gets no refresh token and renews nothing silently ([design choice 8](#design-choices)).
- **The runbook.** The [M6 runbook](m6-pilot-readiness.md) becomes the runbook for deploying `0.2.0rc1`. It gains parts for registering the pilot's contracts, setting the classification list, and signing people in through a provider, with the issuers form of the auth file. Part 3's local rehearsal adds Keycloak. `check_pilot.py` also checks, without writing:
    - the interface is served with its Content Security Policy
    - the sign-in options name the provider
    - each pilot agreement's contract is registered
    - the classification list is set
    - for each pilot edge, whether the schema and attribute checks could be evaluated, as coverage is reported now

### The release candidate

- **Versions.** The version becomes `0.2.0rc1`. The quickstart's image tag follows it, and the `0.1.0rc1` image stays as it is.
- **A release workflow.** Pushing a tag such as `v0.2.0rc1` builds the wheel, the source archive and the image in CI, and qualifies them:
    - every test and check
    - `check_m10` against the image
    - the compatibility and reference-workload runs

  It assembles the artifacts with their checksums and manifest, as M5's packaging tool does, adding the browser and contract results. A candidate is attached to a GitHub pre-release only ([design choice 9](#design-choices)).
- **Upgrade guide and release notes.** They cover the upgrade from `0.1.0rc1`:
    - migrations `0007` to `0012`, and the one rebuild that `0009` and `0012` start, timed after step 1
    - the two auth file forms
    - facet schema `0-2-0`, with `0-1-0` accepted through `0.2.x`
    - rule versions: reports issued under `mvp-draft-4` stay as issued, and a reissue starts a series under `phase2-draft-2`

### The pilot

1. Deploy `0.2.0rc1` with the runbook. Register the pilot's endpoints, sources, scopes, contracts, agreements and classification list. Connect the producer and the monitor.
2. Run the agreed period. Run the readiness check daily, and apply raw retention as the runbook says.
3. In the middle of the period, run the drill on a copy ([design choice 5](#design-choices)):
    1. Back up the pilot database and restore the backup into a separate database.
    2. Remove raw bodies received before a cutoff inside the period.
    3. Rebuild, and time the rebuild.
    4. Compare the reports and contract findings with those on the live pilot.
4. Let contract findings arise from the pilot's own evidence: drift, out-of-scope attributes and adoption. If the sources don't exercise them, record why ([design choice 6](#design-choices)).

### Validation

- **The targets.** The rehearsal runs the agreed workload against the release candidate and checks every budget, page loads included. The deployment confirms them at the pilot's real volume. Its daily check times reads of the documents the report page and the graph load ([design choice 4](#design-choices)).
- **The explanation (AC-23).** On the drill's copy, after raw removal, an operator uses only the browser to explain one issued contract finding: its observation, agreement revision, contract version and coverage evidence. This is the readiness test the [implementation plan](../GLineage%20Implementation%20Plan.md) sets.
- **Feedback.** The feedback sessions the pilot owner agrees are written up as notes, ranked by how often each issue came up, as input to Phase 4's views.
- **The record.** A validation report, `docs/m11-pilot-validation.md`, records each target with its measurement, the drill, the contract findings, the explanation and the feedback. Pilot data stays out of the repository ([design choice 7](#design-choices)).

### Publishing `0.2.0`

The final tag is the validated candidate's commit, with only the version changed ([design choice 1](#design-choices)). CI builds, qualifies and publishes:
- the package to PyPI, through trusted publishing
- the image to the GitHub container registry, with a build provenance attestation
- the artifacts and checksums to a GitHub release
- the facet schemas to the canonical host, through the existing Pages workflow

Before the repository becomes public, its history is scanned for secrets. After publishing, a clean machine installs the package from PyPI, pulls the image, runs `check_m10` against it, and verifies the schema identities. The README gives the install route, and the Phase 2 plan closes.

## Work plan

| Step | Work | Tests and evidence | Done when | Can start |
| --- | --- | --- | --- | --- |
| 1 · Pilot scale | The long-ledger generator. Profiling and fixing projection and rebuild. Timing reports and pages at pilot scale, and cheaper previews if needed. | Rebuild throughput from one peak hour to the 28-day estimate. Catch-up on a long ledger. Page timings in the browser. Every existing test and check. | The 28-day estimate rebuilds within the proposed 30 minutes, and the proposed budgets hold on it. | Now |
| 2 · Sessions | Expired sign-ins in the interface | A browser test in which the API refuses an expired token. axe and the keyboard, as for every screen. | An expired sign-in leads back to the same page after signing in again. | Now |
| 3 · Runbook for Phase 2 | Runbook parts for contracts, the classification list and people's sign-in. Keycloak in the local rehearsal. The new readiness checks. | The rehearsal, run as written, with browser sign-in. Tests for the new checks. | The rehearsed deployment signs people in through Keycloak and passes the readiness check. | Now |
| 4 · Release candidate | Version `0.2.0rc1`, the release workflow, packaging for `0.2.0`, the upgrade guide and release notes | The workflow builds and qualifies a candidate in CI. An upgrade from a `0.1.0rc1` database keeps its reports. | `0.2.0rc1`'s artifacts are on a GitHub pre-release. | Now |
| 5 · The pilot | Deployment, registration, the agreed period, daily checks, retention, and the drill | The daily check, and the drill's comparison and rebuild time | The period ends with every daily check passed, or each failure explained and fixed. | After the pilot owner's decisions on the pilot and its targets. Pages first, if the pilot's events carry GLineage facets. |
| 6 · Validation | Targets, contract findings, the explanation, feedback, and the validation report | AC-23 | The validation report shows each agreed target met, and the explanation made from retained evidence alone. | After step 5, with the feedback sessions agreed |
| 7 · Release `0.2.0` | The final tag, publishing, the install docs, and the Phase 2 plan | The published artifacts verified from a clean machine | `0.2.0` is published under the canonical schema host. | After step 6, with the maintainer named |

Steps 1 to 4 can run in parallel. Step 1 should finish first, because its fixes go into the candidate and its timings into the upgrade guide.

**Progress, 2 December 2026.**

- **Step 1 is done.** It measured the cause, fixed what needed no redesign, and then redesigned transit scoping, which the product owner confirmed on 1 December 2026, as the [risks](#risks) required. Then it timed reports and pages on 28 days, and fixed a preview cost that grew with the ledger.
    - **A long-ledger generator.** [long_ledger.py](../tools/long_ledger.py) builds a ledger at the pilot profile's rates, hour by hour, with a tenth of the peak hour each hour by default. It ingests in process with the service's clock following the events. Then it times live projection catching up, in the projector's batches, and a full rebuild, optionally under a profiler.
    - **What the current code took.** On a laptop with PostgreSQL 16.14 in Docker:

      | Hours | Ledger entries | Live catch-up | Rebuild |
      | --- | --- | --- | --- |
      | 6 | 3,195 | 30 s | 35 s |
      | 24 | 12,735 | 506 s | 672 s |

      Four times the ledger took 17 to 19 times as long, so the cost grows roughly with the square of the ledger. At that rate, a rebuild of 28 days would take days.
    - **Where the time goes.** Coverage notices take nearly all of it: 42 of 43 s in a profiled six-hour rebuild. For each run entry, they derive the entry's runs as they were before it and after it, to find late deliveries and conflicts. Three costs follow:
        - *Checkpoint reads.* Each entry read every checkpoint received so far, through a query with no index. Its cost grows with the ledger.
        - *Repeated lookups.* Each derivation looked up each run's job mapping rule and the endpoint aliases again: 68,400 queries in six hours.
        - *Transit scope.* A run that hands data through a transit store is derived with every hand-off on the same dataset within the transit window, one day by default. Both derivations of each transit entry therefore grow with the hand-offs in the window. At the pilot profile's rates, a day holds 600 or more, so a 28-day rebuild would derive tens of millions of runs.
    - **Fixed without changing any result.**
        - Checkpoint assertions are now tracked as a pass moves through the ledger, from one read when the pass starts.
        - Mapping rules and endpoint resolution are now looked up once for each pass, since they depend only on their arguments and the aliases.

      With these fixes, the same ledgers took:

      | Hours | Ledger entries | Live catch-up | Rebuild |
      | --- | --- | --- | --- |
      | 6 | 3,195 | 18 s | 28.5 s |
      | 24 | 12,735 | 344 s | 547 s |
      | 24, without transit hand-offs | 11,583 | 18 s | 15 s |

      Without transit, a day rebuilds at about 760 entries a second. If that rate holds, 28 days rebuild in about 8 minutes, within the proposed 30. With transit, the fixes cut a day's rebuild by a fifth, and transit scoping still takes over 95% of the time.
    - **Transit legs now link by delivery ID** where both sides carry one, and by the transit window only where one doesn't. A reader whose IDs no writer certainly carries still links with every writer in its window, because a writer with another ID then decides the reason the reader gives. Migration `0012` adds three facts to each leg in the transit index, and its upgrade rebuilds the projection once, as `0009`'s does:
        - `unkeyed`: whether any form the leg has ever had lacked an ID. One form without an ID makes the leg link by window in every state its run can reach, including after a correction.
        - `certain_keys`: the IDs its run's current deliveries carry, as the derivation assembles them.
        - `settled`, for a reader: whether an earlier delivery from another run certainly carries every ID the reader has mentioned. Only a reader that isn't settled links with every writer in its window. When live projection re-indexes a writer, it also updates the readers that mention the IDs the writer carried before or carries now.

      Linking distinguishes a writer's pairing from a reader's reason. A writer's result depends only on the readers that can pair with it, so the readers whose reasons it changes don't widen what is derived with it.
    - **What still grew with the ledger.** With the redesign, a rebuild of two days still took 168 s, and its lookups slowed as the ledger grew. A rebuild stages the transit index in a temporary table, and autovacuum never processes temporary tables. So the GIN indexes on delivery IDs kept each new entry in a pending list that every lookup scanned. A lookup that took 3 ms with the list merged took 160 ms without. Now:
        - the GIN indexes take entries directly, with `fastupdate` off
        - a rebuild analyzes the staged index before coverage notices query it
        - linking by ID and linking by window are separate queries, each on its own index, and window queries use partial indexes of the legs without an ID and the readers that aren't settled
        - derivation finds a reader's writers through an index of the passage's writers by ID and by time, not by scanning them all

      The same two-day rebuild then took 70 s under the profiler, with linking down from 48 s to 9 s.
    - **The tests found an existing bug, now fixed.** Live projection could keep a "transit output unmatched" diagnostic that a rebuild doesn't give. When a delivery was withdrawn, a reader could start pairing with an earlier writer. But only a changed reader brought in the writers it could pair with, not a reader that another run's change reached. Now every affected reader does. The committed code failed the same two test histories.
    - **Tests.** [test_m11_transit_scope.py](../tests/test_m11_transit_scope.py) generates seeded hand-off histories that mix:
        - writers with and without IDs
        - readers whose IDs match, differ or are missing
        - late writers, repeated IDs, withdrawals and replacements
        - a monitored scope with checkpoints

      For each history, three things must agree, coverage notices included: live projection in batches of random size, a rebuild, and a rebuild in which every run is in every transit scope. 400 seeds passed, and 200 passed again after the index changes. The suite keeps 10, among them the two that found the bug. A second test checks two things. A keyed hand-off's scope holds only its own pair. And when a writer arrives later carrying a reader's ID, live projection records that the reader is now settled. Leaving that update out fails this test and three of the kept histories. A third test checks that derivation's index of writers pairs exactly as a scan of every writer does. 40 seeds passed, and the suite keeps three.
    - **Timings with the redesign:**

      | Hours | Ledger entries | Live catch-up | Rebuild |
      | --- | --- | --- | --- |
      | 24 | 12,735 | 19 s | 18 s |
      | 168 | 89,055 | 141 s | 143 s |
      | 672, 28 days | 356,175 | not timed | 809 s |

      A day's rebuild fell from 672 s to 18 s, and 28 days rebuild in under 14 minutes, within the proposed 30. Live catch-up takes the same time for each entry: every 5,000 entries of the week took 7 to 8.4 s, from the first to the last. A rebuild still grows a little faster than the ledger, from 1.4 ms an entry for a day to 1.6 ms for a week and 2.3 ms for 28 days. The day's and the week's rebuilds matched live projection. The 28-day ledger was rebuilt without catching up first, so there was nothing to compare it with.
    - **What producers need.** A hand-off pairs by ID only if every event that lists the dataset carries it. Part 7 of the [runbook](m6-pilot-readiness.md#producer) now says so. Hand-offs without IDs still pair by window, bounded as M6 bounded them.
    - **Reports and pages on 28 days.** With `--reads N`, the generator times previews and reads of an issued report for each environment, through the API in process. With `--browser N`, it also starts the service on the ledger and runs [scale.spec.ts](../ui/e2e/scale.spec.ts), which times three pages in a browser: the report, the detail of its edge with the most observations, and its graph. A first open uses a new browser with nothing cached, so the interface loads first. Signing in isn't timed, because it depends on the person and the provider. The report page and edge detail now mark when they first show the report, as the graph marks its first draw.
    - **A preview grew with the ledger.** The main environment's preview took 87 ms at p95 on six hours, but 1,971 ms on 28 days, against the pilot's report budget of 2,000 ms. Its report held the same 240 observations. Each cadence check's historical support read every checkpoint since the scope began, and parsed each one's interval again. Now:
        - historical support finds by bisection the few checkpoints that can cover the interval
        - a report clips each scope's checkpoints once, not once for each edge
        - each checkpoint's interval is parsed once

      [test_m11_coverage_lookup.py](../tests/test_m11_coverage_lookup.py) checks that the bisection decides as reading every checkpoint does, on 12,000 random intervals, about a fifth of them covered. [test_m11_long_ledger.py](../tests/test_m11_long_ledger.py) runs the generator on an hour, so the tool keeps working.
    - **Timings on 28 days, 356,175 entries, after the fix.** Each is over 20 samples:

      | Environment | Report | Preview p95 | Read p95 | Document |
      | --- | --- | --- | --- | --- |
      | The profile's 60 datasets | 60 rows, 240 observations | 1,305 ms | 24 ms | 496 KB |
      | The transit store | 1 row, 4,032 hand-offs | 384 ms | 125 ms | 3.0 MB |

      | Page | Report p95 (first open) | Edge detail p95 (first open) | Graph p95 (first open) |
      | --- | --- | --- | --- |
      | The profile's 60 datasets | 28 ms (26 ms) | 24 ms (29 ms) | 30 ms (378 ms) |
      | The transit store | 132 ms (123 ms) | 316 ms (323 ms) | 132 ms (455 ms) |

      Loading the interface took 61 to 91 ms before each first open. A graph's first open also loads the graph library. Every page meets the proposed 2 s at p95 and 4 s on a first open, and every read meets the report budget. The **Graph** tab previews an environment, so it opens in about a preview's time.
    - **What a preview still costs.** A preview reads every observation in the environment from the last 7 days. An edge without a cadence uses the default lookback of 7 days, so a report's reading horizon is 7 days for every edge. At the pilot profile's rates, that is about 40,000 observations, which take about 0.8 s of each preview to read and decode. The cost stops growing after 7 days. A horizon for each edge would cut it, but the volume check counts measurements across the whole horizon, so a narrower one could change a result. That would be a rule change, made only if the agreed load needs it ([design choice 3](#design-choices)). An issued report is read as stored, in 24 ms.
- **Step 2 is done.** When the API refuses a token, as it does once one expires, the interface drops the token and shows the sign-in page. The page says the sign-in has expired. Signing in again, through the provider or locally, returns to the same address, query included. The browser still gets no refresh token and renews nothing silently. A browser test signs in through the test identity provider, has the API refuse the token, and signs in again to the same page. axe checks the sign-in page.
- **Step 3 is done.**
    - **The runbook** deploys `0.2.0rc1`. Part 3's rehearsal now also:
        - registers a contract for the table it reads, the classification list, and an agreement that cites and maps the contract
        - starts Keycloak with a rehearsal realm, and signs people in through the browser
        - runs the new readiness checks

      Part 5 explains signing people in, through the enterprise provider or Keycloak. Part 6 registers contracts, the list and agreements, and part 8 explains the new checks.
    - **`token_issuer.py add-people`** adds a provider for people to the pilot's auth file. It fetches the provider's keys from its discovery document, refuses a provider that names another issuer, and adds the group grants from [people-groups.json](../examples/pilot/people-groups.json). The file moves to its issuers form, and `token` and `rotate` keep working on the pilot issuer's own entry.
    - **`check_pilot.py`** also checks, without writing:
        - the interface is served with its Content Security Policy
        - the sign-in page offers the named providers and no local sign-in
        - every contract the agreements cite is registered
        - the classification list is set

      Its `contract check coverage` line counts the edges whose schema and attribute checks had evidence, and never fails.
    - **Keycloak** is 26.8.2, pinned by digest. The rehearsal realm has the interface's public client with PKCE, an audience mapper, a group mapper, a group for each role and three throwaway users.
    - **People see their name.** A provider's subject is often an opaque identifier, and Keycloak's is a UUID. The session read now also gives `name`, from the token's `name` or `preferred_username` claim, and the interface shows it. Machine tokens carry neither, so nothing changes for them.
- **Step 4 is done.**
    - **The version** is `0.2.0rc1` everywhere it is named: the package and its lock, the image label, the quickstart's image tag, CI's test image, the tools' defaults and the OpenAPI document. A test checks they agree. The `0.1.0rc1` image is left as it was.
    - **The release job.** CI gains a job that runs only on a version tag, after the service and compatibility jobs pass on that tag:
        - it takes the wheel and source archive the service job built and tested, and the image the compatibility job qualified
        - it assembles them with their manifest and checksums
        - a candidate goes to a GitHub pre-release
        - a final version also goes to PyPI, through trusted publishing, and to `ghcr.io/arrufus/glineage`, each with a build provenance attestation

      The packaging tool counts passed tests from pytest's JUnit report, pins facet schema `0-2-0` and the interface's lockfile, and labels a candidate as such.
    - **The release job, rehearsed.** The job runs only on a tag, so it was rehearsed before tagging. An upload of several paths keeps them under their common folder, and the service job's wheel and test report sat in two folders. The release job would have found neither. The service job now copies them into one folder before uploading. A test checks that each file the release job reads sits at the root of an artifact another job uploads. Then the release job's own scripts ran locally for the tag `v0.2.0rc1`:
        - the compatibility evidence came from CI's run on `362e3c8`
        - the wheel and source archive were built here
        - the image was loaded back from its archive, as on the runner

      The tag matched the version, the evidence qualified `0.2.0rc1`, and every checksum verified. Publishing itself, to GitHub, PyPI and the registry, can only run on a real tag.
    - **[The release notes and upgrade guide](release-0.2.0.md)** are the GitHub release's text. They cover what 0.2.0 adds, installing and checking it, upgrading from `0.1.0rc1`, and its limits.
    - **The candidate is published.** `v0.2.0rc1` was tagged on `c2fd4cd` on 2 December 2026. CI qualified it again on the tag, and the release job put it on a [GitHub pre-release](https://github.com/arrufus/glineage/releases/tag/v0.2.0rc1). The release holds the wheel, the source archive, the `linux-amd64` image archive, the manifest and the checksums. The manifest counts 661 passed tests. Every checksum verified after downloading the release again.
    - **The name is claimed on PyPI.** PyPI first refused the upload with `invalid-publisher`, because no trusted publisher was registered for the project yet. The token's claims named the expected repository, workflow and environment. On 3 December 2026 the product owner added the pending publisher, for the workflow `ci.yml` and the environment `release`. Rerunning the release job then uploaded `0.2.0rc1`, and the publisher became the project's trusted publisher, so `0.2.0` needs no more setup. The wheel and source archive on PyPI match the GitHub release's checksums. A clean environment installed `glineage[server]==0.2.0rc1` from PyPI and ran the CLI.
- **PyPI's name, decided on 2 December 2026.** Decision 5 said to claim the PyPI name now, and design choice 9 said candidates go only to GitHub. PyPI gives a name to whoever uploads first, so claiming it needs an upload. The product owner chose to upload `0.2.0rc1` to PyPI as a pre-release. While it is the only version, pip installs it even when not asked, as `pip install glineage` showed. Once `0.2.0` is out, pip skips pre-releases unless asked. The name is then claimed by a real, qualified build. The release job's PyPI steps run for this one tag as well as for final versions. Its publishing steps can run again, so a rerun finishes what an earlier attempt began. The other options were a placeholder `0.0.0`, or waiting for `0.2.0` and risking the name.
- **`0.2.0` before the pilot, decided on 3 December 2026.** The pilot owner's decisions haven't arrived. As the [risks](#risks) allow, the product owner chose to publish `0.2.0` without waiting for the pilot, and to record the pilot gate as open:
    - Steps 5 and 6 and AC-23 stay open, and the `pilot` profile stays `proposed`. The validation report is written when the pilot runs.
    - The release notes' known limits say that no pilot has validated `0.2.0`, and how its targets were measured instead.
- **Step 7, prepared.** The branch `release/0.2.0` is `main` with the version changed to `0.2.0` everywhere the version test checks, and in the runbook's image tags.
    - **The candidate's code.** Since `c2fd4cd`, only documents, the release job's notes and a test have changed. Nothing under `src/` or `ui/` and no Dockerfile instruction has changed, so `0.2.0` ships the candidate's code. The tag goes on the release branch, not on `c2fd4cd`, so that the release job keeps the notes' link fix. This is how design choice 1 applies.
    - **The history is clean.** On 3 December 2026, gitleaks found no secrets in any commit of the repository's history, this branch's included. The database archive that M5 committed and M6 removed holds only the quickstart's sample data: four submissions under `warehouse://quickstart`, and no credentials.
    - **Support.** The README names the maintainer, Rotimi Ademola, and the six months of fixes. [SECURITY.md](../SECURITY.md) takes reports through GitHub's private vulnerability reporting. The README's links are absolute, because PyPI shows it as the package's page, where relative links don't resolve.
    - **Order of publishing.** GitHub attests build provenance only for public repositories, unless the plan is Enterprise Cloud. So the repository becomes public before the tag, or the release job would stop at its first attestation, before PyPI. Then Pages publishes the facet schemas, and the tag publishes the package, the image and the release.
    - **Still to decide.** The facets' community review was to follow the pilot's validation, and come no later than `0.2.0`. With `0.2.0` first, both can't hold. The product owner decides whether to raise the facets now, without pilot evidence, or after the pilot. **Decided on 5 December 2026:** the facets stay GLineage's own for now. GLineage joins the discussion of OpenLineage issue 5176 and asks about the OpenLineage facet registry. It proposes the facets for promotion once the pilot and adopters show them in use.
- **Step 7 is done.** On 3 December 2026:
    - **Public, before the tag.** The repository became public, private vulnerability reporting was turned on, and Pages was enabled with GitHub Actions as its source. The schema workflow published facet schema `0-2-0` and the conformance case schema, and `publish_schemas.py verify` found both live and identical to the packaged bytes.
    - **The tag.** `main` moved forward to the release branch's commit, `2c3c7a6`, tagged `v0.2.0`. CI qualified it again on the tag, and the release job published:
        - the wheel and source archive to [PyPI](https://pypi.org/project/glineage/0.2.0/), with a build provenance attestation
        - the image to `ghcr.io/arrufus/glineage:0.2.0`, with its own attestation
        - the [GitHub release](https://github.com/arrufus/glineage/releases/tag/v0.2.0), marked latest, with the wheel, the source archive, the image archive, the manifest and the checksums
    - **Checked from clean environments.** Every checksum on the release verified, and PyPI's files match them. `gh attestation verify` passed for the wheel, the source archive and the image. A new environment's `pip install "glineage[server]"`, with no version, installed `0.2.0`. Docker pulled the image without signing in. Every link in the release notes resolves.
    - **`check_m10` on the published image.** It ran against `ghcr.io/arrufus/glineage:0.2.0` on an Apple silicon laptop, which runs the `linux-amd64` image under emulation. Every scene passed, and all 329 API exchanges matched the OpenAPI contract. The reference graph opened in 110 ms at p95, against the 2,000 ms budget.
    - **Only a version tag can publish.** Once the repository was public, the `release` environment was limited to tags matching `v*`. PyPI's trusted publisher names that environment, so a job on a branch can't obtain a publishing token. The release job already runs only on such tags.
- **`0.2.1`, asked for on 4 December 2026.** `pip install glineage` failed on Python 3.13 and later, because `0.2.0` capped `requires-python` below 3.13. The product owner had the package support Python 3.12 and later, and asked for the change as `0.2.1`, a `0.2.x` fix. The pilot hasn't started, so, like `0.2.0`, it isn't validated by one.
- **`0.2.1`, prepared.** The branch `release/0.2.1` is `main` with the version changed to `0.2.1` everywhere the version test checks, and in the runbook's image tags.
    - **What changed since `0.2.0`.** The package accepts Python 3.12 and later. The `server` extra and the image move from psycopg 3.2.13 to 3.3.9, the first series with wheels for Python 3.15. Nothing under `src/` or `ui/` and no Dockerfile instruction has changed. CI runs the tests on 3.13, 3.14 and 3.15 as well as 3.12, and the release job waits for them. The rest is documents: the getting-started guide and the README's install routes.
    - **The driver doesn't move the targets.** psycopg is the database driver, so the targets it could affect were measured again. On CI's reference workload, the merged change stayed within every budget: ingest at 409 ms and report reads at 116 ms at p95, against 456 ms and 137 ms in `0.2.0`'s release. On a laptop, with PostgreSQL 16.14 in Docker, the long-ledger generator built the same week-long ledger for `0.2.0` and for `main`:

      | Psycopg | Ledger entries | Live catch-up | Rebuild | Preview p95, datasets / transit | Read p95, datasets / transit |
      | --- | --- | --- | --- | --- | --- |
      | 3.2.13, `0.2.0` | 89,055 | 143.7 s | 143.6 s | 1,164 / 353 ms | 27 / 136 ms |
      | 3.3.9, `main` | 89,055 | 142.4 s | 130.1 s | 1,023 / 363 ms | 25 / 118 ms |

      Both rebuilds matched live projection. The 28-day rebuild wasn't repeated.
    - **The install instructions.** The README and the getting-started guide ask for Python 3.12 or later. The guide's install step uses `python3`, and says what to do when that is older than 3.12. Its commands will be run again on the published `0.2.1`.
    - **The pilot runs `0.2.1`.** The runbook's image tags name it.
- **`0.2.1` is done.** On 4 December 2026:
    - **The tag.** CI qualified `release/0.2.1` at `87abc52`, on Python 3.12 to 3.15. `main` moved forward to that commit, tagged `v0.2.1`. CI qualified it again on the tag, and the release job published:
        - the wheel and source archive to [PyPI](https://pypi.org/project/glineage/0.2.1/), with a build provenance attestation
        - the image to `ghcr.io/arrufus/glineage:0.2.1`, with its own attestation
        - the [GitHub release](https://github.com/arrufus/glineage/releases/tag/v0.2.1), marked latest, with the wheel, the source archive, the image archive, the manifest and the checksums. The manifest counts 662 passed tests.
    - **Checked from clean environments.** Every checksum on the release verified, and PyPI's files match them. `gh attestation verify` passed for the wheel, the source archive and the image, each attested from the tag. Docker pulled the image without signing in, and it runs `0.2.1` with psycopg 3.3.9 on Python 3.12.12. A new environment's `pip install "glineage[server]"`, with no version, installed `0.2.1` on Python 3.12, 3.13, 3.14 and 3.15. Every link in the release notes resolves.
    - **PyPI's index took minutes to catch up.** The first install on 3.12, about three minutes after publishing, got `0.2.0`, because PyPI's network still served a cached index page, which it keeps for up to 10 minutes. A new environment two minutes later installed `0.2.1`. On 3.13 and later, which `0.2.0` doesn't support, `0.2.1` installed from the start.
    - **`check_m10` on the published image.** It ran against `ghcr.io/arrufus/glineage:0.2.1` on an Apple silicon laptop, under emulation. Every scene passed, and all 329 API exchanges matched the OpenAPI contract. The reference graph opened in 64 ms at p95, against the 2,000 ms budget.
    - **The getting-started guide, run again.** Parts 1 to 3 ran on `0.2.1` from a fresh clone and the published image, with `python3` at 3.14. Two commands failed as written, and both are fixed:
        - Part 3's shortcut was named `gl`, which zsh with Oh My Zsh already defines as `git pull`. Defining it was a parse error, and every later `gl` command would have run `git pull`. It is now `glineage_as`.
        - Step 8, pasted as one block, listed the agreement before GLineage had applied its activation, so the list showed it as `proposed`. The list now waits for the activation's checkpoint.

      With the fixes, every command ran as written, and every output matched the guide's.

## Acceptance

| Criterion | What M11 closes |
| --- | --- |
| AC-23 · Run the pilot workload for the agreed period | Nothing. It moved into Phase 3 with the pilot on 20 December 2026. |
| AC-01 to AC-22 and AC-24 to AC-28 | They pass on `0.2.0`'s published artifacts, as well as in CI. |

**Quality gates.** Every test and check passes, `check_m10` included, on the published image. The agreed targets hold in the rehearsal and on the deployment. The validation report records the explanation. CI is green on the release tag.

## Design choices

These choices come from this plan, not from the Phase 2 plan. The product owner confirmed all eleven on 1 December 2026.

1. **The pilot runs a release candidate, and `0.2.0` is that candidate's commit with only the version changed.** A fix during the pilot makes a new candidate. The targets the fix could affect are then measured again, and the validation report says so.
2. **The rule version stays `phase2-draft-2` unless M11 changes a rule.** Renaming it alone would start a new series for every report, the pilot's included.
3. **Long-ledger projection is fixed whatever the targets. Cheaper previews follow only if the agreed load needs them.** A slow rebuild delays every restore and upgrade, whatever the load. Paging the observations in report rows would change the API, so it would come back as a decision.
4. **Targets are qualified in the rehearsal and confirmed on the deployment.** The rehearsal measures page loads in a browser at the agreed workload. The deployment's daily check times the reads those pages wait on, at the pilot's real volume. People sign in to the deployment through the provider, so a scripted browser can't sign in there without a person's credentials.
5. **The retention and explanation drill runs on a restored copy.** Raw retention of 30 days removes nothing within a 28-day period, so the live pilot never shows evidence surviving raw removal. The copy shows it without losing raw bodies the pilot might still need.
6. **Contract findings on pilot evidence aren't manufactured.** If the pilot's sources don't drift, the validation report says so, and the conformance cases remain the evidence for those findings.
7. **Pilot data stays out of the repository.** The validation report records measurements and anonymised excerpts. Results files, screenshots and pilot contracts stay in the pilot's folder.
8. **An expired sign-in returns to the same page.** Tokens stay in memory, and there is no silent renewal and no refresh token in the browser, as M10 decided.
9. **CI builds and publishes releases from tags, and nothing is published from a laptop.** Publishing uses PyPI trusted publishing and a build provenance attestation for the image. Release candidates go to GitHub pre-releases only, so PyPI receives only versions that passed the pilot. The one exception is `0.2.0rc1`, which also goes to PyPI as a pre-release to claim the name, as the product owner decided on 2 December 2026.
10. **The quickstart keeps building its image locally,** tagged with the release version. The published image is an alternative for those who don't build.
11. **The M6 runbook is updated in place** to deploy `0.2.0rc1`. It keeps its links, and it notes what changed for Phase 2.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| The pilot decisions don't arrive | Phase 2 can't close | Steps 1 to 4 proceed. Request the decisions with a date. Publishing `0.2.0` without pilot validation would need the product owner to decide it, with the gate recorded as open. |
| The long-ledger fix needs a redesign of projection | M11 grows | Step 1 measures first, and reports the cause and the size of the fix before committing to it. |
| The pilot's emitters rarely send column lineage | Attribute checks stay *unknown* on most edges | The pilot owner's choice of source covers it, and the readiness check reports the share of edges each check could evaluate. |
| Setting up the identity provider fails on CORS, audience or group claims | People can't sign in | Step 3 rehearses with Keycloak. The [M10 guide](m10-browser-interface.md#the-identity-provider) lists what the provider needs. |
| Report documents are too large for the browser at pilot scale | Slow pages | Step 1 measures them. Paging observations would come back as a decision. |
| The pilot host is slower than the laptop | The targets miss | Run the rehearsal on the pilot host before the period starts. |
| Publishing can't be undone | A PyPI version can't be reused, and public history can't be withdrawn | Release candidates go only to GitHub. Scan the history for secrets before going public. The final tag reuses the validated commit. |
| Pilot contracts and findings are sensitive | Wider exposure | Reader access covers the whole graph until Phase 5. Keep the pilot's readers to its teams, and keep pilot data out of the repository. |

## References

- [Phase 2 plan · M11](../GLineage%20Phase%202%20Plan.md#m11--pilot-validation-and-release-020), its acceptance criteria and its open decisions
- [Implementation plan](../GLineage%20Implementation%20Plan.md): the pilot readiness test and the release gates
- [M6 pilot readiness runbook](m6-pilot-readiness.md) and [why pilot ingest misses its latency budget](m6-ingest-latency.md)
- [M8 contract checks guide](m8-contract-checks.md#upgrade-back-up-and-roll-back), for the rebuild timings
- [M10 browser interface guide](m10-browser-interface.md)
- [M5 quickstart and release qualification](m5-release.md)
- [PyPI trusted publishing](https://docs.pypi.org/trusted-publishers/), and GitHub's artifact attestations for build provenance
