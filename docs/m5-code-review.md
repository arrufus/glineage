# M5 code review · Bugs and issues

Reviewed 24 November 2026 at commit `5b9cc16` against the [product specification](../GLineage%20Product%20Specification.md) and the [implementation plan](../GLineage%20Implementation%20Plan.md). File references are relative to `src/glineage/` unless the path says otherwise.

## Summary

The M0–M5 code follows the specification closely and all 202 tests pass, but one ordinary producer event can stop projection for everyone and keep the service from restarting. Fix that before the pilot. The second problem is cost: once any transit endpoint exists, projection work grows with the square of the ledger, and the 480-event reference workload never exercises that path.

The review covered every module in `src/glineage`, the five migrations, the CLI, SDK and quickstart, the Dockerfile, Compose files, CI workflow and M5 tools. The suite passed in 56 s on Python 3.12.12 against PostgreSQL 16.14, with 88% line coverage of `src/glineage`.

The core design holds up. The ledger head lock gives a contiguous committed prefix, and agreement overlap checks run under it. Retried commands return their original receipts, reads use checkpoint-filtered snapshots, and the OpenAPI contract matches the served routes.

## Resolution · 24 November 2026

C1, H1 and M1 to M6 are fixed, with regression tests in [test_review_fixes.py](../tests/test_review_fixes.py). The low findings L1 to L9 remain open, as does the transit path-enumeration risk noted under H1.

