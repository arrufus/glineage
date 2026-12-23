# M16 harvesters and application summaries · Consumers found in a warehouse's access history, and reads counted by period

From M16, GLineage learns of consumers that send no OpenLineage events of their own:

- **Harvesters.** A harvester reads a platform's own record of who read what, such as Snowflake's access history. It sends what each period shows to GLineage as ordinary run events, one for each consumer, then attests the period. A dashboard that queries the warehouse becomes a consumer of the tables it read, with the columns it read, and its edge's coverage is *harvested*.
- **Application summaries.** `ReadSummary`, in the Python SDK, counts an application's reads in memory and sends each period's counts as one event. 10,000 reads in an hour become one observation that says so.

A harvested consumer is checked as any other: against its agreement, its permitted attributes and its cadence. Harvested coverage supports dormancy and *verified absent*, as instrumented coverage does. The [M16 plan](m16-harvesters-plan.md) records the design and its decisions. The [M4 guide](m4-coverage.md) covers coverage, heartbeats, gaps and repairs.

## Run the end-to-end check

The check needs what [the M10 check](m10-browser-interface.md#run-the-end-to-end-check) needs: Docker, Node 26.14.0 and the interface built. Start the disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
npm --prefix ui ci
npm --prefix ui run build
(cd ui && npx playwright install chromium)
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m16.py
```

Add `--pause` to wait for **Enter** before each scene when you show the check to someone. `GLINEAGE_TEST_IMAGE` runs it against an image, as for the M10 check. Five scenes follow:

1. **AC-38, the file harvester.** `glineage harvest run --once` reads an access log of the last few hours. In it, a finance dashboard reads `ID` and `SEGMENT` of the customer table, which its agreement permits, then `EMAIL`, which it doesn't. The agreement pins the table's contract. The dashboard appears as a consumer with the columns it read. Its edge's coverage is harvested, and the report finds `EMAIL` out of scope. Reading the same window again, with the harvester's state file gone, changes nothing. A provisional preview as at a time after the stopped harvester's heartbeat lapses shows the edge *silent*, and its agreement not dormant.
2. **AC-38, the Snowflake harvester**, on the recorded rows of its access-history query, moved to the hours just before Snowflake's latency. It finds the same consumer, columns and finding.
3. **AC-39.** Ten threads read a dataset 10,000 times through `ReadSummary` and `AsyncSender`, over HTTP. The service holds one observation, *10,000 reads* for the period, with the 10,000 rows they gave as the period's volume, and the consumer register counts one delivery.
4. **AC-33's harvested consumer.** On the registers' service, a file harvester found the dashboard reading the CRM customer table. The dataset page lists it beside the direct, transit and inferred consumers, with its agreement, the contract version the agreement pins, the columns it read and its coverage. The CSV and JSON exports say the same, and so does the CLI. The report counts the harvested edge, its edge page names the scope and each hour's reads, and the operations page gives the monitor's level.
5. **The contract.** Every API exchange the pages made matches OpenAPI.

Every browser test moves by keyboard alone, runs axe's WCAG 2.2 AA rules on each new state, and fails on a breach of the Content Security Policy.

## How a harvester works

A harvester is a [delegated monitor](../GLineage%20Product%20Specification.md): it runs as its own process, under a principal of its own, and the service never holds the platform's credentials. For each period, by default an hour, it does the following:

1. **Waits for the period's history to be final.** A platform states how long its history may lag. Snowflake states up to 180 minutes for access history, and the harvester adds a margin of 15 minutes.
2. **Reads the period once.** Each successful query gives its ID, its time, the identities that ran it, and the tables and views it named, with their columns.
3. **Sends one COMPLETE run event for each consumer.** Each dataset read is an input, with a schema facet listing the columns read, and a `glineage_share` facet with the period and the number of distinct queries that read it. The event's time is the period's start, and its run ID derives from the period and the consumer.
4. **Checkpoints the period**, once every event has a durable receipt.
5. **Sends a heartbeat** on every poll, so the scope stays live while the harvester runs.

Because run IDs, event times and command IDs all derive from the period, reading a period again sends the same requests, and the service returns their first receipts. Losing the state file costs only a re-read.

**What becomes a gap.** A period it can't attest becomes a gap with a code, and the coverage it would have given waits until a repair:

| Code | When | Repaired |
| --- | --- | --- |
| `history_unreadable` | The period's history couldn't be read for the configured `failureSeconds`, an hour by default. Until then, the harvester tries again on each poll. | When a later read succeeds: the harvester sends the events, checkpoints the period, then repairs the gap |
| `events_refused` | GLineage refused an event for the period, for longer than `failureSeconds` | As above |
| `history_unavailable` | The platform no longer holds the period, such as Snowflake's history older than 365 days | Never |
| `history_changed` | A read of the period gave events that differ from those already sent, so reads arrived after the stated latency | Never |

A harvester that stops sends no more heartbeats. Once the scope's heartbeat lapses, its edges are *silent*. They can't be dormant, because coverage stops being verified: a stopped harvester produces a gap in evidence, never a finding of inactivity.

## Register a harvester

A harvester needs four registrations and a principal. The [registry guide](m2-agreements-reports.md) shows how to send each file.

- **A source** for the harvester, whose job scopes cover the harvester's job namespace, and whose `inputSchemaShowsColumnsRead` is true, because the schema facet lists the columns read:

  ```json
  {"sourceId": "warehouse-harvest", "environment": "production",
   "jobScopes": [{"namespace": "harvest://acme-analytics", "name": "*"}], "inputSchemaShowsColumnsRead": true}
  ```

- **A monitoring scope** for the warehouse endpoint's reads, with `coverageLevel` set to `harvested`. A harvester sees every query, so its scope takes `allCounterparties`. A scope's level can't change once registered.

  ```json
  {"scopeId": "warehouse-reads", "sourceId": "warehouse-harvest", "endpointId": "store://warehouse",
   "direction": "outbound", "dataset": {"namespace": "snowflake://acme-analytics", "name": "*"},
   "allCounterparties": true, "effectiveFrom": "2026-11-23T00:00:00Z", "heartbeatSeconds": 18000,
   "coverageLevel": "harvested"}
  ```

  The heartbeat must exceed the platform's latency, the margin, a period and a poll interval together, or a live harvester's checkpoints will seem stale. `glineage harvest run` prints the minimum when it starts. For Snowflake with the defaults it is 16,200 s, four and a half hours. Keep it close to the minimum: a report reads its environment's observations back over the longest heartbeat of any scope, as well as its lookback, so a heartbeat of days makes every preview in the environment read days more.

- **Job mappings** from the consumer names the harvester gives, such as `tag:finance-dashboard`, to endpoints. A consumer with no mapping appears as a provisional endpoint, as any unmapped job does, and [discovery](m12-discovery-onboarding.md) suggests an endpoint for it.
- **Dataset mappings** for the platform's dataset namespace, such as `snowflake://acme-analytics`, if not already registered.
- **A principal** with `ingest:write` and `coverage:write` on the harvester's source. The [pilot auth example](../examples/pilot-auth.example.json) has one.

**Consumer names.** A harvester names a query's consumer by the first of its query tag, its role and its user that it has, such as `tag:finance-dashboard`, `role:ANALYST` or `user:LOOKER_SVC`. A query with none of them is `unidentified`. The configuration's `consumer` setting changes the order, or leaves identities out. A tool that sets a query tag, as most BI tools and dbt can, names itself most precisely.

## Configure and run

A harvester's configuration is a JSON file. Relative paths start from the file's folder.

```json
{
  "kind": "snowflake",
  "scopeId": "warehouse-reads",
  "namespace": "harvest://acme-analytics",
  "start": "2026-11-23T00:00:00Z",
  "state": "snowflake-state.json",
  "platform": {
    "account": "ACME-ANALYTICS",
    "user": "GLINEAGE_HARVESTER",
    "role": "GLINEAGE_HARVESTER",
    "warehouse": "GLINEAGE_XS",
    "privateKeyFile": "harvester.p8",
    "privateKeyPassphraseEnv": "GLINEAGE_SNOWFLAKE_KEY_PASSPHRASE"
  }
}
```

| Setting | Default | Meaning |
| --- | --- | --- |
| `kind` | | `snowflake`, or `file` for the test harvester |
| `scopeId` | | The harvested scope it attests |
| `namespace` | | The job namespace its consumers' jobs are in |
| `start` | | The first period's start. Periods are aligned to UTC multiples of the period. |
| `state` | | Its state file: the cursor and open gaps |
| `periodSeconds` | 3600 | A period, which must divide a day |
| `pollSeconds` | 900 | How often it polls |
| `marginSeconds` | The platform's | Added to the platform's latency. Snowflake's is 900, the file harvester's 0. |
| `failureSeconds` | 3600 | How long a period may fail before it becomes a gap |
| `maxPeriodsPerPoll` | 24 | How many periods one poll reads, when catching up |
| `maxEventBytes` | 1 MiB | An event's limit. A period with more datasets is split across runs. |
| `consumer` | `["tag", "role", "user"]` | Which identities name a consumer, in order |
| `producer` | The kit's | The events' producer URI |

Check a period before sending anything. `check` prints the events one period would give, one per line, and sends nothing:

```sh
glineage harvest check --config snowflake-harvester.json --period 2026-11-23T08:00:00Z
```

Then run it as a long-lived process under the harvester's token:

```sh
GLINEAGE_TOKEN="$(cat harvester.token)" glineage --url https://glineage.example harvest run --config snowflake-harvester.json
```

`--once` polls once and exits, for a scheduler such as cron: 0 when the poll succeeded, 1 when the service was unavailable, which coverage waits out. The harvester logs each poll to standard output. Neither logs nor events carry a credential or query text.

The [example configurations](../examples/harvest/) include a file harvester over the conformance access log, which runs without a warehouse.

## Snowflake

The Snowflake harvester reads `SNOWFLAKE.ACCOUNT_USAGE.ACCESS_HISTORY`, with each query's role and query tag from `QUERY_HISTORY`, in one query per period on an extra-small warehouse. Install its driver with the `snowflake` extra:

```sh
pip install "glineage[snowflake]"
```

**Least privilege.** [snowflake-setup.sql](../examples/harvest/snowflake-setup.sql) sets an account up, run once as `ACCOUNTADMIN`. It creates the following:

- A role with only the `SNOWFLAKE.GOVERNANCE_VIEWER` database role, which reads both views, and usage on one warehouse
- An extra-small warehouse that suspends after a minute and stops any statement after 15 minutes
- A service user with no password, who signs in only with a key pair

Make the key pair where the harvester runs, and keep the private key readable by the harvester alone. Its passphrase goes in the environment variable `privateKeyPassphraseEnv` names, never in a file. The script's comments give the `openssl` commands. The harvester's own queries carry the tag `glineage-harvester`, so the account's audit can tell them apart.

**What it reads.**

- **Objects.** Tables, views, materialized views, external, dynamic and Iceberg tables. `objectDomains` narrows the list. Stages, streams, functions and the rest aren't datasets GLineage governs, so they are left out. Reads in the `SNOWFLAKE` database are left out by default, and `excludeDatabases` replaces that list.
- **Names.** Datasets follow OpenLineage's Snowflake naming: namespace `snowflake://` with the account in lower case, such as `snowflake://acme-analytics`, and the fully qualified name Snowflake records, such as `CRM.PUBLIC.CUSTOMER`. `namespace` sets another. Snowflake-aware OpenLineage integrations name the same datasets the same way.
- **Views.** A read through a view records the view, which is what the consumer named. Access history records the base tables separately, and the harvester doesn't count them as the consumer's reads.
- **Renamed and dropped objects.** Access history keeps the name an object had when the query ran. A renamed table's earlier reads stay under its old name, and a dropped table's under its last.
- **Query tags.** A plain tag names the consumer. When a tool writes a JSON tag, `queryTagKey` names the key whose value names the consumer. A JSON tag without the key falls back to the role, then the user.
- **What Snowflake doesn't record.** Access history needs Enterprise edition or higher. It records only successful queries, and not every kind of statement. Failed queries, and reads of Account Usage views, aren't in it. A consumer that only ever fails to read a table isn't one.

The harvester checks it can read access history when it starts, and stops with a message naming the edition and the grant if it can't.

**Latency.** Snowflake states that access history may lag by up to 180 minutes, and calls it an approximate maximum. With the margin, a period is read 3 hours and 15 minutes after it ends, so harvested coverage trails the present by about four and a half hours. A report through the present shows a harvested edge complete through the last attested period, and the rest of its window pending. A query that arrives later than Snowflake states makes its period's history differ, which the harvester records as a `history_changed` gap.

**The live test.** `tests/test_m16_snowflake.py` runs against a real account when `GLINEAGE_SNOWFLAKE_CONFIG` names a harvester configuration, and is skipped otherwise. It reads the latest final hour and checks the events it would send. It sends nothing.

## Application summaries

An application that reads a dataset often can count its reads rather than send an event for each:

```python
from glineage.sdk import AsyncSender, ReadSummary

sender = AsyncSender("https://glineage.example", token)
reads = ReadSummary(sender, producer="https://example.org/pricing-api",
                    job={"namespace": "pricing", "name": "pricing-api"}, period_seconds=3600)
reads.read("postgres://crm-db:5432", "crm.public.customer", columns=("id", "segment"), rows=1)
...
reads.close()
sender.close()
```

`ReadSummary` counts reads in memory by dataset and period. When a period ends, a background thread sends one RUNNING event for the application's long-running run, whose job type is `SERVICE`. Each dataset read in the period is an input, with `glineage_share` giving the period and the read count, the schema facet giving the columns read, and `inputStatistics` giving the rows, when every read in the period gave them. A long-running run gives one delivery for each marked period, so the period counts once. `close()` sends the open period, ending at the time of the call.

`read()` takes a lock and counts, so it is cheap from any number of threads, and never waits on the network. A full queue, a closed sender or an unreachable service drops that period's summary. `dropped` counts the summaries dropped, `dropped_reads` the reads in them, and `failures` each drop's code, such as `queue_full`. A period holds at most `max_datasets` datasets, 500 by default, and a read of one more is dropped as `too_many_datasets`.

The application's source needs `inputSchemaShowsColumnsRead` for the columns to count as the columns read.

## The read count and facet schema 0-3-0

Facet schema [`0-3-0`](https://arrufus.github.io/glineage/spec/facets/0-3-0/GLineageFacets.json) adds one field to `glineage_share`: `readCount`, a whole number of at least 1, saying how many reads a summary of its period counts. Ingest accepts `0-1-0`, `0-2-0` and `0-3-0`, in one event if need be. The SDK's `share_facet` writes `0-2-0` unless it is given `read_count`, so a client keeps working against a `0.2.x` service until it sends a count. An observation carries the count as `readCount`, beside its reported period. The rows that `inputStatistics` gives are the observation's `volumeMeasurement`, measured over the period.

## In the browser

| Page | What M16 adds |
| --- | --- |
| Report | **Harvested** in the coverage table. A report issued before M16 has no harvested count, and shows 0. *Low edge coverage* counts instrumented and harvested edges. |
| An edge | The coverage's **Scope**, harvested or instrumented. Each observation's **Reads**, such as *2 reads between 08:00 and 09:00*. |
| Dataset and endpoint pages | A harvested consumer's coverage reads *harvested*, with the columns it read |
| **Operations** | Each monitor's **Level**, beside its status and latest signal |

## From the CLI

```sh
glineage harvest check --config FILE --period START
glineage harvest run --config FILE [--once]
```

A report's summary gains *harvested* in its edge and endpoint lines when the report counts any.

## Policies

Policy-1's `edge_coverage` rule counts instrumented and harvested edges by default. Its optional `levels`, such as `["instrumented"]`, names the levels that count. The row rules treat a harvested row as covered, so a row is *unknown* only when its coverage is neither instrumented nor harvested.

## Upgrade

M16 needs no migration and no rebuild. A scope's level is part of its registration, and an observation's read count part of its share facet, so a rebuild reproduces both. Reports issued before the upgrade keep their three coverage counts, and readers treat a missing harvested count as zero. Conformance case schema 2 adds the harvested count, and cases under schema 1 still run.

Before a pilot's producers send facet schema `0-3-0`, or case schema 2 is used outside the repository, publish them, as [Part 10 of the M6 pilot guide](m6-pilot-readiness.md#part-10--publish-the-facet-schemas) describes.

## Timings

`tools/long_ledger.py --hours 672 --skip-catch-up --reads 5 --browser 20 --registers 20 --harvested 50` builds the pilot profile's 28 days with 50 harvested dashboards. Before projection, `--harvested` registers a harvested scope over the busiest environment's provider, with a heartbeat of 18,000 s, and 50 dashboards that each read three of its datasets once to three times an hour. It runs the harvester kit over every hour of the ledger, so the rebuild, the reports and the registers all carry harvested consumers. The last hour is a busy one, of 100,000 recorded reads, which `--busy-reads` changes, and its poll is timed on its own. The tool holds it to the harvester's poll interval of 15 minutes, and exits 1 if it misses.

On 23 December 2026, on 390,551 ledger entries, the harvester and the rebuild took:

| Timing | Result | Budget |
| --- | ---: | ---: |
| Harvesting the 28 days: 301,300 reads by 50 dashboards, sent as 33,600 events | 283 s | |
| The busy hour: 100,000 reads, sent as 50 events | 0.5 s | 15 minutes |
| A rebuild of every entry | 680 s | 30 minutes, proposed |

In the busiest environment, 150 of the report's 210 edges are harvested. The dashboards have no agreements, so each of their rows lists every observation from the last 7 days, and the report lists 25,290 observations in 21 MB. Reports took:

| Read | p50 | p95 |
| --- | ---: | ---: |
| An issued report of the busiest environment | 937 ms | 958 ms |
| A preview of the busiest environment | 3,125 ms | 3,554 ms |
| A preview of the transit environment, which has no harvested edges | 416 ms | 490 ms |

**A preview of the busiest environment misses the report budget of 2,000 ms.** On [M15's ledger](m15-policy-checks.md#timings), with the same traffic and no harvested consumers, it took 1,597 ms. A preview reads every observation in its environment from the last 7 days, as the [M11 plan](m11-pilot-validation-release-plan.md) describes, and the dashboards add 25,200 of them, one for each dataset and hour. Each is read, checked and listed, so the cost grows with them. An agreement with an hourly cadence would shorten what each row lists, but not what the preview reads. An issued report is read as stored, so it, and the pages that open it, meet their budgets. With a heartbeat of 7 days rather than 18,000 s, the same preview took 5,675 ms, because it then read a week more. This is a known limit of M16. A preview that reads each edge over its own horizon would change the report rule, so it waits for Phase 4.

The busiest provider's registers carry the 150 harvested edges too:

| Read | Rows | p50 | p95 |
| --- | ---: | ---: | ---: |
| Who reads the busiest edge's dataset | 18 | 137 ms | 166 ms |
| What the busiest provider provides, its first page | 100 | 1,006 ms | 1,170 ms |
| What the busiest consumer consumes | 61 | 805 ms | 850 ms |
| The provider's register as CSV | 211 | 1,568 ms | 1,682 ms |
| The consumer's register as JSON | 61 | 791 ms | 857 ms |
| The impact of a contract change, or of an attribute change | 18 | 97 ms at most | 126 ms at most |
| The transfer register, read or exported | 2 | 90 ms at most | 119 ms at most |

Every register read meets the report budget. Before registers read only the fields of each observation that they use, the provider's export took 2,099 ms at p95 on a ledger of the same profile, and missed it.

The pages took:

| Page | p95 | First open |
| --- | ---: | ---: |
| The busiest environment's report | 1,125 ms | 1,097 ms |
| Its busiest edge | 1,119 ms | 1,004 ms |
| Its graph | 1,164 ms | 1,477 ms |
| A dataset page | 165 ms | 225 ms |
| The busiest consumer's endpoint page | 1,030 ms | 864 ms |
| Impact | 159 ms | 144 ms |
| External transfers | 126 ms | 100 ms |

Loading the interface took 79 to 137 ms before each first open. Every page meets the proposed 2 s at p95 and 4 s on a first open.

## What later milestones add

- **Gateway harvesters**, which read an API gateway's or a file-transfer server's logs, can follow on the same kit.
- **More warehouses.** The kit's platform class takes a period's reads and says how far its history is final, so a harvester for another warehouse is a class of its own.
