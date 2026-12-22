# M14 · Consumer register, impact analysis and external transfers · Plan

**Status** Complete. On 22 December 2026 the product owner made [Phase 3 decision 9](#decisions) and confirmed the sixteen [design choices](#design-choices). All eight steps are done, every read and page meets its budget on the 28-day ledger, and CI passed on the merge to main · 22 December 2026

M14 lets people ask the questions they bring to lineage. A provider asks who reads a dataset or an attribute, and what a new contract version would break. A consumer asks what they depend on, and on what terms. A governance reviewer lists what leaves the enterprise, and under what authority. Each answer lists edges, the registry's terms for them and the evidence behind them. Where the evidence can't settle a question, the answer is *unknown*. The [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#m14--consumer-register-impact-analysis-and-external-transfers) defines the milestone, and its exit is:

> A provider asks who reads an attribute and what a new contract version would break. The browser, the CLI and the API each list every consumer with its agreement, contract version, evidence and coverage. A reviewer lists every external transfer with its authority.

M14 builds on [M7](m7-contract-registry-plan.md)'s parsed contracts, [M8](m8-schema-drift-attributes-plan.md)'s column evidence and schema comparison, and [M9](m9-classification-adoption-plan.md)'s classification and adoption view. It also uses [M12](m12-discovery-onboarding-plan.md)'s measures of observed cadence and volume, and [M13](m13-stewardship-browser-plan.md)'s current findings. Code links point at the lines as they stand at commit `d4697d7`.

## Decisions

The product owner made Phase 3 decision 9, which governs M14, on 22 December 2026.

| Decision | Choice | Why |
| --- | --- | --- |
| Who may export registers (Phase 3 decision 9) | A separate grant, `register:export`. Reading a register needs only `graph:read`. | Operators can then decide who takes a copy of the graph as a file before Phase 5's read controls arrive. The grant doesn't stop a reader paging through the same data in the API ([design choice 13](#design-choices)). |

The Phase 3 plan sets short task sessions after M12 and after M14. Neither has run, because [decision 10](../GLineage%20Phase%203%20Plan.md#decisions-needed) on task sessions is open. Steps 1 to 5 don't depend on them. If the session after M12 runs before step 6, its findings shape the screens.

## Where M14 starts

| Input | State at `d4697d7` |
| --- | --- |
| Graph reads | Endpoints, edges and observations filter only by environment ([query.py:108](../src/glineage/query.py#L108)). The neighbourhood read lists one endpoint's confirmed edges, without their terms ([query.py:323](../src/glineage/query.py#L323)). Answering "who consumes this?" means reading every edge. |
| Indexes | Observations are indexed by event time and, for confirmed ones, by edge ([0002](../src/glineage/migrations/0002_ingest_projection.sql#L94), [0006](../src/glineage/migrations/0006_review_fixes.sql#L53)). Nothing indexes an observation's provider, consumer or dataset, so M13's checks had to look edges up by key to stay within budget. A rebuild copies every index into its staged tables ([projection.py:339](../src/glineage/projection.py#L339)). |
| Report rows | A row carries an edge's agreement, findings, coverage, classification, attribute checks and inferred observations, at a report end ([reconciliation.py:301](../src/glineage/reconciliation.py#L301)). Inferred edges with no row are listed apart, as candidates ([reconciliation.py:484](../src/glineage/reconciliation.py#L484)). A report covers one environment and one window. |
| Contract adoption | For one contract, the consumers whose agreements pin a version at a time, with their status and movement ([adoption.py:125](../src/glineage/adoption.py#L125)). It lists only consumers with an agreement that cites the contract. |
| Column evidence | Each observation records the attributes its column lineage shows were read. Without lineage, a source's input schema can count as the columns read ([attribute_checks.py:23](../src/glineage/attribute_checks.py#L23)). Names compare as written, and a name covers the names beneath it. |
| Contract versions | Each registered version is parsed into datasets and properties, with path, physical type, required and classification ([base.py:58](../src/glineage/contract_adapters/base.py#L58)). Schema checks compare a version with an observed schema ([schema_checks.py:74](../src/glineage/schema_checks.py#L74)). Under a version range, data conforms if it matches any covered version ([schema_checks.py:175](../src/glineage/schema_checks.py#L175)). Nothing compares two versions. |
| Observed measures | M12's drafts measure an edge's cadence as the median gap between deliveries, its volume as the range of delivery measurements, and its attributes from column evidence ([drafts.py:81](../src/glineage/drafts.py#L81)). |
| Transit | An observation that passed through transit endpoints records its path ([transit.py:301](../src/glineage/transit.py#L301)). Correlated hand-offs give confirmed observations from the origin's provider to the final consumer. Uncorrelated ones give inferred observations. |
| Boundary endpoints | A boundary endpoint carries a direction and a counterparty's name and type ([models.py:113](../src/glineage/models.py#L113)). An agreement can cite a legal document as a contract reference that has no registered versions ([contract_join.py:75](../src/glineage/contract_join.py#L75)). Nothing lists external transfers. The reference workload, the quickstart's sample and the interface scenario have no boundary endpoint. |
| Current findings | M13's check effects name each edge's findings in the newest issued report that holds it ([checks.py:357](../src/glineage/checks.py#L357)). |
| Grants | Thirteen permissions ([auth.py:14](../src/glineage/auth.py#L14)), none for exports. The quickstart has no reviewer ([quickstart.py:43](../src/glineage/quickstart.py#L43)). |
| Interface | Screens for reports, the graph, agreements, awaiting, contracts and adoption, classification, issuing, operations, discovery and diagnostics ([routes.tsx:38](../ui/src/routes.tsx#L38)). No dataset or endpoint page. |

## Scope

**In M14**

- Edge and observation reads filtered by provider, consumer, dataset and contract, and the indexes they need
- A consumer register for a dataset, an endpoint as provider or as consumer, or a contract
- Impact analysis of a set of attributes, or of the change between two registered contract versions
- An external transfer register
- CSV and JSON exports of the two registers, under their own grant
- Four browser screens: a dataset page, an endpoint page, the impact view and the transfer register
- A CLI command for each read and export
- A boundary fixture, a quickstart reviewer, OpenAPI, CLI and interface tests, timings on the 28-day ledger, an end-to-end check, `tools/check_m14.py`, and a guide

**Not in M14**

- **Harvested consumers.** M16 builds the harvested coverage level and the warehouse harvester. The registers show each edge's coverage level, so harvested consumers appear when M16 adds them. AC-33's harvested consumer closes in M16.
- **Following a consumer's own outputs.** Impact follows the dataset itself, including through transit, but not the datasets a consumer writes from it ([design choice 6](#design-choices)).
- **Search.** People reach the pages from findings, edges, agreements, contracts and the graph, or by entering a dataset's namespace and name, or an endpoint ID. There is no free-text search, glossary or asset documentation.
- **Exports of impact analysis.** The API returns impact as JSON. Only the two registers export as files.
- **Read auditing.** An export isn't recorded. Read auditing is Phase 5's.
- **Policy rules.** M15 reads the registers in its rules.

## How it works

Every read in M14 is taken at one checkpoint, which the response names, and at a time `at`, which defaults to now. Agreement status, coverage and classification are as at `at`. Measures come from a period, `since` to `at`, which defaults to the seven days before `at`, the report lookback ([design choice 3](#design-choices)). Each list pages at 100 items, as the other reads do, and gives its full count.

### Filtered reads

`GET /api/v1/edges` and `GET /api/v1/observations` gain filters, which combine with the environment and with each other:

- `providerId` and `consumerId`, each after aliases
- `namespace` and `name`, a dataset
- `contractProviderId`, `contractType` and `contractId`: the edges from the contract's provider whose dataset any registered version describes, or an agreement's mapping for the contract names

A page's cursor carries its filters, so a cursor can't continue a different query. The CLI's `glineage graph edges` and `graph observations` gain the same filters.

### The consumer register

`GET /api/v1/consumers` takes one subject:

- a dataset, by `namespace` and `name`, with an optional `providerId`
- an endpoint, by `endpointId`, with `role` set to `provider` or `consumer`
- a contract, by `providerId`, `type` and `id`, as the adoption read takes it

So one read answers "who consumes this?", "what do I provide, and to whom?" and "what do I depend on, and on what terms?". Each row is one edge: a provider, a consumer and a dataset ([design choice 2](#design-choices)). The rows are the subject's confirmed edges, and the edges that an agreement active at `at` names, as a report's declared edges are found. Each row holds:

- **The edge**, with each endpoint's type, environment and party.
- **The agreement.** The revision that decides the edge at `at`, with its status, purpose, validity and origin, or none. An edge without one lists the proposals that await it.
- **Contract pins.** Each contract reference on that revision, with its version or range, and its status as the adoption view gives it: current, superseded, unregistered or a range. A reference with no registered versions is shown as cited by reference, with its location and digest.
- **Movement.** The first and last confirmed observation in retained history. For the period, the number of observations and deliveries, the observed cadence as the median gap, and the volume as the range of delivery measurements, each with the count it rests on ([design choice 3](#design-choices)).
- **Attributes read.** The attributes the period's column evidence shows, each with its last read and its basis: column lineage or input schema. The row says how many observations had no column evidence, and whether lineage omitted the dataset or was incomplete.
- **Classification and coverage.** The dataset's classification as reports resolve it, and the edge's coverage level at `at`, as a report row computes it.
- **Evidence.** Every row is confirmed. A row reached through transit names the transit endpoints its paths passed through. Inferred edges are listed apart, under `inferred`, each with its observation count, last observation and reasons ([design choice 4](#design-choices)).

### Impact analysis

`GET /api/v1/impact` takes a provider and one change:

- **Attributes.** A dataset, by `namespace` and `name`, and one or more `attribute` names. Each named attribute counts as changed.
- **A contract change.** A contract, by `type` and `id`, with `fromVersion` and `toVersion`, both registered. The change is the difference between the two versions' parsed properties, for each contract dataset ([design choice 8](#design-choices)):
    - **Breaking:** properties that `toVersion` drops, and properties whose physical type changes, compared as schema checks compare types.
    - **Listed only:** properties it adds, properties that become required, and changed classifications. These affect no consumer.

The consumers are the provider's edges for the dataset, or for each dataset the contract describes, including those reached through confirmed transit. For each one, the impact view shows:

- **Whether it reads an affected attribute** ([design choice 7](#design-choices)):
    - *affected*, when column evidence in the period shows it read one, with each affected attribute and its last read
    - *unaffected*, when every confirmed observation in the period has column evidence that can show every attribute read, and none shows an affected one
    - *unknown* otherwise, with the reason: no observations in the period, no column evidence, lineage that omits the dataset, lineage that is incomplete, or, for a contract change, a read name that matches no property of `fromVersion`

  Names compare as M8's attribute checks compare them, in both directions: a consumer that reads `address` reads `address.city`, and one that reads `address.city` is affected when `address` is dropped ([design choice 9](#design-choices)).
- **Whether its agreement permits each affected attribute:** permitted, not permitted, permitted because the agreement lists no attributes, or no agreement.
- **Whether its contract pin admits `toVersion`:** a literal pin that names it, a range that covers it, a pin that doesn't admit it, or no pin to this contract ([design choice 10](#design-choices)). For a change of attributes, this part is left out.

Inferred consumers are listed apart, each *unknown*, as reports show inferred paths apart. Counts of affected, unaffected and unknown consumers head the response.

A provider can register `toVersion` before releasing it and see who it would break. Registering it changes no finding for a literal pin, and a range pin conforms while the data matches any covered version. It can change the dataset's classification, because M9 reads the newest version that describes a dataset. The guide says so.

### The external transfer register

`GET /api/v1/transfers` lists every confirmed edge whose provider or consumer is a boundary endpoint, across environments, with an optional `direction` filter. Each row holds:

- **Direction and counterparty**, from the boundary endpoint, and the internal endpoint on the other side
- **The dataset and its classification**
- **The authority.** The revision that decides the edge at `at`, with its status and purpose, and each contract reference it cites: a registered contract with its versions, or a document cited by reference, such as a data sharing agreement, with its location and digest ([design choice 12](#design-choices))
- **Movement.** The last confirmed observation, and the period's deliveries and volume, as in the consumer register
- **The primary finding**, from the newest issued report that holds the edge, named with its report ID and report end, as M13's effects name them ([design choice 5](#design-choices)). An edge in no issued report says so.

Outbound rows come first. Then the most sensitive classification, then rows with no active agreement, then the most recent movement ([design choice 11](#design-choices)). So an outbound flow of the most sensitive data, with no agreement, heads the list.

### Exports

`GET /api/v1/exports/consumers` and `GET /api/v1/exports/transfers` take the same parameters as the registers, and `format`, `csv` or `json`. They need `register:export` ([design choice 13](#design-choices)).

- **Whole, up to a limit.** An export holds the whole register, up to 10,000 rows. A larger one is refused with `422`, and the message asks for a narrower subject.
- **Stamped.** The JSON export is the register's document, unpaged, with the checkpoint, `at`, `since`, the subject, the service version and the time it was made. Each CSV row carries the checkpoint, `at` and `since` beside its fields, so the stamp survives any tool that reads the file. The transfer register's rows name the report their finding came from.
- **Safe to open.** Registry and event text can start with `=`, `+`, `-` or `@`, which a spreadsheet would run as a formula. The CSV writer prefixes such a cell with `'`.
- **Named.** The file is named for the register, its subject and its checkpoint.

### Screens and commands

| Screen | What it shows | Reached from |
| --- | --- | --- |
| Dataset page | The consumer register for one dataset, its classification and the contracts that describe it, with **Check a change** | A report row or edge, an agreement's selectors, the contract adoption view, the classification page, and a form for a dataset's namespace and name. **Datasets** in the navigation opens the form. |
| Endpoint page | The endpoint's record: type, environment, party, and a boundary endpoint's direction and counterparty. Then two registers, **Provides** and **Consumes**. | Any edge or agreement that names it, the graph, and a form for an endpoint ID |
| Impact view | The change, the counts, and each consumer's reads, permission and pin | **Check a change** on a dataset page, and the contract adoption view, which offers each registered version against the newest |
| External transfers | The transfer register, with a direction filter | **Transfers** in the navigation |

Each screen needs `graph:read`. **Export CSV** and **Export JSON** appear only with `register:export`. They fetch the file with the session's token and save it, as M13's command files are saved. Tables follow the M10 pattern, with a keyboard alone.

The CLI gains `glineage consumers`, `glineage impact` and `glineage transfers`, with the same subjects as flags. `--export csv` or `--export json`, with `--output FILE`, writes an export ([design choice 15](#design-choices)).

## Storage, projection and replay

- **One migration, of indexes only.** `0014` adds three indexes on `graph_observation`: by provider and edge, by consumer and edge, and by dataset and edge ([design choice 14](#design-choices)). It changes no table and needs no rebuild. On the 28-day ledger, step 1 times the migration, catch-up and a rebuild, which now maintains three more indexes, against the pilot's 30-minute rebuild target.
- **No new ledger kind.** Every M14 route reads, and an export records nothing.
- **Rule version.** No rule changes, so reports keep `phase2-draft-2` ([design choice 16](#design-choices)).
- **Replay.** The registers read the projection and the registry tables at a checkpoint, so a rebuild gives the same registers.

## Interfaces

- **Reads.** Under `graph:read`:
    - the filters on `GET /api/v1/edges` and `GET /api/v1/observations`
    - `GET /api/v1/consumers`, `GET /api/v1/impact` and `GET /api/v1/transfers`

  Each takes `at`, `since` and `minCheckpoint`, and a list read takes `cursor`. A subject that names nothing the graph or registry holds gets `404`, and a malformed or ambiguous subject gets `422`.
- **Exports.** `GET /api/v1/exports/consumers` and `GET /api/v1/exports/transfers`, under `register:export`.
- **Grants.** `register:export` joins the permissions.
- **OpenAPI.** It gains the filters, the three reads, the two exports and their schemas, and the interface tests check every exchange against it.
- **CLI.** `consumers`, `impact` and `transfers`, with `--export`, and the filters on `graph edges` and `graph observations`.
- **Quickstart.** A `reviewer` local principal, with `graph:read` and `register:export`.
- **Fixtures.** A boundary case for the conformance suite and the interface scenario:
    - an outbound gateway to an external counterparty, which receives a classified dataset with no agreement
    - an outbound flow under an agreement that cites a data sharing agreement by reference
    - an inbound landing zone from a vendor

  The interface scenario also gains a consumer with column evidence that reads a dropped attribute, one whose evidence doesn't, and one with no column evidence, for AC-34.
- **Long ledger.** `--registers N` registers two versions of a contract for the busiest dataset and adds boundary flows in the last hour. It then times N reads of the consumer register for the busiest dataset and endpoint, impact between the two versions, the transfer register, and an export of each register.

## Work plan

Each step ends with its tests passing against PostgreSQL 16.14.

| Step | Work | Tests | Done when |
| --- | --- | --- | --- |
| 1 · Filtered reads | The filters, the cursor that carries them, and migration `0014` | Each filter alone and combined, after aliases. A cursor refused under other filters. The contract filter through derived identities and through an agreement's mapping. The migration, catch-up and a rebuild timed on the 28-day ledger. | Edges and observations can be read by provider, consumer, dataset and contract. |
| 2 · Consumer register | `GET /api/v1/consumers` and `glineage consumers` | Each subject. Agreement status at `at`, including lapsed and proposed. Pin statuses. First and last movement against the period's measures. Attributes by basis, and observations without evidence. Coverage and classification equal the report row's for the same edge and time. Transit rows name their transit endpoints. Inferred edges listed apart. Declared edges with no movement. Timed on the 28-day ledger. | The three questions have one answer, from the API and the CLI. |
| 3 · Impact analysis | `GET /api/v1/impact` and `glineage impact` | AC-34's three consumers. Dropped, retyped, added and newly required properties, and changed classifications. Names in both directions. Each reason for *unknown*. Each pin outcome. Inferred consumers stay *unknown*. Timed on the 28-day ledger. | A provider sees who a change would break, and how certain that is. |
| 4 · Transfer register | `GET /api/v1/transfers`, `glineage transfers` and the boundary fixture | AC-35's order. Both directions. Authority by registered contract and by reference. Findings from the newest issued report, and an edge in none. Timed on the 28-day ledger. | A reviewer lists every external transfer with its authority. |
| 5 · Exports | The two export routes, the grant, the CSV writer and `--export` | The JSON export equals the register's pages joined. The CSV has one row per register row, with its stamp. Formula cells are prefixed. The row limit. The grant is refused to readers. | Each register leaves the service as a stamped file, under its own grant. |
| 6 · Screens | The dataset page, the endpoint page, the impact view and the transfer register, with their links and export buttons | Journeys by keyboard alone, with axe on every new screen and state. Every exchange checked against OpenAPI. Export buttons only with the grant. Downloaded files equal the API's exports. No screen sets HTML from data. Pages timed on the 28-day ledger. | The four screens answer the questions in the browser. |
| 7 · Interfaces | OpenAPI, CLI output, the quickstart's reviewer, the fixtures and the long-ledger timings | The OpenAPI test, CLI output tests and the conformance runner's register tests | The interfaces are documented and tested. |
| 8 · Guide and end-to-end check | `tools/check_m14.py`; a `docs/m14-registers-impact.md` guide; pointers in the getting-started guide and the README; CI; and progress in the Phase 3 plan | `check_m14` runs AC-33, apart from the harvested consumer, AC-34 and AC-35, against the installed package and against the image. It compares the browser, the API, the CLI and the exports row by row. | `check_m14` and the earlier checks pass, and CI is green. |

Step 1 comes first, because the registers read through its indexes. Steps 2, 3 and 4 can then run together, though impact and the transfer register reuse step 2's rows. Step 5 follows steps 2 and 4. Step 6 follows steps 2 to 5. Steps 7 and 8 come last.

**Progress, 22 December 2026.**

- **Step 1 is done.** [query.py](../src/glineage/query.py) filters edges and observations by provider, consumer, dataset and contract, after aliases, and the cursor carries the filters. The contract filter reads the datasets that a registered version describes, through [contract_join.py](../src/glineage/contract_join.py). Migration [0014](../src/glineage/migrations/0014_register_indexes.sql) adds the three indexes.
- **The indexes on the 28-day ledger.** The ledger held 356,175 entries and 177,408 observations.
    - A rebuild took 636 s, within the proposed 30 minutes. Without the three indexes it took 618 s, so they add about 3%. M13's runs on the same ledger, before the indexes, rebuilt in 624 to 718 s.
    - Creating the indexes, as the migration does, took 0.8 s.
    - Live catch-up of the whole ledger took 737 s. On a second ledger of the same profile, with the indexes dropped, it took 742 s, so the indexes' cost to catch-up is too small to measure.
    - Catch-up slows as the ledger grows, with or without the indexes. Each 5,000 entries took about 8.5 s at the start and about 11 s at the end. M11 timed only a week of catch-up, which was flat at 7 to 8.4 s. At the pilot's rate of about 530 entries an hour, the slowdown leaves projection far ahead of traffic.
- **Choices made in the build of step 1.**
    - **Each index leads with its subject, then the observation's strength, then its edge.** So a register reads its confirmed edges and its inferred edges each in edge order, without visiting the other's observations.
    - A register reads its subject's edges one at a time from the index, skipping each edge's other observations, so a busy edge costs no more than a quiet one.
    - A cursor without filters keeps the form that earlier releases issued, so their cursors still work.
- **Step 2 is done.** [registers.py](../src/glineage/registers.py) serves `GET /api/v1/consumers`, and `glineage consumers` prints the same rows.
- **Choices made in the build of step 2.**
    - **The revision that decides an edge** is the one active at `at`, else the one that lapsed last, else the next one scheduled. A proposal that awaits activation decides nothing, and the row lists it as awaiting.
    - **A reference to a contract with no registered versions has the status `by_reference`**, with its location and digest. So a data sharing agreement shows as a pin, as design choice 12 describes.
    - **Inferred edges come with the first page only**, so paging through the confirmed rows doesn't repeat them.
- **Step 3 is done.** [impact.py](../src/glineage/impact.py) serves `GET /api/v1/impact` for a change to attributes or between two contract versions, and `glineage impact` prints it.
- **Choices made in the build of step 3.** Permission and pins come from the agreement active at `at`. A consumer whose agreement has lapsed shows `no_agreement` and `no_pin`, because a lapsed agreement permits nothing.
- **Step 4 is done.** `GET /api/v1/transfers` and `glineage transfers --direction` list every flow through a boundary endpoint. [boundary-transfers.case.json](../conformance/boundary-transfers.case.json) is the boundary fixture. It has an outbound gateway taking a classified dataset with no agreement, and an outbound flow under a data sharing agreement cited by reference. It also has an inbound feed from a vendor.
- **Choices made in the build of step 4.** Rows that tie on direction, sensitivity and authority come newest movement first, then in edge order.
- **Step 5 is done.** [exports.py](../src/glineage/exports.py) serves both exports under `register:export`, and `--export csv|json` with `--output` writes them from the CLI.
- **Choices made in the build of step 5.**
    - **The formula prefix also covers a cell that starts with a tab or a carriage return**, as OWASP's guidance on CSV injection lists, as well as `=`, `+`, `-` and `@`.
    - **The consumer CSV gives inferred edges rows too**, with evidence `inferred`, after the register's rows. The JSON export keeps them apart, as the register does.
    - **A register over the limit is refused with `422 export_too_large`**, and no file is made. The message asks for a narrower subject, or for the register a page at a time.
    - Coverage takes two CSV columns, its level and its reason code. Lists in a cell are joined with `; `.
    - An export takes no cursor, and the CLI refuses `--cursor` with `--export`.
    - A file name keeps letters, digits, `.`, `_` and `-`, and replaces each run of anything else with `_`. Its subject is cut at 120 characters.
- **Step 6 is done.** [registers.tsx](../ui/src/screens/registers.tsx) holds the dataset page, the endpoint page, the impact view and the transfer register. Report edges, agreements, classifications, contract adoption and the graph link to them. [registers.spec.ts](../ui/e2e/registers.spec.ts) runs AC-33, apart from the harvested consumer, AC-34 and AC-35 by keyboard alone, with axe on each page and state. It checks each saved file against the API's export.
- **Choices made in the build of step 6.**
    - **Each page sets its own mark** once it has shown its documents: `glineage:dataset-shown`, `glineage:impact-shown`, `glineage:transfers-shown`, and on the endpoint page `glineage:provides-shown` and `glineage:consumes-shown`. The endpoint page counts as open once both registers show.
    - The browser tests run on a service of their own, seeded by `seed_registers` in [interface_scenario.py](../tools/interface_scenario.py). Its boundary endpoints and contract would otherwise change what the other suites read.
    - An agreement's datasets link to their dataset pages, unless a selector's name contains `*`.
    - The contract adoption view offers each registered version against the newest, as a link to the impact view.
- **Step 7 is done.** OpenAPI documents the registers, impact, the exports and the new filters. The interface tests check every exchange against it. The quickstart gains a `reviewer`, and the pilot's auth example a register reviewer, each with `graph:read` and `register:export`. [test_m14_conformance.py](../tests/test_m14_conformance.py) replays the boundary case, issues its report and reads the transfer register. `tools/long_ledger.py --registers N` times the registers, impact and exports, and the new pages too with `--browser`.
- **Choices made in the build of step 7.**
    - Case format 1 can't express a register read. So the boundary case ends with a preview, as the other cases do. Its runner issues the report and reads the transfer register.
    - The browser fixture's 2.2.0 drops `email` and retypes `customer_id`, so `check_m14` runs AC-34 as it is written. The relays read `customer_id` by its physical name, as an event names a column. So the retype affects the analytics store through transit, and the drop affects billing directly.
- **Step 8 is done.** [check_m14](../tools/check_m14.py) runs the browser scenes for AC-33, AC-34 and AC-35 and the links into the pages. It then compares the CLI with the API row by row, for two reads of the consumer register, two impact analyses and the transfer register. It also compares the CLI's CSV and JSON exports with the API's, and checks that a reader without the grant is refused an export. It passes locally, as do `check_m1` to `check_m4`, `check_m7` to `check_m10`, `check_m12` and `check_m13`. CI runs it after `check_m13`, against the installed package and against the quickstart image. On the merge to main, CI passed, with `check_m14` in both jobs, each checking 62 API exchanges against OpenAPI. The [M14 guide](m14-registers-impact.md) covers each read, and the README and the getting-started guide point to it.
- **The registers on the 28-day ledger.** Every read meets the report budget of 2,000 ms at p95, and every new page meets the proposed 2 s at p95 and 4 s on a first open, as the [M14 guide's timings](m14-registers-impact.md#timings) list.
    - The slowest read was the busiest consumer's register, at 1,014 ms for 61 edges. The busiest provider's took 904 ms.
    - The largest export was the busiest provider's register as CSV, at 1,077 ms on the second ledger. Its consumer's register as JSON took 991 ms there.
    - Impact and the transfer register took at most 38 ms, because the profile's datasets have few consumers and it has two boundary endpoints.
    - The slowest page was the busiest consumer's endpoint page, at 981 ms at p95 and 985 ms on a first open, about the time of its register's read.
    - The first run timed only exports of 2 rows, so `--registers` now exports the busiest provider's and consumer's registers too.

## Acceptance

| Criterion | What M14 closes |
| --- | --- |
| AC-33 · Open the consumer register for a dataset that is read directly, through a confirmed transit path, through an inferred path, and by a harvested warehouse consumer. Export the register. | All of it but the harvested consumer, which needs M16's harvester. M16's check adds it. |
| AC-34 · Register version 2 of a dataset's contract, which drops one attribute and retypes another. Run impact analysis. | All of it |
| AC-35 · Open the external transfer register. | All of it |

**Quality gates.**
- All existing tests pass, along with the new M14 tests.
- `check_m1` to `check_m4`, `check_m7` to `check_m10`, `check_m12` to `check_m14` and `check_marquez` pass, and CI is green on the merge to main.
- On the 28-day ledger, each register, impact and export read meets the report budget of 2,000 ms at p95. Each new page meets the page-load budget of 2 s at p95, or 4 s on a first open. A rebuild stays within 30 minutes.
- Every new screen meets WCAG 2.2 AA under axe, using a keyboard alone.
- Reports issued before the upgrade don't change.

## Design choices

These choices come from this plan, not from the Phase 3 plan. The product owner confirmed them on 22 December 2026.

1. **Registers read the projection at a checkpoint and a time, not an issued report.** A report covers one environment and one window, and only the edges with recent movement. A register answers for any subject, across environments, and includes edges an agreement names that haven't moved. A provider asking who reads a dataset needs today's answer, not the last report's.
2. **A register row is an edge.** A consumer that reads three of a provider's datasets has three rows, because each may have its own agreement, pin and evidence. The endpoint page groups its rows by the other endpoint.
3. **Measures come from a period, and the first and last movement from all retained history.** Measuring every observation an edge ever had would grow with the ledger, and old evidence would outweigh recent change. The period defaults to the report lookback of seven days. Cadence and volume use M12's measures, but they are shown however few deliveries they rest on, with their counts. Decision 5's minimum of five governs drafting a term, not showing evidence.
4. **Inferred consumers are listed apart, never as consumers.** An inferred observation means a hand-off could have reached the consumer, not that it did. Reports list inferred edges apart for the same reason. A consumer reached through correlated transit is confirmed, and its row names the transit endpoints.
5. **The transfer register's findings come from the newest issued report that holds each edge.** This follows M13's design choice 5. An issued report is a fixed record that an export can name. Computing findings for every boundary edge would be a preview, and a register isn't a report.
6. **Impact follows the dataset, through transit, but not a consumer's own outputs.** A consumer that reads `crm.customers` and writes `billing.invoices` may pass a dropped attribute on. Following it would need column lineage across every transformation, which most events don't carry, so most downstream consumers would be *unknown*, and impact would become a lineage graph walk, which catalogues already do. A data owner can open the impact of the derived dataset next.
7. **A consumer is *unaffected* only when its evidence could have shown a read.** Every confirmed observation in the period must carry column evidence that doesn't omit the dataset and isn't incomplete. One observation that shows an affected read is enough for *affected*, as one out-of-scope attribute is enough for M8's finding. Anything else is *unknown*, with its reason, as the Phase 3 plan requires.
8. **A contract change compares two registered versions' parsed properties.** Dropped properties and changed physical types break readers. Added properties, newly required properties and changed classifications are listed, but break no reader. Types compare as schema checks compare them, so `int4` and `integer` are the same type. Both versions must be registered, so the comparison uses what the adapter parsed, not the raw documents.
9. **Attribute names compare as M8's attribute checks compare them, in both directions.** M8 lets a permitted name cover the names beneath it. A read of a structure reads its parts, and a read of a part is broken when its structure is dropped. A contract property's path compares as its names joined with `.`, leaving out the `[]` of array items. OpenLineage doesn't define how column lineage names nested fields, so a read name that matches no property of `fromVersion` makes the consumer *unknown*, never *unaffected*.
10. **Impact reads each pin against `toVersion`.** A literal pin admits only the version it names, and a range admits the versions it covers, as reports read pins. So a provider sees which consumers must amend their agreements before the new version is useful to them.
11. **The transfer register puts outbound flows first, then the most sensitive, then those with no active agreement.** Outbound flows are what a record of processing must account for. Sensitivity comes next, as reports rank rows. A flow with no active agreement then comes before one with authority.
12. **A legal document is a contract reference with no registered versions.** The concept definition says an agreement can cite an external document, such as a data sharing agreement, as a custom contract. Agreements already carry a reference's type, ID, location and digest, so M14 adds no record kind for legal documents. The register shows such a reference as cited by reference.
13. **Exports are separate routes under their own grant, whole up to 10,000 rows.** A file that holds a whole register is a different act from reading a page, and decision 9 gives operators control of it. The grant can't stop a reader with `graph:read` from paging through the same data, and the guide says so. The row limit keeps one export within the report budget's order of time. CSV rows carry their stamp, and formula cells are prefixed, because the files go into spreadsheets.
14. **Three indexes, not a new projection table.** An edge table kept by the projector would make the registers cheaper, but every projection change would have to keep it right, and the upgrade would need a rebuild. Indexes need no rebuild and can't disagree with the observations. Step 1 times their cost to ingest and to a rebuild.
15. **Two new navigation items, and the CLI's names follow the questions.** **Datasets** opens a form for a namespace and name, and **Transfers** opens the register. Endpoint pages and impact are reached by links, so the navigation doesn't grow into a catalogue. `glineage consumers`, `glineage impact` and `glineage transfers` name what they return. `register` already names a write in `source register` and `contract register`.
16. **No rule change.** M14 adds reads, not findings, so reports keep rule version `phase2-draft-2`.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Registers drift into a catalogue | GLineage is seen as another catalogue, the risk the concept definition names | No search, glossary or documentation. Pages are reached from findings, edges, agreements and contracts, or by an exact name. Catalogue export follows in Phase 4. |
| *Unaffected* is read as a promise | A provider releases a change that breaks a consumer whose evidence was partial | *Unaffected* needs complete column evidence for every observation in the period ([design choice 7](#design-choices)). Each *unknown* says why. The guide says that impact covers only consumers GLineage has observed or that an agreement names. |
| Column lineage names nested fields differently from contract paths | A read of a nested attribute goes unmatched | A read name that matches no property of `fromVersion` makes the consumer *unknown* ([design choice 9](#design-choices)), and the impact view lists the unmatched names. |
| Most consumers are *unknown* | Impact looks unhelpful | The counts head the response, so the share is visible. Each *unknown* names the missing evidence, which tells teams to emit column lineage. M16's harvester adds the columns warehouse consumers read. |
| Exports make the graph easier to copy | Who holds which data is exposed more widely, before Phase 5's read controls | Exports need their own grant and carry the checkpoint they reflect. The guide says the grant controls files, not the data a reader can page through. |
| A CSV export runs a formula | A spreadsheet runs text a producer chose | Cells starting with `=`, `+`, `-` or `@` are prefixed with `'`, and a test keeps it so. |
| New indexes slow ingest and rebuilds | Catch-up or a rebuild misses its target | Step 1 times both on the 28-day ledger before the registers are built on the indexes. |
| Registering an unreleased contract version changes the dataset's classification | Reports re-rank rows before the version is released | The guide says so, and the impact view names the classification change as listed only. |
| The boundary fixture doesn't match real gateways | The transfer register is tested on flows nobody has | The fixture uses the boundary fields the concept definition sets out. M17's sessions use the reference workload extended with boundary flows. |
| The task sessions haven't run | The screens may not match what people ask | Steps 1 to 5 come first, and don't depend on them. If the session after M12 runs before step 6, its findings shape the screens. |

## References

- [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#m14--consumer-register-impact-analysis-and-external-transfers), and AC-33 to AC-35 in its [acceptance criteria](../GLineage%20Phase%203%20Plan.md#acceptance-criteria)
- [Concept definition](../GLineage%20%E2%80%94%20Concept%20Definition.md#boundary-endpoints) on boundary endpoints and external documents
- [M8 plan](m8-schema-drift-attributes-plan.md) on column evidence and schema comparison, and [M9 plan](m9-classification-adoption-plan.md) on classification and adoption
- [M12 plan](m12-discovery-onboarding-plan.md) on drafted measures, and [M13 plan](m13-stewardship-browser-plan.md) on current findings
- [OWASP on CSV injection](https://owasp.org/www-community/attacks/CSV_Injection)
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/)
