# M16 · Warehouse harvester and application observations · Plan

**Status** In progress. On 23 December 2026 the product owner made [Phase 3 decision 7](#decisions), for Snowflake, and confirmed the nineteen [design choices](#design-choices), and the build started. All eight steps are built. On the 28-day ledger, a preview of the busiest environment misses the report budget, which the product owner accepted the same day. M16 is complete once CI passes on the merge to main · 23 December 2026

M16 shows the consumers that emit no lineage. Dashboards, notebooks and services that query a warehouse directly are invisible to GLineage today, because its evidence comes only from OpenLineage producers. A harvester reads the warehouse's own access history and sends what it finds as ordinary run events. It attests coverage only for the intervals it has read completely, so a report can say a consumer was *harvested*, and a stopped harvester can never make an agreement look dormant. An SDK helper lets an application that reads a dataset thousands of times an hour send one observation per hour. The [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#m16--warehouse-harvester-and-application-observations) defines the milestone, and its exit is:

> A dashboard that queries the warehouse and emits no lineage appears as a consumer, with the columns it read, under harvested coverage. A stopped harvester produces a gap, never dormancy.

M16 builds on Phase 2's coverage rules, CV-1 to CV-3 in the [product specification](../GLineage%20Product%20Specification.md), on [M8](m8-schema-drift-attributes-plan.md)'s column evidence, on [M12](m12-discovery-onboarding-plan.md)'s discovery, and on [M14](m14-registers-impact-plan.md)'s registers, which already show each edge's coverage level. Code links point at the lines as they stand at commit `681f044`.

## Decisions

The product owner made Phase 3 decision 7 on 23 December 2026, choosing Snowflake as recommended. It governs the warehouse harvester, which the Phase 3 plan numbers step 3 and this plan step 5.

| Decision | Choice | Why |
| --- | --- | --- |
| The first warehouse (Phase 3 decision 7) | Snowflake, read from `ACCOUNT_USAGE.ACCESS_HISTORY` and `QUERY_HISTORY`. Made on 23 December 2026. | Of the three common warehouses, only Snowflake records the columns each query read, lists the queries it leaves out, and states how late that record can be. The stated maximum is what lets a harvester say an interval is complete. One read-only database role covers both views. The table below compares the three. |

| Warehouse | Columns read | When an interval is complete | Least-privilege access | Against |
| --- | --- | --- | --- | --- |
| Snowflake | `ACCESS_HISTORY` lists each query's directly accessed objects and their columns, by query ID. A read through a view records the view, and the base table separately. Failed queries, `RESULT_SCAN` and reads of Account Usage views aren't recorded. | Its latency "may be up to 180 minutes". `QUERY_HISTORY`, which holds the role, query tag and warehouse, is up to 45 minutes. Both keep 365 days. | The `SNOWFLAKE.GOVERNANCE_VIEWER` database role reads both views | Needs Enterprise edition or higher. Snowflake calls its latencies approximate maximums, and marks no interval as final. |
| Databricks | `system.access.column_lineage` records pure reads with their columns, from pipelines, notebooks, jobs, SQL queries, dashboards and a few other Databricks sources. Other clients' events "aren't supported". | Lineage is "a subset of all read/write events", and its latency isn't stated | `USE CATALOG`, `USE SCHEMA` and `SELECT` on the system tables, granted by an account admin who is also a metastore admin | A harvester can't attest a complete interval from a subset, so it could add evidence but not harvested coverage, and AC-38 couldn't pass |
| BigQuery | `INFORMATION_SCHEMA.JOBS` lists tables but no columns. Columns appear only in Data Access audit logs, as `TableDataRead.fields`. | `JOBS` is "near real-time", with no figure. The audit logs' latency isn't stated. | `roles/bigquery.resourceViewer` and `roles/bigquery.user`, and `roles/logging.privateLogViewer` for the audit logs | Two records to join, and neither states when an interval is complete |

The Phase 3 plan sets a short task session after M14. It hasn't run, because [decision 10](../GLineage%20Phase%203%20Plan.md#decisions-needed) on task sessions is open. Steps 1 to 6 don't depend on it. If it runs before step 7, its findings shape the screens.

## Where M16 starts

| Input | State at `681f044` |
| --- | --- |
| Coverage levels | Instrumented, silent and unobserved. An edge is instrumented when a matching scope's checkpoints cover its window continuously, and its latest checkpoint ends within the scope's heartbeat of the report end. The latest end wins, then the scope ID ([coverage.py:318](../src/glineage/coverage.py#L318), [339](../src/glineage/coverage.py#L339)). An endpoint is instrumented when any active scope is live ([reconciliation.py:494](../src/glineage/reconciliation.py#L494)). Low edge coverage reads the instrumented share ([reconciliation.py:514](../src/glineage/reconciliation.py#L514)). CV-2 and CV-3 specify a *harvested* level, which nothing builds, and CV-1 says "Warehouse and gateway harvesters follow later". |
| Scopes and coverage commands | A scope names its source, endpoint, direction, dataset selector, counterparties or all counterparties, and heartbeat ([models.py:155](../src/glineage/models.py#L155)). It can't change once registered ([storage.py:355](../src/glineage/storage.py#L355)). Heartbeats, checkpoints, gaps and repairs ([models.py:183](../src/glineage/models.py#L183)) arrive at `POST /api/v1/coverage/commands` ([api.py:319](../src/glineage/api.py#L319)). No interval may extend past its receipt time ([storage.py:473](../src/glineage/storage.py#L473)). An unresolved gap overrides overlapping checkpoints until a repair. |
| Sources and ingest | A source admits run events for the jobs in its job scopes ([storage.py:789](../src/glineage/storage.py#L789), [815](../src/glineage/storage.py#L815)). Job and dataset mapping rules resolve names to endpoints. An unmapped name gets a provisional endpoint, which M12's discovery groups with others in its namespace, and splits by the segments of their names on request ([discovery.py:129](../src/glineage/discovery.py#L129)). A grant binds a principal to one source ([auth.py:24](../src/glineage/auth.py#L24)). |
| Repeated events | An event is keyed by its source, job, run ID, type and time. The same content returns the first receipt, and different content is refused with `event_conflict` ([storage.py:573](../src/glineage/storage.py#L573), [633](../src/glineage/storage.py#L633)). |
| Deliveries | A batch run's COMPLETE gives one delivery. A streaming or long-running run gives one for each RUNNING update that a `glineage_share` delivery ID or period marks ([deliveries.py:90](../src/glineage/deliveries.py#L90), [284](../src/glineage/deliveries.py#L284)). The `inputStatistics` facet's rows and bytes become volume ([deliveries.py:140](../src/glineage/deliveries.py#L140)). A cadence check drifts only when a delivery is late, never when deliveries are frequent ([movement_checks.py:36](../src/glineage/movement_checks.py#L36)). |
| Column evidence | Column lineage, or the input schema facet of a source registered with `inputSchemaShowsColumnsRead` ([models.py:254](../src/glineage/models.py#L254), [attribute_checks.py:23](../src/glineage/attribute_checks.py#L23)). M8's attribute checks, M12's drafts, and M14's registers and impact analysis all read it. |
| Registers | Each register row shows its edge's coverage level. AC-33's harvested consumer waits for M16 ([M14 plan](m14-registers-impact-plan.md#acceptance)). |
| Policies | A row rule is *unknown* when a selected row isn't instrumented, and the edge coverage rule counts instrumented edges ([policies.py:281](../src/glineage/policies.py#L281), [314](../src/glineage/policies.py#L314)). The policy schema, Policy-1, is unpublished until `0.3.0`. |
| SDK | Builders for run events and GLineage's facets, and `AsyncSender`, which queues events and fails open ([sdk.py:47](../src/glineage/sdk.py#L47), [53](../src/glineage/sdk.py#L53), [130](../src/glineage/sdk.py#L130)). Nothing counts reads. |
| Published schemas | Facet schema 0-2-0 and conformance case schema 1 are published, and can't change ([publish_schemas.py:29](../tools/publish_schemas.py#L29)). Case 1's coverage counts allow only instrumented, silent and unobserved. Ingest accepts facet versions 0-1-0 and 0-2-0 ([contracts.py:18](../src/glineage/contracts.py#L18)). No standard OpenLineage facet counts reads: `inputStatistics` holds rows, bytes and files read. |
| Pluggable formats | Contract adapters are a package with a base class. The `GLINEAGE-TEST` adapter exists for the conformance suite and is never enabled by default ([contract_adapters/\_\_init\_\_.py:16](../src/glineage/contract_adapters/__init__.py#L16)). |
| Monitors | GLineage has no monitor code. Monitors send coverage commands through the CLI or the API. |
| Rules and packaging | Reports use rule version `phase2-draft-2` ([reconciliation.py:23](../src/glineage/reconciliation.py#L23)). The core install needs only `jsonschema` and `referencing`, and the service is the `server` extra ([pyproject.toml:12](../pyproject.toml#L12)). |

## Scope

| In M16 | Not in M16 |
| --- | --- |
| A harvester kit: a Python base class, its state, sending, checkpoints, gaps and repairs, and a `glineage harvest` command | A harvester inside the service, or one that holds GLineage's database credentials |
| The harvested coverage level, in reports, policies, registers and screens | A second warehouse, and the transfer-gateway harvester, which stays in Phase 4 |
| One warehouse harvester, for Snowflake, as decision 7 chose | Writes by warehouse users. M16 harvests reads, which is what consumers do. |
| A test harvester that reads a JSON Lines access log, and the kit tests every harvester passes | Query text, and cost or performance data about queries |
| An SDK helper that summarizes an application's reads by dataset and period | Retrying an application's summaries from disk after the process stops |
| Facet schema 0-3-0, which adds a read count | Changes to facets other than `glineage_share` |
| Conformance case schema 2, which counts harvested coverage | Harvesting a platform's schemas or catalogue |
| A guide, least-privilege grants for the warehouse, and an end-to-end check | A quickstart scene. The stakeholder demonstration stays at six scenes. |

## How it works

```mermaid
flowchart LR
  warehouse[("Warehouse<br/>access history")] -- "read-only role" --> harvester["Harvester<br/>own process, own credentials"]
  harvester -- "one run event per consumer and period" --> ingest["Ingest"]
  harvester -- "heartbeat, checkpoint,<br/>gap and repair" --> coverage["Coverage commands"]
  app["Application<br/>with the SDK helper"] -- "one event per period" --> ingest
  ingest --> ledger[("Ledger")]
  coverage --> ledger
  ledger --> reports["Reports: harvested coverage,<br/>consumers and their columns"]
```

### A harvester is a monitor and a producer

A harvester is registered as any monitored source is:

- **A source** whose job scopes cover the harvester's job namespace, such as `snowflake://acme-analytics`, and whose `inputSchemaShowsColumnsRead` is set.
- **A principal** with `ingest:write` and `coverage:write`, bound to that source.
- **Mapping rules.** Dataset rules put the warehouse's tables on its data store endpoint. Job rules put each consumer's identity on its consumer endpoint, such as `report://finance-dashboard`.
- **A scope** on the warehouse endpoint, outbound, for every counterparty and the datasets the harvester reads, registered with `"coverageLevel": "harvested"`. Its heartbeat must be longer than the harvester's wait for history, as [the period](#periods-and-completeness) explains.

The harvester then runs a loop, every 15 minutes by default:

1. Send a heartbeat.
2. Find the last whole period whose history is final.
3. For each whole period from its cursor to that one, read the history, summarize it, send the events, and wait for every receipt.
4. Checkpoint the period, then move the cursor past it.

### Harvested observations

The harvester sends one run per consumer and period, an hour by default. The run's single COMPLETE event lists each dataset the consumer read in that period:

- **The job** is the consumer's identity. Its namespace is the harvester's, and its name is the first of the query tag, role or user that the configuration names, such as `tag:finance-dashboard` or `user:LOOKER_SVC`. Job mapping rules resolve it, as they resolve job names now. An unmapped name gets a provisional endpoint. M12's discovery groups those in the harvester's namespace, and a split of one separates them by their `tag:`, `role:` or `user:` prefix.
- **Each input** is a table or view the consumer named, with an input schema facet that lists the columns it read in the period. A `glineage_share` facet gives the period and the number of queries that read the dataset.
- **The run ID** derives from the source, the job and the period, so reading the period again sends the same event.
- **The event time** is the period's start. It depends on nothing read, so history that changed gives a conflicting event rather than a new one, and it lies inside the period, so the period's checkpoint covers it whenever it arrives. Step 3 changed this from the period's last read.

No query text is sent, only the period, the consumer, the objects and the columns. The period, consumer and table identify the queries in the warehouse's own history.

### Periods and completeness

A period is final once the warehouse's stated maximum latency, plus a margin, has passed since it ended. For Snowflake, that is 3 hours and 15 minutes by default. The harvester checkpoints a period only after every event for it has a durable receipt, as CV-1 requires of a delegated monitor. So the latest checkpoint always trails the present by the wait, a period and a poll: about 4.5 hours with the defaults. A report ending now shows harvested coverage as complete through that checkpoint, and pending after it. CV-2 counts a scope only when its latest checkpoint ends within its heartbeat of the report end, so a harvested scope's heartbeat must exceed that lag. The kit prints the minimum when it starts, and the guide gives it for each warehouse.

| Happening | What the harvester does | What reports show |
| --- | --- | --- |
| A period is read completely | Sends its events, then checkpoints it | Harvested coverage through the period |
| Reading fails | Retries each poll. After an hour of failures, it reports a gap for the period and moves on, without checkpointing the period. | A coverage gap. The period is never covered, so it never supports dormancy. |
| The warehouse no longer holds the period, after a long stop | Reports a gap with the reason `history_unavailable`, and never checkpoints the period | A coverage gap |
| A gapped period later reads completely | Sends its events, checkpoints the period, then repairs the gap. A checkpoint sent with the gap would have made these events late deliveries, each needing its own repair. | Coverage resumes, as after any repair |
| A re-read differs from what was sent, because history arrived later than its stated maximum | The service refuses the event as a conflict. The harvester reports a gap for the period, with the reason `history_changed`. | A coverage gap, which stays open, because the ledger lacks the late reads |
| The harvester stops | Nothing | The scope's heartbeat lapses, so its edges become *silent*. No checkpoint covers the stopped time, so nothing can become dormant through it. |
| It restarts | Resumes from its cursor, and reads the stopped time if the warehouse still holds it | Coverage resumes from the last checkpoint |

### Harvested coverage

A scope's `coverageLevel` is `instrumented` unless its registration says `harvested`. Edge coverage follows CV-2: the scope whose qualifying checkpoint ends latest wins, and instrumented wins a tie. The edge's level is the winning scope's. Endpoint coverage is harvested when its only live scopes are harvested, which amends CV-3. A report's counts gain `harvested`, and low coverage reads the share of edges that are instrumented or harvested. Dormancy from harvested coverage follows the same rules as from instrumented.

Policies treat harvested coverage as coverage. A row rule is *unknown* only when a row is neither instrumented nor harvested. The edge coverage rule counts both, unless the policy sets `"levels": ["instrumented"]`.

### Summarized application observations

```python
from glineage.sdk import AsyncSender, ReadSummary

sender = AsyncSender("https://glineage.example", token)
reads = ReadSummary(sender, producer="https://example.org/pricing-api",
                    job={"namespace": "pricing", "name": "pricing-api"}, period_seconds=3600)
reads.read("postgres://crm-db:5432", "crm.public.customer", columns=("id", "segment"), rows=1)
```

`ReadSummary` counts reads in memory by dataset and period. When a period ends, it sends one RUNNING event for the application's long-running run. Each dataset read in the period is an input, with `glineage_share` giving the period and the read count, and `inputStatistics` giving the rows, when the application passes them. A long-running run already gives one delivery for each marked period, so the period counts once. The helper sends through `AsyncSender`, so a full queue or an unreachable service drops the summary and counts the drop, and never blocks or raises into the application. `close()` sends the open period, ending at the time of the call.

### The warehouse harvester

The Snowflake harvester reads one period with a single query. It joins `ACCESS_HISTORY` to `QUERY_HISTORY` on the query ID, for the role, query tag and warehouse, and expands `DIRECT_OBJECTS_ACCESSED` into objects and columns.

- **Objects.** It keeps tables, views, materialized views and external tables, and drops the rest. Namespaces and names follow OpenLineage's dataset naming for Snowflake, so they match what Snowflake-aware OpenLineage integrations send.
- **Access.** The guide's setup script creates a service user with key-pair authentication, and a role with the `SNOWFLAKE.GOVERNANCE_VIEWER` database role and usage on an extra-small warehouse.
- **Credentials.** The harvester's credentials stay in its own configuration and environment. GLineage never receives them.
- **Tests.** Tests run against recorded access-history rows in CI. A live test runs when a Snowflake account's credentials are configured, and is skipped otherwise.

### The test harvester

The `file` harvester reads a JSON Lines access log, one read per line: a query ID, a time, a user, an optional role and tag, and the objects read with their columns. It declares the log final up to a time the log's last line states. It passes the same kit tests as the warehouse harvester, and lets the end-to-end check and the guide's first example run without a warehouse.

### Screens and commands

| Where | What M16 adds |
| --- | --- |
| Report | **Harvested** in the coverage table. An edge's coverage names the harvested scope, as it names an instrumented one. |
| An observation | Its period and read count, such as "10,000 reads between 10:00 and 11:00" |
| Consumer register | A harvested consumer's row says *harvested*, with the columns it read |
| Operations | Each monitor's coverage level, beside its freshness |
| CLI | `glineage harvest run --config FILE` runs a harvester. `glineage harvest check --config FILE --period START` reads one period and prints the events it would send, without sending them. Report summaries gain `harvested`. |

## Storage, projection and replay

- **No migration.** A scope's level is part of its registration document, and an observation's read count part of its `glineage_share` facet. Reports compute coverage when they are issued. Nothing existing needs a rebuild, and a rebuild reproduces harvested observations as it does any other.
- **The harvester's state** is a small file it keeps itself: its cursor, and the periods it has reported as gaps. Losing the file costs only a re-read, because a re-read sends identical events, which return their first receipts.
- **Reports issued before the upgrade** are stored documents, so they keep their three coverage counts. Readers treat a missing `harvested` count as zero.

## Interfaces

- **Registry.** `register_scope` takes an optional `coverageLevel`, `instrumented` or `harvested`.
- **Reports.** Coverage counts and fractions gain `harvested`. A row's coverage level can be `harvested`. OpenAPI gives `harvested` as optional, because reports issued before M16 lack it.
- **Policies.** In Policy-1, the edge coverage rule gains an optional `levels`. Policy-1 isn't yet published, so it changes before `0.3.0` publishes it.
- **Facets.** Schema 0-3-0 adds `readCount`, an integer of at least 1, to `glineage_share`. Ingest accepts 0-1-0, 0-2-0 and 0-3-0. The SDK writes 0-2-0 unless a facet needs a 0-3-0 field, so clients keep working against `0.2.x` services.
- **Conformance.** Case schema 2 adds `harvested` to coverage counts. Cases under schema 1 still run.
- **CLI and SDK.** `glineage harvest`, and `ReadSummary` with a `read_count` on the share facet builder. The Snowflake connector is the `snowflake` extra, so `pip install "glineage[snowflake]"` installs it.
- **Specification.** CV-1's last sentence names the harvester kit. CV-3 adds the harvested endpoint level.

## Work plan

Each step ends with its tests passing against PostgreSQL 16.14.

| Step | Work | Tests | Done when |
| --- | --- | --- | --- |
| 1 · Harvested coverage | The scope's `coverageLevel`, CV-2's choice, harvested counts and endpoint levels, low coverage, policy rules, OpenAPI, case schema 2 and the specification's CV-1 and CV-3 | A later harvested checkpoint beats an earlier instrumented one, and an instrumented one wins a tie. Harvested dormancy. A silent harvested scope. A gap. Endpoint levels. Policies with harvested rows, and with `levels`. Reports issued before the upgrade read the same. Every case under schema 1 still passes. | A report classifies harvested coverage as CV-2 and CV-3 say. |
| 2 · The read count | Facet schema 0-3-0, ingest accepting it, observations showing it, and the share facet builder's `read_count` | Validation of 0-3-0. 0-1-0 and 0-2-0 still accepted. An event mixing versions. The read count in an observation's evidence. The SDK writing 0-2-0 without a read count. | An observation carries its period and read count. |
| 3 · Harvester kit | `glineage.harvest`'s base class, periods, the state file, sending with receipts, heartbeats, checkpoints, gaps and repairs, and `glineage harvest run` and `check` | Against a test service and a scripted platform: a re-read changes nothing, a checkpoint follows every receipt, nothing is checkpointed before it's final, a failure and a lost period each become a gap, a later read repairs it, a conflict becomes a gap, restarts with and without the state file, and a stop that leaves edges silent and never dormant. No credential reaches an event, a log or the ledger. | A harvester built on the kit meets CV-1's rules for a delegated monitor. |
| 4 · Test harvester and kit tests | The `file` harvester, the shared kit tests, and a conformance case under schema 2 | The kit tests against the `file` harvester. The case's expected report: a harvested consumer, its columns and its coverage. | The kit tests run against any harvester. |
| 5 · Warehouse harvester | The Snowflake harvester, its query, consumer naming, objects and columns, default wait, setup script and recorded fixtures | The kit tests on recorded rows. Views, renamed and dropped objects, queries with no tag, role or user to name them, and reads of the history itself. The live test, when credentials are set. | AC-38 passes on recorded history, and on the live warehouse when one is configured. |
| 6 · Application summaries | `ReadSummary` | AC-39. Periods ending during a burst. A full queue. A closed sender. `close()` mid-period. Reads from many threads. | 10,000 reads in an hour give one observation and one delivery, with the count. |
| 7 · Screens and interfaces | Harvested coverage on the report, edge and register pages, read counts on observations, levels on the operations screen, CLI output, the pilot auth example's harvester principal, and long-ledger timings | Journeys by keyboard alone, with axe on each new state. Every exchange checked against OpenAPI. CLI output tests. The 28-day ledger with harvested consumers. | A reader sees which consumers are harvested, and how complete that evidence is. |
| 8 · Guide and end-to-end check | `tools/check_m16.py`; a `docs/m16-harvesters.md` guide; pointers in the README, the getting-started guide and the M6 pilot guide; CI; and progress in the Phase 3 plan | `check_m16` runs AC-38 with the `file` harvester and with the warehouse harvester's recorded history, AC-39 with the SDK, and AC-33's harvested consumer in the browser, the API and the export. It then checks every exchange against OpenAPI. | The exit passes in CI, and the guide shows how to run a harvester with least privilege. |

Steps 1 and 2 come first, and don't depend on each other. Step 3 follows step 1, and step 4 runs beside it. Step 5 follows steps 3 and 4. Step 6 follows step 2. Step 7 follows steps 1 to 6, and step 8 comes last.

**Progress, 23 December 2026.**

- **Step 1 is done.** A scope's `coverageLevel` is `instrumented`, the default, or `harvested`. [coverage.py](../src/glineage/coverage.py) makes CV-2's choice between them, and a report's coverage counts harvested edges apart from instrumented ones. CV-3 classifies an endpoint whose only live monitors are harvesters as harvested. The `edge_coverage` rule gains `levels`, in [Policy-1.json](../src/glineage/schemas/Policy-1.json) and OpenAPI. [case-v2.schema.json](../conformance/case-v2.schema.json) is case schema 2, published beside schema 1. The specification's CV-1 and CV-3 now say what a harvested scope attests.
- **Choices made in the build of step 1.**
    - **A report issued before M16 has no harvested count, and reads as having none.** Policies, the CLI and the browser all read it so, and its policy results don't change. A test checks reports issued before the upgrade against the contract.
    - On a tie of horizon and level, the scope with the greater ID wins, so every rebuild makes the same choice.
    - The CLI's coverage line names harvested edges only when a report counts some.
- **Step 2 is done.** [GLineageFacets-0-3-0.json](../src/glineage/schemas/GLineageFacets-0-3-0.json) adds `readCount` to `glineage_share`. Ingest accepts `0-1-0`, `0-2-0` and `0-3-0`, in one event if need be, and the service serves each schema. An observation and a report row carry the count. The SDK's `share_facet` takes `read_count`, and writes `0-2-0` without it.
- **Choices made in the build of step 2.**
    - **A read count is a whole number of at least 1, and needs `0-3-0`.** A `0-2-0` facet with one is refused, so a count can't hide under a schema that doesn't define it.
    - **OpenAPI's ObservationAssessment documents `reportedPeriods` and `rowCount`** beside `readCount`. Observations already carried both, undocumented.
- **Step 3 is done.** [kit.py](../src/glineage/harvest/kit.py) holds the configuration, the state file, periods, consumer naming, the events, and the harvester's poll, with its checkpoints, gaps and repairs. [harvest/cli.py](../src/glineage/harvest/cli.py) adds `glineage harvest run` and `glineage harvest check`.
- **Choices made in the build of step 3.**
    - **An event's time is its period's start**, so a period read again gives the same events, which ingest accepts as the same.
    - **A period in a gap is never checkpointed.** A later complete read sends its events, checkpoints the period, then repairs the gap. Checkpointing it first would make that read's events late deliveries, which CV-1 says invalidate coverage until each is repaired.
    - **A gap's reason depends only on its code**, so sending a gap again sends the same command. The codes are `history_unreadable`, `history_unavailable`, `history_changed` and `events_refused`. Lost and changed history can't be repaired by reading again.
    - **`run` checks the platform's grants before it reads.** A missing grant or edition would fail every period, so it stops the harvester before any period becomes a gap.
    - A poll reads at most a set number of periods, so a harvester that starts far back catches up over several polls.
- **Step 4 is done.** [file.py](../src/glineage/harvest/file.py) is the `file` harvester, which reads JSON Lines. [test_m16_harvesters.py](../tests/test_m16_harvesters.py) runs the same tests against each harvester, and [harvested-consumer.case.json](../conformance/harvested-consumer.case.json) is the first case under schema 2.
- **Step 5 is done.** [snowflake.py](../src/glineage/harvest/snowflake.py) is the Snowflake harvester, installed with `pip install "glineage[snowflake]"`. [snowflake-setup.sql](../examples/harvest/snowflake-setup.sql) creates its role, user and warehouse, and [snowflake-access-history.json](../conformance/snowflake-access-history.json) holds the recorded rows that the shared tests and [test_m16_snowflake.py](../tests/test_m16_snowflake.py) read. The live test runs when `GLINEAGE_SNOWFLAKE_CONFIG` is set. It hasn't been run, as no account is configured.
- **Choices made in the build of step 5.**
    - **`SNOWFLAKE.GOVERNANCE_VIEWER` is the only grant on the history.** It covers `ACCESS_HISTORY` and `QUERY_HISTORY`, so the setup script grants no `IMPORTED PRIVILEGES` on the whole `SNOWFLAKE` database.
    - **Object domains are compared in any case**, because Snowflake writes `Table` and `VIEW` alike. Dynamic and Iceberg tables count as tables, beside the kinds the plan named. Stages and functions are left out.
    - **`excludeDatabases` defaults to `SNOWFLAKE`**, so the harvester's reads of the history, and anyone's, aren't reported as consumers. Setting it replaces the default.
    - **`queryTagKey` names a consumer by one key of a JSON query tag**, as dbt and other tools write. A JSON tag without the key names nothing, and the next identity in the order is tried.
    - **History older than 364 days is a gap at once**, a day inside the views' 365, so a read never starts in history that is being removed.
    - **The connector is 5.4.0, and key-pair sign-in its only method.** The passphrase comes from an environment variable that the configuration names, so no secret is in the file.
- **Step 6 is done.** [sdk.py](../src/glineage/sdk.py) adds `ReadSummary`, and [test_m16_read_summary.py](../tests/test_m16_read_summary.py) runs AC-39 against the service.
- **Choices made in the build of step 6.**
    - **A summary's event time is its period's start**, as a harvester's is, so a period sent twice is one event.
    - **`inputStatistics` gives rows only when every read in the period gave them**, so a partial count is never read as the whole. An observation measures them as an interval volume, as M10 does for long-running runs.
    - **A period holds at most 500 datasets**, and reads of more are counted as dropped, so a runaway application can't grow its memory without limit.
    - Each summary is a RUNNING event of the application's long-running run. `close()` sends the open period and doesn't complete the run.
    - A clock that steps back counts its reads in the period after the latest one sent, never in one already sent.
- **Step 7 is done.** The report, edge, register and operations pages show harvested coverage, its scope, read counts and each monitor's level. `GET /api/v1/operator/status` gives each scope's `level`. [harvest.spec.ts](../ui/e2e/harvest.spec.ts) and a new [registers.spec.ts](../ui/e2e/registers.spec.ts) journey run them by keyboard alone, with axe on each. [test_m16_harvest_cli.py](../tests/test_m16_harvest_cli.py) covers `glineage harvest`'s output. The pilot's auth example gains a harvester principal, and `tools/long_ledger.py --harvested N` times harvested consumers.
- **Choices made in the build of step 7.**
    - **The operator status's `level` is required**, so a client can tell a harvester from an instrumented monitor without reading the scope.
    - **The harvested consumer joins the registers scenario**, as a finance dashboard over the CRM database under an agreement that pins the contract's 2.1.0, so AC-33's journey opens all four kinds of consumer on one dataset.
    - **The pilot's harvester has a source of its own**, `pilot-harvest`, and a token issuer subject, `pilot-harvester`. A source's runs keep each of its scopes live, so on Airflow's source, Airflow's runs would keep a stopped harvester's scope live.
    - **The long ledger's harvested consumers end in a busy hour** of 100,000 reads, which one poll sends alone, and its time is a budget check.
    - The source distribution includes the conformance suite's `.jsonl` files, as it does the `.json` and `.yaml` ones.
    - **Registers and impact analysis read only the five fields of each observation that they use**: its time, volume, transit paths, column evidence and origin datasets. The 150 harvested edges took the busiest provider's export past the report budget, at 2,099 ms, and fetching and decoding whole observations was most of it. Now it takes 1,682 ms, and every other register read is faster too. A test in [test_m14_consumers.py](../tests/test_m14_consumers.py) reads each register and an impact analysis with every field as well, and expects the same documents.
    - **The long ledger's harvested scope has the guide's heartbeat of 18,000 s.** A report reads back over the longest heartbeat of any scope as well as its lookback. So the 7 days first written made every preview in the environment read a week more, and the busiest one took 5,675 ms at p95. The guide now says to keep a heartbeat close to its minimum.
- **Step 8 is done.** [check_m16](../tools/check_m16.py) runs AC-38 with `glineage harvest run` and the `file` harvester, and with the Snowflake harvester on its recorded rows. It runs AC-39 with `ReadSummary` over HTTP, and AC-33's harvested consumer in the browser, the CLI and the exports, then checks every exchange against OpenAPI. It passes locally in under a minute, as do `check_m1` to `check_m4`, `check_m7` to `check_m10` and `check_m12` to `check_m15`. CI runs it after `check_m15` in both jobs. It hasn't yet run against the image, which only the compatibility job does, nor has `check_marquez`. The [M16 guide](m16-harvesters.md) covers running a harvester, Snowflake's least privilege, application summaries and facet schema `0-3-0`. The README, the getting-started guide, the M6 pilot guide and the M15 guide point to it.
- **Choices made in the build of step 8.**
    - **`check_m16` shows a stopped harvester's silence with a preview as at a later time**, rather than by waiting. The Snowflake harvester's minimum heartbeat is 4.5 hours, so the check can't wait for one to lapse.
- **On the 28-day ledger**, with 50 harvested dashboards, as the [M16 guide's timings](m16-harvesters.md#timings) list:
    - The harvester sent the dashboards' 301,300 reads as 33,600 events in 283 s. The busy hour of 100,000 reads took 0.5 s, within the 15-minute poll.
    - A rebuild took 680 s, within the proposed 30 minutes.
    - An issued report took 958 ms at p95. Every register read and impact analysis meets the report budget, the slowest at 1,682 ms, and every page meets the proposed 2 s at p95 and 4 s on a first open.
    - **A preview of the busiest environment misses the report budget**, at 3,554 ms at p95, against 1,597 ms on M15's ledger. A preview reads every observation in its environment from the last 7 days, and the dashboards add 25,200, one for each dataset and hour. On 23 December 2026 the product owner accepted this for M16. A preview that read each edge over its own horizon would change the report rule, which [design choice 17](#design-choices) rules out, so it goes to Phase 4.

## Acceptance

| Criterion | What M16 closes |
| --- | --- |
| AC-33 · Open the consumer register for a dataset that is read directly, through a confirmed transit path, through an inferred path, and by a harvested warehouse consumer. Export the register. | The harvested consumer, which closes the rest of AC-33 |
| AC-38 · Harvest access history in which a dashboard reads two columns of a pinned dataset. Re-read the same window, then stop the harvester. | All of it, on recorded history in CI, and on a live warehouse when one is configured |
| AC-39 · An application reads a dataset 10,000 times in an hour, through the SDK helper. | All of it |

**Quality gates.**
- All existing tests pass, along with the new M16 tests.
- `check_m1` to `check_m4`, `check_m7` to `check_m10`, `check_m12` to `check_m16` and `check_marquez` pass, and CI is green on the merge to main.
- On the 28-day ledger, with 50 harvested consumers reporting hourly, a report meets the 2,000 ms budget at p95 and a rebuild meets the proposed 30 minutes. The harvester sends a busy hour, of 100,000 recorded reads, within its 15-minute poll.
- Every new section meets WCAG 2.2 AA under axe, using a keyboard alone.
- Reports issued before the upgrade don't change.
- No query text or warehouse credential appears in an event, a log, a response or the ledger.

## Design choices

These choices come from this plan, not from the Phase 3 plan. The product owner confirmed them on 23 December 2026.

1. **A harvester is a client of the API, outside the service.** It uses ordinary ingest and coverage commands, so the service gains no warehouse code, and warehouse credentials never reach it. A harvester for another platform can be written in any language.
2. **The scope says that coverage is harvested.** Scopes can't change once registered, so a report's coverage level can't change after the fact. A source's registration can change, so it would be the wrong place.
3. **The latest proof wins, and instrumented wins a tie.** This is CV-2's rule. A harvested checkpoint that reaches later than an instrumented one says more about the report end, even though harvested evidence is coarser.
4. **Harvested coverage counts as coverage, and is shown apart.** Both kinds meet CV-2's rule, so both count in low coverage and in policies' row rules. A policy that needs instrumented evidence can say so with `levels`. Coverage counts always show the split.
5. **Endpoints can be harvested too.** CV-3 classifies endpoints as instrumented when any active scope is live. Calling a harvested-only endpoint instrumented would overstate its evidence, so step 1 amends CV-3.
6. **One observation per consumer, dataset and period, not one per query.** A dashboard that refreshes every minute would otherwise send 1,440 observations a day for each table, which would swell the ledger and say nothing more. A period matches how the SDK helper summarizes reads, and how a long-running run's deliveries count. Run IDs derive from the source, the consumer and the period, so a re-read still changes nothing.
7. **A period is checkpointed only once it is final and every event for it has a receipt.** Final means the warehouse's stated maximum latency, plus a margin, has passed. This is CV-1's rule for a delegated monitor. The cost is that harvested coverage trails the present by several hours, which reports show as pending.
8. **A period that can't be read, or whose history changed, becomes a gap.** A gap never supports dormancy, and a later complete read repairs it. So a harvester that fails, stops or loses history can only make coverage less certain.
9. **Every read is reported, pipelines' own included.** The scope claims every counterparty, so leaving out a pipeline that emits OpenLineage would let its checkpoint vouch for reads it never sent. The extra observations do no harm: cadence drifts only on late deliveries, and harvested observations carry no rows. The guide maps pipelines' service users to their pipelines' endpoints.
10. **Consumers are named by query tag, role or user, in an order the configuration sets.** Tags name tools best, and roles and users are always there. Job mapping rules resolve the names, as they resolve job names now, and discovery groups the unmapped ones.
11. **Readers are recorded against the objects they named.** A view is often the interface a provider offers, and agreements select what consumers read. The base tables behind a view are the provider's concern. Columns read go into input schema facets, which M8, M12 and M14 already read.
12. **No query text leaves the warehouse.** Query text can hold literal values, including personal data. The objects, columns, consumer and period identify the reads, and the warehouse's own history holds the rest.
13. **The read count is a new field, in facet schema 0-3-0.** No standard OpenLineage facet counts reads. `inputStatistics.rowCount` counts rows, which an application may also report. The Phase 3 plan names a standard statistics facet, but none can hold the count. The SDK writes 0-2-0 unless it needs 0-3-0.
14. **The SDK helper fails open, in memory.** An application's reads matter more than its lineage. Summaries lost when the process stops aren't retried from disk, and the next period's summary still arrives.
15. **A harvester keeps its own small state file.** Re-sends are idempotent, so the state only saves re-reading. The service needs no API for harvesters to read their progress.
16. **The test harvester reads JSON Lines, and ships in the package.** It passes the same kit tests, as `GLINEAGE-TEST` does for contracts. Unlike that adapter, it is useful beyond tests: for a first trial, and for platforms that can export an access log.
17. **No rule change.** Reports keep rule version `phase2-draft-2`. Harvested scopes and 0-3-0 facets can't exist before the upgrade, so nothing issued before it would come out differently.
18. **A new conformance case schema, not a changed one.** Case schema 1 is published and can't change. Schema 2 adds the harvested count, and both stay valid.
19. **The warehouse connector is an optional extra.** The core install, used by the CLI and pipelines, gains no warehouse driver.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Harvested evidence is late and coarse | Findings look more certain than the evidence allows | Only final periods are checkpointed. Coverage shows harvested apart from instrumented, and pending after the last checkpoint. |
| History arrives later than the warehouse's stated maximum | A checkpoint vouches for a period that later gains reads | A re-read conflicts, and the period becomes a gap. Only a re-read finds late history, so the guide says how to choose the margin, and how to re-read recent periods. |
| Reading history needs broad grants | A harvester's credential becomes a target | The setup script grants one read-only database role and an extra-small warehouse. The credential stays with the harvester. |
| Query text holds personal data | GLineage stores what it should not | No query text is sent, and a test checks that none is. |
| Harvested and instrumented evidence overlap | The same movement appears twice | It is the same edge, with observations from two sources. Cadence and volume checks aren't misled, as design choice 9 explains. |
| Many unmapped principals | Discovery and reports fill with provisional endpoints | Consumer names carry prefixes that discovery can split by. The guide suggests naming tools with query tags. |
| No live warehouse in CI | The live behaviour is untested | Recorded history in CI. The live test runs wherever credentials are configured, and its result is recorded here. |
| Reading history costs warehouse credits | Teams switch the harvester off | One query per period, on an extra-small warehouse. The guide gives the cost of a poll. |
| Dashboards served from a cache leave no access history | A consumer looks quieter than it is | Step 5 checks how each warehouse records cached results, and the guide states what isn't recorded. |

## References

- [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#m16--warehouse-harvester-and-application-observations), and AC-33, AC-38 and AC-39 in its [acceptance criteria](../GLineage%20Phase%203%20Plan.md#acceptance-criteria)
- [Product specification](../GLineage%20Product%20Specification.md), CV-1 to CV-3
- [M8 plan](m8-schema-drift-attributes-plan.md) on column evidence, [M12 plan](m12-discovery-onboarding-plan.md) on discovery, and [M14 plan](m14-registers-impact-plan.md) on the registers
- Snowflake: [ACCESS_HISTORY](https://docs.snowflake.com/en/sql-reference/account-usage/access_history), [access history](https://docs.snowflake.com/en/user-guide/access-history), [QUERY_HISTORY](https://docs.snowflake.com/en/sql-reference/account-usage/query_history), [Account Usage latency and retention](https://docs.snowflake.com/en/sql-reference/account-usage) and [SNOWFLAKE database roles](https://docs.snowflake.com/en/sql-reference/snowflake-db-roles)
- Databricks: [lineage system tables](https://docs.databricks.com/aws/en/admin/system-tables/lineage) and [data lineage](https://docs.databricks.com/aws/en/data-governance/unity-catalog/data-lineage)
- BigQuery: [INFORMATION_SCHEMA.JOBS](https://docs.cloud.google.com/bigquery/docs/information-schema-jobs) and [BigQueryAuditMetadata](https://docs.cloud.google.com/bigquery/docs/reference/auditlogs/rest/Shared.Types/BigQueryAuditMetadata)
- OpenLineage: [input statistics facet](https://openlineage.io/docs/spec/facets/dataset-facets/input-dataset-facets/input_statistics), the [facet schemas](https://github.com/OpenLineage/OpenLineage/tree/main/spec/facets) and [dataset naming](https://openlineage.io/docs/spec/naming)
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/)
