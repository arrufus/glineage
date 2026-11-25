# GLineage Implementation Plan

**Status** M0–M4 complete. M5 release candidate qualified locally. Pilot and publication gates open. Updated 24 November 2026.

This plan tracks implementation of the [GLineage Product Specification](GLineage%20Product%20Specification.md). GLineage can ingest ordinary OpenLineage runs, evaluate agreement authority and monitoring coverage, and rebuild its graph from retained evidence. The pilot release requires all 15 acceptance scenarios to pass through the supported public interfaces.

## Architecture

The HTTP API runs in FastAPI with a projector. PostgreSQL holds the append-only ledger, registry state, graph projection and issued reports. Psycopg provides explicit transaction boundaries, and versioned SQL migrations run at service startup. The M5 quickstart will run the service and development PostgreSQL using Compose. [FastAPI features](https://fastapi.tiangolo.com/features/), [Psycopg transaction management](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)

| Area | Responsibility |
| --- | --- |
| HTTP API and Python clients | Expose OpenLineage ingest, registry writes, scoped checkpoints, graph queries and reconciliation. Keep CLI and facet helper usable without the server dependencies. |
| Admission and registry | Authenticate, validate in scope, resolve identity, check agreement overlaps and append normalized evidence. Keep quarantine and authorization diagnostics separate from accepted movement. |
| Ledger and projector | Commit evidence in order, then materialize runs, shares and coverage with provenance. Support restart, correction and deterministic rebuild. |
| Reconciliation | Read one fully materialized checkpoint. Evaluate agreement authority and movement at event time, assess coverage, and return ordered findings plus evidence. |
| Report history | Issue immutable reports and append finding revisions or withdrawals. Keep previews and display filters free of writes. |

Organize the repository around `src/glineage/`, `schemas/`, `migrations/`, `tests/`, `conformance/` and `examples/`. Keep the HTTP and database code at the service boundary. The helper builds facets, the CLI calls the API, and the server owns the rules and persistence.

### Persistence and consistency

| Data | Implementation approach |
| --- | --- |
| Ledger and receipts | Use a head row locked inside the same transaction as the append. Allocate the next position and write all related evidence and transactional registry state together. Return a receipt only after commit. This makes a checkpoint a committed prefix even when submissions arrive concurrently. Store removable raw payloads separately from the normalized ledger record. |
| Admission identity and deduplication | Store the logical run key, per-event key, canonical comparison data, original accepted receipt and frozen mapping references. Keep the active correction reference separate from the original event. Preserve coverage-affecting rejections and gaps with replayable scope and interval data. |
| Registry | Serialize endpoint, mapping, source binding, monitoring scope, agreement and contract-version writes inside the ledger transaction. Check selector and interval intersections before activating an agreement or committing an alias. |
| Projection | Commit each batch and checkpoint together under the projector lock. Recalculate affected direct runs and cross-run transit links. Derive scoped coverage invalidations from recorded evidence. Alias changes and operator rebuilds publish a separate replay generation atomically. |
| Reads and issuance | Read the checkpoint and report inputs in the same consistent PostgreSQL snapshot. Return a retryable pending response until the requested minimum checkpoint is ready. Serialize issuance within the same report request identity so an older checkpoint cannot supersede a newer report. |

Keep write transactions short. Benchmark the serialized append path with representative pilot traffic before investing in more concurrency. PostgreSQL's row locks and repeatable-read snapshots are the starting mechanisms for the committed prefix and consistent report reads. [PostgreSQL explicit locking](https://www.postgresql.org/docs/current/explicit-locking.html), [PostgreSQL transaction isolation](https://www.postgresql.org/docs/current/transaction-iso.html)

## Milestones and dependencies

| Milestone | Depends on | Status | Demonstrable exit |
| --- | --- | --- | --- |
| M0 · Freeze the build contracts | Product spec | Complete | Reviewable schemas and API contract, fixed-clock fixtures, dependency pins and repeatable local PostgreSQL test setup. |
| M1 · Ingest a plain run and report one edge | M0 | Complete | An authenticated `START` and `COMPLETE` produce one direct edge and an undeclared preview. A retry returns the original receipt. |
| M2 · Register agreements and issue reports | M1 | Complete | An authorized, backdated activation changes the same report slice from undeclared to governed, with both issuances retrievable. |
| M3 · Complete projection and replay | M1, plus M2's overlap checks for aliases | Complete | Streaming, transit, alias, correction and retention cases reproduce the expected graph and evidence after replay. |
| M4 · Qualify findings with coverage | M2 and M3 | Complete | The same active agreement can be dormant or unverified depending on checkpoint evidence. Cadence, volume, version lag, coverage denominators, and report history have verified outcomes. |
| M5 · Package and qualify the MVP | M1–M4 | Release candidate qualified locally | The quickstart, local acceptance suite and reference workload pass. Pilot-owner validation and public distribution remain release gates. |

The M5 candidate packages the combined service. The release candidate passes the Airflow and Marquez transport checks.

### Close each phase in this plan

Before handing off to the next phase, add a dated delivery and verification entry under the completed milestone. Record what shipped, any scope or design changes, the acceptance scenarios exercised, the actual test results, and links to the demonstration or reproduction steps. Carry any deferred work to its owning milestone. Update the milestone table and document status after the required tests and live checks pass.

### M0 · Freeze the build contracts

1. Scaffold Python packaging, PostgreSQL migrations, a local database and CI with a clean-install database test. Record the decision on module boundaries and transactional ledger ordering.
2. Draft the ingest route, registry commands, evidence inspection and report preview/issuance API. Define receipt and error shapes, minimum-checkpoint polling, registration idempotency and the permission matrix. Reserve `POST /api/v1/lineage` as the proposed OpenLineage route and verify it with the pinned Airflow transport. [Airflow OpenLineage configuration](https://airflow.apache.org/docs/apache-airflow-providers-openlineage/stable/configurations-ref.html)
3. Vendor the selected OpenLineage schemas for local validation. Draft the six versioned GLineage facet definitions, including the exact placement and `deliveryId` shape. Write one plain run fixture and valid and invalid examples for each facet placement. Use immutable canonical schema URLs when publishing. [OpenLineage schema 2-0-2](https://openlineage.io/spec/2-0-2/OpenLineage.json), [OpenLineage facet rules](https://openlineage.io/docs/spec/facets/)
4. Pin Airflow, its OpenLineage provider and client, and Marquez for integration tests. Capture a real Airflow payload with a local HTTP receiver and smoke-test plain and enriched payloads against Marquez. Record HTTP acceptance and facet preservation as separate outcomes. [Marquez quickstart](https://marquezproject.ai/docs/quickstart/)
5. Define the conformance case format. Store ordered commands and events, event and receipt times, config and schema versions, requested report end `T`, ledger checkpoint `K`, and expected projections, findings and coverage. Write the first fixtures before implementing the rules they exercise.

**Delivered 23 November 2026.** Added Python packaging, the initial PostgreSQL ledger migration, disposable Compose test infrastructure, and CI. Defined the API contract, six locally validated GLineage facet placements, and the conformance case format. Pinned and exercised Airflow, OpenLineage, and Marquez interoperability.

**Verified.** 45 tests passed from a clean wheel. The pinned Airflow provider emitted a real task run over local HTTP, and Marquez accepted the plain and enriched payloads and preserved all six facet variants in event history. [M0 contracts and verification](docs/m0-contracts.md)

### M1 · Ingest a plain run and report one edge

1. Create the ledger, receipts, evidence, quarantine and checkpoint migrations. Test concurrent appends, rollback, restart after commit and receipt reuse after a client times out.
2. Add the shared authorization layer. Bind producer credentials to stable source IDs and permitted jobs. Support a configured enterprise token issuer and scoped local credentials for the quickstart. Test reader, producer, monitor, operator and party-authorized steward permissions as their surfaces are introduced.
3. Implement the raw OpenLineage HTTP boundary so malformed authenticated requests can be quarantined with a reason and receipt. Enforce payload limits, validate against the local schema catalogue and preserve unrelated custom facets. Scope deduplication to authenticated source, job and run. An exact replay has no coverage or movement side effects.
4. Implement endpoint and source registration, deterministic provisional IDs, and basic batch assembly. Use the registry mapping anchored at admission and form direct input and output edges only from successful movement. Provide a graph query and an undeclared report preview at one `T` and `K`.

**Exit evidence** One plain batch fixture exercises registration, HTTP ingest, projection, query and preview against PostgreSQL. Input metadata that arrives at `START` links to the same run's `COMPLETE`. The restart and duplicate tests show one observation.

**Delivered 23 November 2026.** Added scoped bearer authentication, endpoint and producer registration, durable evidence receipts, quarantine, anchored identity, deduplication, and direct batch projection. A reader can inspect the graph and preview an undeclared flow from a consistent checkpoint.

**Verified.** 88 tests passed from a clean wheel against PostgreSQL 16.14. Live checks covered provider-originated Airflow events and receipt reuse after restart. They produced one confirmed edge and one undeclared finding. This exercised the Airflow-to-graph portion of AC-01 and M1 job-scope and reader authorization for AC-08. [M1 service and verification](docs/m1-service.md)

### M2 · Register agreements and issue reports

1. Implement agreement commands for proposal, activation, amendment, suspension and termination, with effective time and receipt time stored separately. Add expected-predecessor checks and compare exact and prefix selectors over potential dataset names. Use real concurrent transactions to verify overlap rejection and adjacent interval acceptance.
2. Match observations at event time. Preserve lapses, check emitter claims independently, and surface current declaration separately. Add literal version pins, closed Semantic Versioning ranges and authorized supersession.
3. Implement versioned CI registration files with stable command IDs. Wire `glineage endpoint register`, agreement commands and report retrieval through the API. Treat command names as proposed until the CLI contract is frozen.
4. Persist the report request identity, rule settings, evaluated windows and checkpoint. Add per-edge finding fingerprints with stable evidence references. Atomically compare and issue an immutable snapshot, reusing unchanged findings and appending supersessions or withdrawals. Implement minimum-checkpoint handling, including a delayed-worker test.

**Exit evidence** Demonstrate AC-02, AC-03 and AC-05 over the API. Confirm the same-window reissue history, including the prior report and its finding references, after a backdated activation.

**Delivered 23 November 2026.** Added party-scoped agreement commands, effective revisions and contract references. Exposed agreement, report, and finding history through the CLI and API. Added scoped development CLI authentication through `--auth-file` and `--principal` for local demonstrations.

**Verified.** 111 tests passed at M2 closeout against PostgreSQL 16.14, and the local CLI authentication follow-up brought the suite to 116 passing tests. Coverage included AC-02, AC-03, AC-05, the agreement authorization portion of AC-08, and the overlap and stale-predecessor checks in AC-14. The live CLI check reproduced the finding withdrawal and both immutable reports after a backdated activation and restart. [M2 agreements, reports, and verification](docs/m2-agreements-reports.md)

### M3 · Complete projection and replay

1. Extend the run assembler for event-time ordering, conflicting terminals, late updates, explicit streaming delivery and period deduplication, and final deliveries. Permit replacements and withdrawals only through operator correction with the original trust scope. Use persisted authority and mapping references on replay.
2. Derive transit pairs from direct field lineage. Record indirect dependencies as provenance. Join transit deliveries by matching the intervening dataset and explicit delivery ID with causal ordering. Keep uncorrelated paths inferred. Group confirmed paths by edge and delivery, preserving delivered forms and relevant claims.
3. Apply aliases to projected keys under the agreement overlap rule. Rebuild from the normalized ledger in a separate projection generation. Compare canonical results at the same `K`, then use the projector lock to publish atomically once the rebuilt checkpoint reaches the active checkpoint. Use the same path for alias changes that require a full rebuild.
4. Exercise raw-payload reduction with retained normalized evidence. Seed an unresolved coverage gap through a ledger fixture and verify that rebuild preserves it for M4 to interpret. Document which normalized fields survive raw reduction and how operators recover or rebuild without changing original receipt IDs.

**Exit evidence** Graph and replay cases for AC-06, AC-07, AC-12 and AC-13 reproduce the expected graph, trust diagnostics and retained gap evidence after restart or rebuild. A missing facet or delivery ID never promotes an inferred path to confirmed movement.

**Delivered 23 November 2026.** Added streaming delivery and period deduplication, terminal conflict handling, and confirmed and inferred transit paths with grouped formats and supporting evidence. Added scoped replacements and withdrawals, alias overlap checks, and atomic replay generations. Migration `0004_projection_replay.sql` replays existing evidence under report rule version `mvp-draft-2`. The transit lookback is recorded at first M3 startup. The operator can expire raw request bodies while preserving normalized evidence, receipts, diagnostic reasons, issued reports, and the unresolved gap fixture. M4 will use retained gaps to assess coverage.

**Verified.** All 146 tests passed from a clean wheel against PostgreSQL 16.14. AC-06, AC-07, AC-12 and AC-13 passed. Live checks covered actual Airflow ingest, agreement and finding history, and CLI correction, alias, retention, rebuild and restart. The Marquez regression preserved all six facet variants. The six-scene stakeholder demo runs against a temporary service with synthetic data. [Stakeholder walkthrough](docs/m3-projection-replay.md), [Engineering smoke check](tools/check_m3.py)

### M4 · Qualify findings with coverage

1. Implement monitoring scopes, delegated heartbeat and checkpoint writes, gaps and repair. Record source and scope, effective interval, receipt and authorized actor. A checkpoint sender attests completeness only after durable receipts for eligible deliveries. Record contradictions and replay their effects on coverage. Provide CLI commands and a reference script that exercises this protocol against a controlled source.
2. Implement interval union, clipping and gap subtraction. Evaluate the latest qualifying complete-through time `W` for inactivity using the report end `T`. Keep liveness based on timely receipts and let historical cadence checks use historical completeness independently. Show coverage pending after `W` and preserve positive evidence arriving in that interval.
3. Complete the finding and aggregation rules. Return cadence and volume outcomes with reasons and evidence, evaluate version lag, and select the primary finding by precedence. Compute endpoint and edge coverage denominators before display filters. Expose inferred-only candidates and unmatched selectors separately where specified.
4. Run the fixed-clock cases from the spec against the actual reconciliation path. Include a known drop followed by a live heartbeat, a late observation contradicting a checkpoint, and a declared edge with recent movement outside the selected lookback. Verify that the report still accounts for a gap after rebuild and raw reduction. Reissue a prior report to verify changes and withdrawals.

**Exit evidence** AC-04, AC-09, AC-11 and AC-15 pass through the API. The quickstart can reproduce both dormant and unverified outcomes. A plain Airflow feed still yields movement evidence when a pilot source has no completeness checkpoint.

**Delivered 23 November 2026.** Added scoped monitoring registration and CLI commands for heartbeats, checkpoints, gaps and repairs. Coverage evaluation distinguishes source liveness from complete evidence. It links late deliveries and scoped failures to the affected coverage and preserves those interruptions through replay. Reports now show dormancy through the verified time, pending coverage, unverified reasons, cadence and volume checks, and separate endpoint and edge coverage counts. Migration `0005_coverage.sql` upgrades the projection. M4 reports use rule version `mvp-draft-3`.

**Verified.** All 187 tests passed from a clean wheel against PostgreSQL 16.14, covering AC-04, AC-09, AC-11 and AC-15. The live walkthrough demonstrated a dormant agreement, a live monitor with an unresolved gap, measured volume drift, a late delivery that changed a finding, and a repair. It reproduced the report after raw reduction, rebuild and restart. The live Airflow, agreement, replay and Marquez regressions also passed. [M4 stakeholder walkthrough](docs/m4-coverage.md), [Live verification script](tools/check_m4.py)

### M5 · Package and qualify the MVP

1. Complete and package the Python helper and CLI. Validate all six facet definitions and exercise the helper's bounded, asynchronous sender during service downtime. Surface delivery failures so a monitor can report a gap.
2. Build the application image and one-command Compose quickstart. Document migration, config and token setup, sample endpoint registration, ingest, report issuance, checkpoint submission and recovery. Check that local credentials are enabled only in the quickstart configuration.
3. Run the complete release suite on the packaged service. Post the same captured plain and enriched fixtures to GLineage and the pinned Marquez version. Record version and placement-specific preservation in the compatibility matrix.
4. Run the agreed pilot workload, measure ingest and query latency, projection lag and lock contention, and test backup/restore, replay and raw retention. Release under Apache 2.0 with the conformance set, schema URLs, supported versions, CLI/helper package and container image after the implementation and pilot gates pass.

**Delivered 24 November 2026.** Packaged the `0.1.0rc1` wheel, source archive and non-root container under Apache 2.0. The one-command Compose quickstart creates scoped local credentials, records ordinary lineage and issues a sample report with governed, dormant, and unverified results. The Python SDK builds all six facet variants and returns a receipt or failure from its bounded asynchronous sender. The service exposes versioned schemas, readiness, and scoped operational status.

**Verified.** All 202 tests passed from a clean wheel against PostgreSQL 16.14. The packaged server accepted live Airflow events. GLineage and Marquez accepted the same plain and enriched fixture bytes and preserved all six facet placements, completing the local AC-01 and AC-10 checks. The sender surfaced a real outage and reused the receipt after recovery. Backup, restoration into a separate database, and rebuild reproduced the issued report, evidence and graph after raw reduction. The reference workload delivered 480 events and produced 240 observations within its local budgets. The release manifest records the inspected image and hashes of the artifacts and verification results. [M5 quickstart and qualification](docs/m5-release.md), [Reference workload](conformance/reference-workload.json)

**Review follow-up, 24 November 2026.** The [M5 code review](docs/m5-code-review.md) found one critical, one high and six medium issues, all now fixed. Admission bounds and per-run isolation keep one event from stopping projection or startup. Transit projection re-derives only the runs a change can reach. Withdrawals can be reinstated and graph cursors survive projection progress. Raw reduction removes facets the rules do not read. Report reads are bounded, scopes can be closed, and version lag is reported for agreements without edges. Migration `0006_review_fixes.sql` adds the supporting indexes and rebuilds the projection once. Reports use rule version `mvp-draft-4`.

**Verified.** All 214 tests passed against PostgreSQL 16.14 with 90% line coverage. The service checks passed, and the compatibility checks passed on the rebuilt image, including live Airflow, Marquez 0.50.0, backup and restore, and the reference workload with 48 transit handoffs.

**Open release gates.** The pilot owner must confirm a representative source, workload, retention policy and acceptance targets before pilot validation. Public distribution requires the canonical facet schema host and publication destination. The locally qualified candidate uses the existing immutable draft schema identity. The [Phase 2 plan](GLineage%20Phase%202%20Plan.md) carries these gates forward: M6 settled the schema host and proposed pilot targets, and M11 validates the pilot.

## Acceptance traceability

Run domain cases in CI on each change. Exercise durability, concurrency, authorization and see-your-writes behavior against PostgreSQL. For release, use public HTTP and CLI entry points and the packaged containers.

| Spec gate | First milestone | Release evidence |
| --- | --- | --- |
| AC-01 | M1 | Clean one-command startup, CLI endpoint registration and direct graph from an Airflow provider run. |
| AC-02 | M2 | CLI activation and idempotent registration file retry. Two issued reports explain the transition from undeclared to governed. |
| AC-03 | M2 | Fixed-clock expiry, suspension and amendment boundaries, including late observations and removed selectors. |
| AC-04 | M4 | Complete, gapped and mismatched scopes, ongoing heartbeats after a lost delivery, and checkpoint contradiction. |
| AC-05 | M2 | Wrong agreement claim remains recorded while independent matching and finding order remain visible. |
| AC-06 | M3 | Self-read, direct and indirect field lineage, absent column lineage, correlated transit and multiple delivered forms. |
| AC-07 | M3 | Duplicate, conflict, quarantine and operator correction with restart/rebuild after raw reduction. |
| AC-08 | M1–M2 | Job authorization, producer read denial, consumer activation denial and successful scoped retry. |
| AC-09 | M4 | Cadence against historical coverage, compatible and missing volume evidence, and registry-driven version lag. |
| AC-10 | M5 | Six facet placements validate, identical HTTP payloads pass in both backends, and preservation is recorded in the matrix. |
| AC-11 | M4 | Environment and finding filters, cross-environment edges, isolated endpoints and low-coverage denominators. |
| AC-12 | M3 | Shared UUID across runs, contradictory terminals and streaming deduplication. |
| AC-13 | M3 | Distinct ownership within a warehouse, stable provisional IDs, alias overlap protection and rebuild. |
| AC-14 | M2 | Concurrent overlap before dataset discovery, adjacent intervals and stale predecessor rejection. |
| AC-15 | M4 | Minimum-checkpoint query, same-slice reissue, withdrawal and stable immutable history. |

## Decisions that affect release

| Decision | Resolve by | Evidence or outcome |
| --- | --- | --- |
| Runtime and compatibility pins, token issuer and CLI contract | M0 | Supported runtime and database versions, Airflow and Marquez fixtures, scoped token test credentials and documented API/CLI interfaces. |
| Pilot source for completeness attestations | Before M5 pilot validation | The controlled source exercised the protocol in M4. Select the pilot's monitor and scope using source history or durable receipts sufficient to attest delivery. |
| Pilot limits and targets | Set with the pilot owner before M5 validation | Workload mix, ingest rate, report query sizes and latency, payload limit, raw and normalized retention, and acceptable projection lag. Use results to decide whether the serialized ledger path needs work for the pilot. |
| Public distribution | Before the public release | Canonical schema host and package names, ownership and maintenance, upstream OpenLineage review timing, and an immutable release manifest with pinned versions. |

The pilot is ready when the packaged quickstart and compatibility suite pass, the representative workload meets the agreed targets, and operators can explain an issued finding from its retained observation, agreement revision and coverage evidence. The post-MVP sequence remains in the product specification.