**Update · 25 November 2026.** Phase 2 M6 closed L1 to L9 and bounded transit path enumeration, with regression tests in [test_m6_readiness.py](../tests/test_m6_readiness.py). The [M6 guide](m6-pilot-readiness.md#review-findings-closed) lists each fix and its behaviour change.

| ID | Fix | Main changes |
| --- | --- | --- |
| C1 | Admission rejects JSON nested more than 64 levels and event times finer than nanoseconds with `422 unsupported_value`. Schema projection is iterative and stops at 32 levels. A run that still cannot be projected becomes a `run_projection_failed` diagnostic while projection continues. Startup no longer waits for projection; `/readyz` returns `503 projection_failing` after three failed batches, and `operator status` reports the projector. | `contracts.py`, `deliveries.py`, `projection.py`, `api.py`, `operations.py` |
| H1 | Migration `0006_review_fixes.sql` adds a transit-leg index. Each batch re-derives only the runs a change can reach: within the transit window or through a shared delivery ID, continuing across transit jobs. Coverage notices use the same scope. | `passages.py`, `projection.py`, `coverage_notices.py` |
| M1 | A replacement whose target is a withdrawal reinstates the event. Withdrawing a withdrawal returns `409 evidence_already_withdrawn`, and a stale target names the `currentReceiptId`. | `storage.py` |
| M2 | Keyset cursors continue after the last item returned while the projection advances. | `query.py` |
| M3 | The ledger keeps the fields the rules read plus a canonical digest for replay and conflict detection. The submitted event and correction bodies stay in raw storage and are returned as `original` until reduction removes them. | `evidence.py`, `storage.py`, `query.py` |
| M4 | Reports read observations within the longest cadence or lookback plus one heartbeat interval, and each edge's latest earlier delivery for cadence checks. Liveness reads a projected signal index, ingest counters are kept under the ledger lock, and requests share a connection pool. | `reconciliation.py`, `signals.py`, `coverage.py`, `operations.py`, `storage.py` |
| M5 | The `close_scope` registry command (`glineage coverage close`) appends an end that later commands can amend. | `models.py`, `storage.py`, `coverage.py`, `cli.py` |
| M6 | Reports include `agreementFindings` for active agreements without an edge row, with version lag and finding history. | `reconciliation.py`, `report_history.py` |

All 214 tests pass, the 202 existing and 12 new, with 90% line coverage. The service checks (`check_m1` to `check_m4` and `demo_m3`) passed against PostgreSQL 16.14. On the rebuilt image, the quickstart, live Airflow, Marquez 0.50.0, `check_m5` and the reference workload passed. The workload now adds 48 transit handoffs, confirmed in 1.2 s.

The H1 probe was rerun on the original commit and on the fix, per event and per full rebuild:

| Workload | Events | Before | After |
| --- | --- | --- | --- |
| Unused transit endpoint and one scope | 100 | 24 ms · 1.1 s | 10 ms · 0.16 s |
| Unused transit endpoint and one scope | 200 | 35 ms · 4.0 s | 10 ms · 0.30 s |
| Unused transit endpoint and one scope | 400 | 59 ms · 16.2 s | 10 ms · 0.58 s |
| Hourly transit handoffs and one scope | 100 | 32 ms · 2.0 s | 33 ms · 2.3 s |
| Hourly transit handoffs and one scope | 200 | 56 ms · 8.1 s | 35 ms · 5.5 s |
| Hourly transit handoffs and one scope | 400 | 109 ms · 33.9 s | 37 ms · 12.0 s |

Behaviour that changes for operators and readers:

- Reports use rule version `mvp-draft-4`. Reissuing a report from an earlier rule version starts a new series.
- For run events, `normalized` evidence omits facets the rules do not read. `original` holds them until raw reduction.
- A volume measurement counts as a duplicate for its interval only when the duplicate falls within the report's read horizon.
- Migration `0006` rebuilds the projection once at first startup. The rebuild runs in the background and `/readyz` reports `starting` until it finishes.

## Findings at a glance

The review found 17 issues: one critical, one high, six medium and nine low. "Probe" means the behaviour was reproduced through the public API against PostgreSQL; the rest come from reading the code.

| ID | Severity | Finding | Where | Verified by |
| --- | --- | --- | --- | --- |
| C1 | Critical | One schema-valid event from any producer halts projection and blocks restart | `projection.py:300-308`, `api.py:111-112`, `deliveries.py:147-157`, `migrations/0002_ingest_projection.sql:94` | Probe |
| H1 | High | Projection cost grows quadratically once any transit endpoint exists | `projection.py:269-280`, `coverage_notices.py:97-99` | Probe |
| M1 | Medium | A withdrawal correction can never be reversed | `storage.py:417-431`, `storage.py:497-500` | Probe |
| M2 | Medium | List cursors expire on any ledger write, so paging fails under live traffic | `query.py:51-52` | Probe |
| M3 | Medium | Raw reduction leaves the full event in the normalized ledger | `storage.py:446-450`, `storage.py:549-556` | Code reading |
| M4 | Medium | Reports and operator status scan all history; every request opens a new connection | `reconciliation.py:65-76`, `coverage.py:247-271`, `operations.py:21-25`, `storage.py:164-167` | Code reading |
| M5 | Medium | Monitoring scopes cannot be ended or amended | `storage.py:206-209` | Code reading |
| M6 | Medium | Version lag goes unreported for agreements whose selectors match no known dataset | `reconciliation.py:96-106`, `reconciliation.py:378-389` | Code reading |
| L1 | Low | Future-dated activations are accepted and shown as proposed; suspensions can predate activation | `agreements.py:79-82`, `agreements.py:158-174`, `agreements.py:305-315` | Code reading |
| L2 | Low | A report end in the future is accepted and issued | `reconciliation.py:40-53` | Code reading |
| L3 | Low | Ingest holds the ledger lock while normalizing JSON, and reads its receipt time before taking the lock | `storage.py:385-404` | Code reading |
| L4 | Low | The legacy observation path in reconciliation is dead code | `reconciliation.py:110-146`, `reconciliation.py:175-177` | Code reading |
| L5 | Low | Unhandled errors return a plain-text 500; a bad numeric setting crashes startup with a traceback | `api.py:127-150`, `api.py:357-362` | Code reading |
| L6 | Low | Unknown permission names in the auth file are accepted silently | `auth.py:13-16` | Code reading |
| L7 | Low | The CLI rejects `localhost` when `--auth-file` is used | `cli.py:168-169` | Code reading |
| L8 | Low | CI actions are pinned by tag rather than commit SHA | `.github/workflows/ci.yml` | Code reading |
| L9 | Low | Repository hygiene: a committed database dump, sample tokens that pass validation, `.DS_Store` | repository root, `.gitignore` | Code reading |

## C1 · One producer event halts projection and blocks restart

Any producer can send, for a job in its own scope, a schema-valid run event that the projector can never process. Projection then stops for every source, and the next restart fails before the HTTP server starts.

**Triggers, both reproduced**

- A dataset `schema` facet nested about 1,200 levels deep, roughly 58 KB. `_schema_fields` (`deliveries.py:147-157`) recurses once per level and raises `RecursionError` past Python's default limit of 1,000. The vendored OpenLineage schema does not constrain standard facets, so ingest returns 201.
- A `COMPLETE` whose `eventTime` carries an 8,000-digit fractional second. The time pattern in `models.py:15-18` has no length limit and the digits land in `event_fraction`. The observation insert then fails with `index row size 5944 exceeds btree version 4 maximum 2704 for index "graph_observation_event_time"`.

**What follows, as measured**

- `project_batch` raises on every attempt. The projector thread logs it and retries forever (`projection.py:300-308`), so the projected checkpoint stays frozen.
- Reads that require a checkpoint past the bad event return 202 pending indefinitely. Reports issued without a minimum checkpoint silently use the stale checkpoint.
- `/readyz` keeps returning 200, because it only checks `generation > 0` (`operations.py:11-14`). The [M5 guide](m5-release.md) describes it as projection readiness.
- On restart the lifespan hook runs `project_batch` without error handling (`api.py:111-112`). Startup fails, so ingest, registry writes and reads all go down.

**Recovery works only in the narrowest case**

- No monitoring scope exists and a withdrawal lands within the same 64-entry batch: projection recovers.
- A monitoring scope exists: the coverage-notice pass re-derives the graph at the bad event's position, before the withdrawal applies, and fails again.
- More than 64 entries are queued behind the event: the withdrawal falls outside the batch the projector reads.

`operator rebuild` stages at the stuck checkpoint, so it cannot help. Outside the first case, recovery means editing the database by hand.

**Suggested fix**

1. Bound input at admission: cap fractional seconds at 9 digits (nanoseconds) and limit the nesting depth of any facet the projector reads.
2. Make `_schema_fields` iterative or depth-limited.
3. Isolate failures per run: when one run's derivation raises, record a projection diagnostic and let the checkpoint advance.
4. Let startup succeed when the first batch fails, and have `/readyz` report the projector's last error and lag.
5. Add regression tests for both triggers. No test currently executes `_schema_fields`.

## H1 · Projection cost grows quadratically with transit endpoints

Registering one transit endpoint, even one no event touches, makes the projector re-derive the whole graph on every batch. Add one monitoring scope and rebuild time quadruples each time the ledger doubles, passing the CLI's 15 s timeout at 400 events.

| Measure | Setup | 100 events | 200 events | 400 events |
| --- | --- | --- | --- | --- |
| Full rebuild | No transit endpoint | 0.04 s | 0.06 s | 0.09 s |
| Full rebuild | Unused transit endpoint | 0.05 s | 0.05 s | 0.10 s |
| Full rebuild | Transit endpoint + one scope | 1.10 s | 4.03 s | 16.15 s |
| Incremental, per event | No transit endpoint | 9.3 ms | 9.6 ms | 9.6 ms |
| Incremental, per event | Unused transit endpoint | 13.0 ms | 15.6 ms | 21.1 ms |
| Incremental, per event | Transit endpoint + one scope | 24.2 ms | 34.9 ms | 58.9 ms |

Measured with the review probes on macOS arm64 and PostgreSQL 16.14: ordinary batch runs, projected every two events. By extrapolation, rebuilding 4,000 events with a transit endpoint and a scope would take about 27 minutes.

Two code paths cause it:

- `project_batch` deletes and re-derives every observation for each batch once any endpoint has `transit: true` (`projection.py:269-280`).
- With a transit endpoint present, the coverage-notice pass derives the full graph twice for every ledger entry, before and after it (`coverage_notices.py:97-99`).

**Consequences**

- `glineage operator rebuild` gives up at the CLI's 15 s socket timeout (`cli.py:195`) while the server keeps working.
- A migration that resets the projection generation, as `0005_coverage.sql` does, forces a full rebuild inside the startup hook, before the service answers health checks.
- The M5 reference workload (480 events, no transit endpoint) never takes this path, so its passing budgets say nothing about it.

A related risk, from code reading only: with missing delivery IDs, each transit hop links every candidate in the 24 h window, so path enumeration multiplies by the candidate count at each hop (`transit.py:196-218`).

**Suggested fix:** re-derive only the runs whose transit passages a batch touches, and compute coverage notices from each batch's changed observations rather than two full derivations per entry. Add a transit-and-scope profile to [the reference workload](../conformance/reference-workload.json).

## Medium findings

None of these corrupt data, but each one either strands an operator or will not hold up at pilot volume.

### M1 · A withdrawal can never be reversed

Once an operator withdraws an accepted event, no supported interface can restore it. In the probe, correcting the withdrawal receipt and correcting the original again both returned 409 `stale_evidence` (`storage.py:497-500`). A producer resubmission returned the original receipt with 200, because deduplication still matches the withdrawn key (`storage.py:417-431`).

A mistaken withdrawal therefore removes that movement permanently. Allow a replacement whose target is a withdrawal, revalidated against the original trust scope.

### M2 · List cursors expire on any write

The endpoint, edge, observation and projection-diagnostic lists return 409 `stale_cursor` once the projected checkpoint moves after the first page (`query.py:51-52`). Every ledger entry moves it, including heartbeats and unrelated registry writes. The probe reproduced this with a single endpoint registration between pages.

Under live traffic a caller therefore cannot page past 100 items. Use keyset pagination on the sort key and report each page's checkpoint instead of rejecting the cursor.

### M3 · Raw reduction leaves the full event in the ledger

`reduce-raw` deletes only the `raw_submission` bytes (`storage.py:549-556`). The normalized ledger record keeps the whole event, every custom facet included, with only `eventTime` rewritten (`storage.py:446-450`). Readers can still fetch it from `/api/v1/evidence/{id}`.

If raw retention exists to drop sensitive or bulky content, it does not do that. Either keep only the fields replay needs in the normalized record, or document that reduction removes duplicate bytes only.

### M4 · Reports and status scan all history

- Each report loads every observation before T for the environment, with no lower bound (`reconciliation.py:65-76`).
- Each report and each `operator/status` call scans every accepted event from monitored sources to work out liveness (`coverage.py:247-271`). Status also counts the whole ledger (`operations.py:21-25`).
- Every request opens a new PostgreSQL connection with no pool (`storage.py:164-167`), and issuing a report opens two.

Request time and memory grow with total history rather than the report window. Bound the reads by the longest cadence or lookback in play, keep liveness and counts as projected state, and add a connection pool.

### M5 · Monitoring scopes cannot be ended or amended

A scope is registered once; registering the same ID again returns 409 `scope_exists` (`storage.py:206-209`), and no command sets `effectiveTo` later. After an endpoint is decommissioned, its scope turns silent and keeps that endpoint and its edges labelled silent indefinitely. Add a close-scope command that appends an effective end, as agreement termination does.

### M6 · Version lag can go unreported

Findings are computed only for edges that appear in the report (`reconciliation.py:378-389`). An active agreement whose selectors are all prefixes with no confirmed dataset yet produces no edge (`reconciliation.py:96-106`), so it appears only under `unmatchedSelectors`.

Such an agreement never receives `version_lag`, although the specification applies version lag regardless of recent movement. It also never receives a dormant or unverified result; confirm whether that is intended. Report agreement-level findings for active agreements that have no edge rows.

## Low findings and repository hygiene

These are worth fixing in passing; none blocks the pilot.

- **L1 · Agreement times.** `Transition.effectiveAt` accepts any time (`agreements.py:79-82`), though the specification allows activation only at or before receipt. A future-dated activation shows as `proposed` until it starts, because `as_of` has no scheduled state (`agreements.py:158-174`). A suspension or termination can also be backdated before the revision's start, silently leaving an empty interval (`agreements.py:305-315`).
- **L2 · Future report end.** `report_slice` accepts any T (`reconciliation.py:40-53`), so an immutable report can be issued for a time that has not happened yet. Reject a T later than the request time, or label such reports provisional.
- **L3 · Ingest lock scope.** `ingest` reads its receipt time, takes the ledger head lock, then normalizes up to 2 MB of JSON in PostgreSQL while holding it (`storage.py:385-404`). That serializes the expensive step, and receipt times can run backwards relative to ledger positions. Normalize before locking and stamp the time after.
- **L4 · Dead code.** `_event_evidence`, `_reported_facets` and the branch that calls them handle observations without `deliveredForms` (`reconciliation.py:110-146`, `175-177`, `359-360`). Every observation projected since M3 has that field, and the coverage run shows these lines never execute. Remove them.
- **L5 · Error responses.** No handler covers unexpected exceptions (`api.py:127-150`), so an `IntegrityError` or a bug returns a plain-text 500 outside the API's error contract. `from_env` calls `int()` and `float()` on settings directly (`api.py:357-362`), so a typo crashes startup with a raw traceback.
- **L6 · Permission names.** `Grant.permissions` accepts any string (`auth.py:13-16`), so a typo such as `graph:reads` silently grants nothing. Validate against the known permission set.
- **L7 · CLI and `localhost`.** `--auth-file` requires the host `127.0.0.1` or `::1` (`cli.py:168-169`), so `--url http://localhost:8088` fails with a misleading message. Accept `localhost`, or say why it is refused.
- **L8 · CI pinning.** The Dockerfile pins images by digest, but `.github/workflows/ci.yml` pins `actions/checkout`, `astral-sh/setup-uv` and `actions/upload-artifact` by tag only. Pin them to commit SHAs.
- **L9 · Repository hygiene.**
    - `glineage.dump` is a 55 KB `pg_dump` of a quickstart database, raw submissions included, committed in `5b9cc16`. The [M5 guide's backup step](m5-release.md#verify-a-backup-and-restore) writes that file into the project folder, and `.gitignore` does not exclude it.
    - `local-auth.json` holds placeholder tokens that pass development-token validation (24 or more ASCII characters). Anyone who runs it with `GLINEAGE_ENABLE_DEV_TOKENS=1` gets publicly known credentials, so use values that fail validation.
    - `.DS_Store` is tracked, and `proposal.json` and `activation.json` sit at the repository root rather than under `examples/`.

## Test coverage gaps

Line coverage of `src/glineage` is 88% across the 202 tests, and the gaps sit on exactly the paths behind C1 and H1.

- `_schema_fields` (`deliveries.py:147-157`) never runs, because no test sends a `schema` facet.
- The `Projector` thread loop and its retry path (`projection.py:286-308`) never run, because the test harness sets `run_projector=False`. The startup projection in the lifespan hook is untested too.
- No test, tool or reference workload times projection or rebuild with a transit endpoint and a monitoring scope together.
- Several agreement refusals are untested: `contract_already_superseded`, `agreement_revision_exists`, `agreement_already_closed`, `empty_effective_interval` and `invalid_amendment_time` (`agreements.py:287-339`).
- The CLI sits at 71%. Its retry loop for 202 responses (`cli.py:186-209`) and several command builders are untested, and pytest never runs `quickstart.py`; only `tools/check_m5.py` does.

## How the findings were verified

Each Probe finding was reproduced against a real PostgreSQL 16.14 instance without changing the code under review.

1. Environment: macOS arm64, Python 3.12.12 through uv 0.9.27, and PostgreSQL in a disposable Compose project (`glineage-review`, port 55433), removed afterwards.
2. Suite: `GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55433/glineage python -m pytest -ra` gave 202 passed. Coverage came from `coverage run --source=src/glineage` over the same run.
3. Probes: pytest files reusing `Harness`, `configure`, `data` and `event` from `tests/`. Each drives the app in-process through FastAPI's `TestClient` and calls `project_batch` as the projector thread does.
4. Cases: withdrawal reversal (M1), a cursor after one unrelated write (M2), projection timing in three setups (H1), a deep `schema` facet, an 8,000-digit fraction, a restart with a bad entry pending, and recovery by withdrawal with and without a scope (C1).
5. Contract: `contracts/openapi.yaml` compared with the served routes in code. Only path-parameter names and the trivial `GET /` differ.

The probe files are not committed. Turning the C1, H1, M1 and M2 probes into regression tests is the quickest way to guard the fixes.
