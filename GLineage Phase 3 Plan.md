# GLineage Phase 3 Plan

**Status** In progress. On 20 December 2026 the product owner closed Phase 2 and confirmed decisions 1, 2, 3, 5 and 6. The product owner confirmed the [M12 plan](docs/m12-discovery-onboarding-plan.md)'s design choices the same day. M12 is complete, and CI passed on the merge to main. On 21 December 2026 the product owner confirmed the two choices made in its build, made decision 4, and confirmed the [M13 plan](docs/m13-stewardship-browser-plan.md)'s design choices. M13 is complete, and CI passed on the merge to main. On 22 December 2026 the product owner made decision 9 and confirmed the [M14 plan](docs/m14-registers-impact-plan.md)'s design choices, and M14 started. M14 is complete, and CI passed on the merge to main. The same day, the product owner made decision 8 and confirmed the [M15 plan](docs/m15-policy-checks-plan.md)'s design choices, and M15 started. On 23 December 2026 the product owner kept the preview page's policy check as built. M15 is complete, and CI passed on the merge to main. The same day, the product owner made decision 7 and confirmed the [M16 plan](docs/m16-harvesters-plan.md)'s design choices, and M16 started. The product owner accepted the busiest preview's miss of the report budget. M16 is complete, and CI passed on the merge to main · 23 December 2026

Phase 3 makes GLineage useful from day to day. Phase 2 left a product that answers one question well: does observed movement match the agreements registered for it? Early feedback says that is not enough to adopt it: "the application is still too light in terms of utility." Phase 3 responds in five ways:

- people get started without writing registry files by hand
- they act on a report without leaving the browser
- they can ask the questions they bring to lineage
- they hear when something changes
- they see consumers that emit no lineage

To do that, Phase 3 changes the order that the [product specification](GLineage%20Product%20Specification.md#after-the-mvp) set after the MVP:

- **Brought forward.** The consumer register, impact analysis and policy checks come from Phase 4, and file-based agreement import from Phase 6.
- **Kept.** The warehouse harvester and the external transfer register stay from the specification's Phase 3.
- **Added.** Discovery, writes in the browser and scheduled reports, which no phase held before.
- **Postponed.** The transfer-gateway harvester waits for a boundary interface whose transfer log it can read.

The product owner confirmed the new order on 20 December 2026 ([decision 2](#decisions-made)).

The phase ends with release `0.3.0`, validated in task sessions with the people who will use it.

## Is Phase 2 complete?

Yes. The product owner closed Phase 2 on 20 December 2026 ([decision 3](#decisions-made)). Its engineering and its releases are complete. Its pilot hadn't started, so it moves into Phase 3.

| Part of Phase 2 | State on 20 December 2026 |
| --- | --- |
| M6 to M10 | Complete and verified. Each has its own end-to-end check, which CI runs on every change. |
| M11 steps 1 to 4, and step 7 | Complete. `0.2.0` was published on 3 December and `0.2.1` on 4 December. Facet schema `0-2-0` is published under the canonical host. |
| M11 steps 5 and 6 | Moved into Phase 3. The pilot owner agreed the source, workload, retention and targets on 5 December. At the last record, on 7 December, the host, the page-load and rebuild targets, and the names of the producer and the monitor were still open. |
| OpenLineage community review | Decided on 5 December. The facets stay GLineage's own custom facets for now, and are proposed for promotion once the pilot and adopters show them in use. No release waits for it. |

### The pilot in Phase 3

The pilot keeps the profile its owner agreed on 5 December 2026. Nothing in Phase 3 depends on it, and it depends on nothing in Phase 3. It starts when its owner settles the decisions below, and runs on the newest release at that time, as the [M11 plan](docs/m11-pilot-validation-release-plan.md#the-pilot) describes its steps 5 and 6. AC-23 becomes a Phase 3 criterion. If the pilot runs during M17, its interface feedback joins M17's task sessions. Until it runs, release notes say that no pilot has validated GLineage.

| Decision | Recommendation | Owner | Needed before |
| --- | --- | --- | --- |
| The pilot's host | A host that the pilot source's Airflow can reach, run as the [M6 runbook](docs/m6-pilot-readiness.md#part-5--deploy-the-service) deploys it | Pilot owner | The pilot |
| The pilot's page-load and rebuild targets | Page loads within 2 s at p95, or 4 s on a first open, and a rebuild of the pilot's ledger within 30 minutes | Pilot owner | The pilot |
| The producer and the monitor | Name the deployment whose events GLineage receives, the `producer` URI they carry, and the monitor process and its team, as [part 1 of the runbook](docs/m6-pilot-readiness.md#record-the-decision) records them | Pilot owner | The pilot |
| Interface feedback | Two to four stewards and reviewers from the pilot's teams, each in a 45-minute session in the pilot's third week, run as M17's task sessions if the timing allows | Pilot owner | The pilot's third week |

## What "too light" means in 0.2.1

The feedback came without detail. This plan reads it as six gaps, each of which can be seen in `0.2.1`. On 20 December 2026 the product owner confirmed that the six gaps match the feedback ([decision 1](#decisions-made)).

| A person wants to | What 0.2.1 does |
| --- | --- |
| Start on pipelines that already emit OpenLineage | Every endpoint, name mapping, source and agreement is a JSON command written by hand. The [getting-started guide](docs/getting-started.md#part-3--set-glineage-up-for-your-own-pipelines) writes nine of them before its report shows two governed flows. An unregistered endpoint shows as `urn:glineage:unregistered:…`, and nothing suggests what to register. |
| Act on what a report shows | The interface reads, previews and issues. To record a missing agreement, a person leaves the browser and writes two command files. |
| Ask who consumes a dataset, or what a change would break | Edges, endpoints and observations can be filtered only by environment. Answering means reading every edge, and nothing compares a proposed change with the attributes consumers read. |
| Know what leaves the enterprise, and under what authority | Boundary endpoints record direction and counterparty, but nothing lists external transfers. |
| Hear when something changes | People issue reports by hand. Nothing runs on a schedule, checks a rule or notifies anyone. |
| See consumers that emit no lineage | Evidence comes only from OpenLineage producers. Dashboards, notebooks and services that query a warehouse directly are invisible. The *harvested* coverage level that CV-3 specifies hasn't been built. |

## Goal and scope

**Goal.** In one sitting each, without writing a command file:

- a steward brings the undeclared flows on their data under agreements, or proposes agreements to the provider
- a data owner sees who a change would break, with the evidence and how certain GLineage is
- a governance reviewer lists what leaves the enterprise, and is told when a policy fails
- a platform engineer sees the consumers that query the warehouse directly

| In scope | Out of scope for Phase 3 |
| --- | --- |
| Endpoint discovery, and agreement drafts from observed evidence | The transfer-gateway harvester, until a boundary interface with a readable transfer log is available (Phase 4) |
| Agreement import from Data Usage Agreement Specification and Open Data Product Standard files | Agreement import from marketplace or ticketing APIs (Phase 6) |
| History backfill from an OpenLineage backend | Catalogue export and declared-lineage export (Phase 4) |
| Registry writes in the browser, as the same commands the CLI sends | Approvals, assignment, reminders and comments on findings. GLineage records approvals made elsewhere. It isn't a workflow tool. |
| The consumer register, impact analysis and the external transfer register, with exports | Search, glossary and asset documentation, which stay catalogue features |
| Policy checks in CI and on a schedule, scheduled reports, and webhook notifications | Enforcement of any finding or policy. A check can fail a build, but GLineage never blocks a flow. |
| A harvester kit, one warehouse harvester and harvested coverage | Fine-grained read controls, read auditing and history queries (Phase 5) |
| Summarized observations from applications, through the SDK | Custom contract adapters and scale-out (Phase 6) |
| Task sessions with users, and release `0.3.0` | Email and chat-specific notification formats |

## Phase 3 at a glance

```mermaid
flowchart LR
  M12["M12 · Discovery and<br/>agreement onboarding"] --> M13["M13 · Stewardship<br/>in the browser"]
  M14["M14 · Consumer register,<br/>impact and external transfers"] --> M15["M15 · Policy checks, scheduled<br/>reports and notifications"]
  M16["M16 · Warehouse harvester and<br/>application observations"] -. "harvested consumers" .-> M14
  M13 --> M17["M17 · Validation with users<br/>and release 0.3.0"]
  M15 --> M17
  M16 --> M17
```

M12, M14 and M16 can start together. M13 builds on M12's drafts, and M15 on M14's registers. Short task sessions after M12 and after M14 test the direction early, so M17 isn't the first time a user sees the work.

## Milestones

| Milestone | Depends on | Demonstrable exit |
| --- | --- | --- |
| M12 · Discovery and agreement onboarding | `0.2.1` | The registry starts with only a source. An operator and a steward reach a report in which every flow is either governed or has a proposal awaiting its provider. Neither writes a command file. |
| M13 · Stewardship in the browser | M12 for drafts. Agreement writes can start at once. | In the browser, a steward drafts an agreement from an undeclared finding and the provider's party activates it. The next report shows the flow as governed. The command file the browser offers, replayed through the CLI, returns the same receipt. |
| M14 · Consumer register, impact analysis and external transfers | `0.2.1`. M16 adds harvested consumers. | A provider asks who reads an attribute and what a new contract version would break. The browser, the CLI and the API each list every consumer with its agreement, contract version, evidence and coverage. A reviewer lists every external transfer with its authority. |
| M15 · Policy checks, scheduled reports and notifications | M14 | A scheduled report is issued. A policy rule fails on an outbound flow of a classified dataset that has no active agreement. A webhook receives the signed summary, and the same policy fails a CI job against that report. |
| M16 · Warehouse harvester and application observations | `0.2.1`, and the warehouse decision | A dashboard that queries the warehouse and emits no lineage appears as a consumer, with the columns it read, under harvested coverage. A stopped harvester produces a gap, never dormancy. |
| M17 · Validation with users and release 0.3.0 | M12 to M16 | Participants in each role complete their tasks unaided, against targets the product owner sets. `0.3.0` is published. |

### M12 · Discovery and agreement onboarding

1. **Suggest endpoints and mappings.** `glineage discover endpoints`, and a matching API read, group unregistered endpoints by kind, environment, namespace and longest shared name prefix. Each group:
    - lists the datasets, jobs, edges and observations it would cover
    - proposes a `register_endpoint` and `register_mapping` pair, with an ID the operator can edit

   A run keeps the mappings it started with, so each group also proposes an alias from each unregistered endpoint it covers, which relinks the evidence already received. A group whose rule would take names from a registered rule is flagged rather than proposed. The registry doesn't refuse overlapping rules: the most specific rule wins, so a new rule could move names to another endpoint without anyone noticing. The [M12 plan](docs/m12-discovery-onboarding-plan.md#endpoint-discovery) corrects this step, which said the registry refuses them.
2. **Suggest source scopes.** Suggest job scopes for a source from the out-of-scope submissions it has sent, which GLineage already keeps as diagnostics. An operator can then connect a producer first and scope it from what it sent.
3. **Draft agreements from evidence.** `glineage discover agreements` works on an issued report or a preview. It drafts a `propose_agreement` for each undeclared flow, or for the flows chosen. Each term comes from evidence and names its basis:
    - exact selectors for the datasets seen
    - `validFrom` at the first observation
    - cadence from the gaps between observations, with the default tolerance
    - a volume range from row counts
    - permitted attributes from column evidence
    - the provider's contract, where a registered contract maps the dataset

   A term without enough evidence is left out ([decision 5](#decisions-made)). Purpose stays empty for a person to write, because purpose can't be observed. A draft changes nothing on its own. A proposal made from a draft records that it was drafted from evidence, and only the provider's party can activate it.
4. **Import agreements from files.** Import as proposals:
    - Data Usage Agreement Specification documents
    - Open Data Product Standard input ports that cite a contract

   Keep each source document in the ledger with its digest, as M7 does for contracts. Importing the same document again returns the original receipts. Changed content under the same identity is refused. An input port with no contract is listed with a reason. Pin the versions at kickoff. The concept definition reviewed DUAS 0.0.1 and ODPS v1.0.0.
5. **Backfill history.** `glineage backfill` reads a period of stored events from an OpenLineage backend and sends them through ordinary ingest under a source's credential. It starts with Marquez's lineage events API. Discovery and the first report then have history on the first day. Backfilled events keep their event times and carry no checkpoints. So for the time before GLineage was connected, a flow with no observed movement stays unverified, never dormant.
6. **Rewrite the guide.** Rewrite part 3 of the getting-started guide around discovery and drafts. It no longer writes any registry command by hand.

**Progress, 20 December 2026.** M12 is complete. All six steps are built. [check_m12](tools/check_m12.py) runs AC-29 to AC-31 and the exit, locally and against the image, with a backfill from Marquez 0.50.0. CI passed on the merge to main. Part 3 of the getting-started guide now writes no registry command, and the [M12 guide](docs/m12-discovery-onboarding.md) covers each command. Two choices made in the build went beyond the M12 plan: a backfill drops the nulls Marquez adds to each event, and a data product that lists its team's members is refused before it is stored. The [M12 plan](docs/m12-discovery-onboarding-plan.md#work-plan) records both, and the product owner confirmed them on 21 December 2026.

### M13 · Stewardship in the browser

1. **Registry writes.** Add the writes that stewards and operators make most often ([decision 4](#decisions-made)):
    - propose, activate, amend, suspend and terminate an agreement
    - supersede a contract version
    - override a dataset's classification
    - for operators, accept discovery's suggestions for endpoints, mappings and source scopes

   Each action builds the registry command the CLI would send, with a command ID. It posts the command to the existing registry API under the person's own token. Permissions don't change: only the provider's party can activate, and the API checks every write.
2. **Show the effect first.** Before a write is sent, show:
    - the edges its selectors match, and their current findings
    - any overlap the registry would refuse

   A validation-only registry call provides this without appending anything. The registry checks again when the command is sent.
3. **Keep CI's record.** Every write offers its command document and the CLI command that sends it. A team that keeps registrations in CI commits the file. Running it returns the original receipt.
4. **Show what awaits each party.** List the proposals the signed-in person's party can activate, and the agreements that lapse soon. The list only reads registry state. It assigns nothing and sends no reminders.
5. **Test as M10 does.** Run browser tests by keyboard alone, with axe's WCAG 2.2 AA rules on every new screen. Check every write against the OpenAPI contract.

**Plan, 21 December 2026.** The [M13 plan](docs/m13-stewardship-browser-plan.md) sets out the work. The product owner made decision 4 and confirmed the plan's design choices the same day. The plan adds one list to step 4: the proposals a party made that await another party's provider, so a consumer's steward can follow what they proposed.

**Progress, 22 December 2026.** M13 is complete. All seven steps are built. A check route runs registry commands through the registry's own checks and rolls them back, and the browser checks every write before it sends it. Stewards draft, propose, activate, amend, suspend and terminate agreements, supersede contract versions and override classifications in the browser, and operators accept discovery's suggestions. An awaiting screen lists what awaits a person's parties. Each write offers its command files, and `glineage registry send` sends or checks any folder of them. [check_m13](tools/check_m13.py) runs AC-32 in the browser. It passed locally, and CI passed on the merge to main, with `check_m13` in both jobs. The [M13 guide](docs/m13-stewardship.md) covers each write. On the 28-day ledger, every check meets the report budget of 2,000 ms: the slowest took 1,477 ms. The [M13 plan](docs/m13-stewardship-browser-plan.md#work-plan) records the choices made in the build.

### M14 · Consumer register, impact analysis and external transfers

1. **Filtered reads.** Let reads of edges and observations filter by dataset, provider, consumer and contract, at a checkpoint, as the existing reads do.
2. **Consumer register.** For a dataset, an endpoint or a contract, list each consumer with:
    - the agreement revision and its status, and the purpose
    - the contract version or range it pins
    - the first and last observed movement, and the observed cadence and volume
    - the attributes it read, and the basis for them
    - its classification and coverage, and whether the evidence is confirmed or inferred

   The same document answers "who consumes this?", "what do I provide, and to whom?" and "what do I depend on, and on what terms?".
3. **Impact analysis.** Take a dataset and a set of attributes, or the change between two registered contract versions. For each consumer, show:
    - whether it reads an affected attribute, from column evidence, with the last read
    - whether its agreement permits the attribute
    - whether its contract pin admits the new version

   A consumer with no column evidence is *unknown*, never unaffected. Follow confirmed transit paths downstream, and show inferred paths separately, as reports do. A provider can register a new contract version before releasing it, and see who it would break.
4. **External transfer register.** List every edge that has a boundary endpoint, with:
    - direction and counterparty
    - the dataset and its classification
    - the agreement, and the contract or legal document it cites
    - the last movement, the volume, and the edge's primary finding

   Outbound flows of the most sensitive data come first.
5. **Exports.** Export each register as CSV and JSON, stamped with the checkpoint or report it reflects, as evidence for records of processing. Exports need their own grant ([decision 9](#decisions-needed)).
6. **Screens and commands.** Add four browser screens: a dataset page, an endpoint page, the impact view and the external transfer register. Add a CLI command for each read. People reach the screens from findings, edges, contracts and the graph, or by entering a dataset's namespace and name. There is no free-text search.

**Plan, 22 December 2026.** The [M14 plan](docs/m14-registers-impact-plan.md) sets out the work in eight steps. On 22 December 2026 the product owner made decision 9 on exports and confirmed its sixteen design choices, and the build started. M14 closes AC-34 and AC-35, and all of AC-33 apart from its harvested consumer, which needs M16.

**Progress, 22 December 2026.** M14 is complete. All eight steps are built.
- The consumer register lists who reads a dataset, what an endpoint provides and consumes, and who reads a contract's datasets, with each edge's agreement, pins, evidence and coverage.
- Impact analysis takes a change to attributes or between two contract versions. It says which consumers the change affects, which it doesn't, and which can't be told.
- The external transfer register lists every flow through a boundary endpoint, outbound first, with its authority and finding.
- Each register exports as CSV or JSON under `register:export`.
- Four browser pages and three CLI commands read them.

[check_m14](tools/check_m14.py) runs AC-33, apart from its harvested consumer, AC-34 and AC-35 in the browser. It compares the CLI with the API row by row. It passed locally, and CI passed on the merge to main, with `check_m14` in both jobs. On the 28-day ledger, every read meets the report budget of 2,000 ms, with the slowest at 1,077 ms. Every new page meets the proposed 2 s at p95, with the slowest at 981 ms. The three new indexes add 18 s to a 10-minute rebuild. The [M14 plan](docs/m14-registers-impact-plan.md#work-plan) records the choices made in the build, and the [M14 guide](docs/m14-registers-impact.md) covers each read.

### M15 · Policy checks, scheduled reports and notifications

1. **Policy files.** Define a versioned policy document whose rules read a report's findings and coverage, and M14's registers ([decision 8](#decisions-made)). The first rules:
    - no finding with the chosen codes on datasets at or above a classification, optionally only through an outbound boundary
    - edge coverage of at least a set share in an environment
    - no consumer pinning a superseded contract version for more than a set number of days
    - an active agreement for every outbound boundary flow

   Each rule passes or fails, or is *unknown* when the coverage it needs is missing. The policy states whether *unknown* counts as a failure.
2. **Checks in CI.** `glineage policy check` evaluates a policy against an issued report or a preview. It exits non-zero on failure, and writes JSON and JUnit XML. Publish example jobs for GitHub Actions and GitLab CI.
3. **Scheduled reports.** Register a schedule for an environment selection. At each scheduled UTC time, the service:
    - issues the report under its own principal
    - evaluates the policies registered for that selection

   Each scheduled report is an ordinary immutable report. A missed run is recorded, never skipped silently. Only one service instance issues each run.
4. **Notifications.** After each scheduled report, send a signed JSON webhook. It lists the new, changed and withdrawn findings since the previous scheduled report, and the rules that failed, with a short text summary. Deliveries retry with backoff, and operators see them in the interface. Webhook addresses and signing secrets are configuration, never ledger records.
5. **Screens.** Show policy results on the report overview, and schedules and deliveries on the operations screen.

**Plan, 22 December 2026.** The [M15 plan](docs/m15-policy-checks-plan.md) sets out the work in eight steps. On 22 December 2026 the product owner made decision 8, for JSON policy files with a published schema, and confirmed its eighteen design choices, and the build started. M15 closes AC-36 and AC-37.

**Progress, 23 December 2026.** M15 is complete. All eight steps are built.
- A policy is a versioned JSON document with a published schema. Its rules are the four above, each built in, and each says why it failed. A rule is *unknown* when a row it reads isn't instrumented.
- `glineage policy check` checks a policy against an issued report, a schedule's newest report or a preview. It exits 1 on a failure, and writes JSON, JUnit XML and Markdown. Tests run the GitHub Actions and GitLab CI examples' commands against a service.
- A schedule issues its reports under its own principal, checks its policies, and records missed and late runs. One worker issues each run.
- Each run sends a webhook signed as Standard Webhooks specify, with the findings changed since the last report and the rules that failed. Deliveries retry for about three days. Targets and secrets stay in configuration.
- The report overview shows policy results, and the operations screen shows schedules and deliveries.

[check_m15](tools/check_m15.py) runs AC-36 with the CLI, and AC-37 from the runs, the deliveries and the receiver's signature checks, and in the browser. It passed locally, as did every earlier check run locally, and CI passed on the merge to main, with `check_m15` in both jobs. On the 28-day ledger, a check of an issued report took 6 ms at p95. A preview's check took 0.97 times the preview, and a run 1.02 times issuing its window, so each meets its budget. Two pages miss the proposed 2 s at p95, though each opens within 4 s the first time. A report with a stated week's window is 72 MB, and takes about 2.7 s to read. A preview's page checks its policies, which evaluates the preview again. On 23 December 2026 the product owner kept that check on opening the page, as built. The [M15 plan](docs/m15-policy-checks-plan.md#work-plan) records the choices made in the build, and the [M15 guide](docs/m15-policy-checks.md) covers policies, checks, schedules and webhooks.

### M16 · Warehouse harvester and application observations

1. **Harvester kit.** A harvester is a source like any other:
    - It holds a source credential and reads platform metadata on a schedule.
    - It sends OpenLineage run events through ordinary ingest.
    - It attests a checkpoint only for an interval it has read completely. When it can't, it reports a gap.

   A Python base class gives it a cursor, checkpoint and gap submission, and run IDs derived from the platform's own query IDs, so a re-read changes nothing. Harvesters run as their own process or container, so warehouse credentials never reach the service.
2. **Harvested coverage.** Build the *harvested* level that CV-3 specifies. Count it alongside instrumented, silent and unobserved. Prefer instrumented coverage on a tie, as CV-2 says.
3. **One warehouse harvester.** Read the chosen warehouse's access history ([decision 7](#decisions-made)): which principal, role or query tag read which tables and columns, and when. Map principals and query tags to consumer endpoints with resolution rules, as job names are mapped now. Columns read become column evidence, so M8's attribute checks cover consumers that query the warehouse directly. Test against recorded fixtures in CI, and against the live warehouse when credentials are configured.
4. **A test harvester.** Add a second harvester to the conformance suite. It reads a file-based access log and passes the same kit tests, as the `GLINEAGE-TEST` adapter did for contracts.
5. **Summarized application observations.** Add an SDK helper that counts an application's reads in process, by consumer, dataset and period. It sends one observation per period, with the period in `glineage_share` and the count in a standard statistics facet. It fails open, as the sender does.
6. **Guide.** Document how to run a harvester, its least-privilege grants in the warehouse, and how harvested coverage appears in a report.

**Plan, 23 December 2026.** The [M16 plan](docs/m16-harvesters-plan.md) sets out the work in eight steps. On 23 December 2026 the product owner made decision 7, for Snowflake, and confirmed its nineteen design choices, and the build started. It departs from the steps above in two places. A harvester summarizes reads by consumer and period, so its run IDs derive from the period, not from query IDs. The read count is a new field of the `glineage_share` facet, because no standard facet counts reads. M16 closes AC-38 and AC-39, and the rest of AC-33.

**Progress, 23 December 2026.** M16 is complete. All eight steps are built.
- A scope can be harvested. CV-2 prefers the latest proof, and instrumented coverage on a tie. Reports count harvested edges apart from instrumented ones, and a policy's `edge_coverage` rule can name the levels it counts.
- The harvester kit, `glineage.harvest`, reads each final period once and sends one event for each consumer, then checkpoints the period. A failure, lost history and changed history each become a gap, which a later complete read repairs where it can. `glineage harvest run` runs a harvester, and `glineage harvest check` prints what one period would send.
- The `file` harvester reads JSON Lines. The Snowflake harvester reads `ACCESS_HISTORY` under the `GOVERNANCE_VIEWER` database role, signing in with a key pair. Both pass the same tests, the Snowflake harvester on recorded rows.
- Facet schema `0-3-0` adds a read count to `glineage_share`. The SDK's `ReadSummary` sends one observation for each dataset and period.
- The report, edge, register and operations pages show harvested coverage, read counts and each monitor's level.

[check_m16](tools/check_m16.py) runs AC-38 with both harvesters, AC-39 with the SDK, and AC-33's harvested consumer in the browser, the CLI and the exports. It passed locally, as did every earlier check run locally, and CI passed on the merge to main, with `check_m16` in both jobs. On the 28-day ledger with 50 harvested dashboards, a rebuild took 680 s and an issued report 958 ms at p95, and every register read and page meets its budget. The harvester sends a busy hour of 100,000 reads in 0.5 s. A preview of the busiest environment takes 3,554 ms at p95, over the report budget of 2,000 ms, because it reads every observation of the last 7 days, and the dashboards add 25,200. On 23 December 2026 the product owner accepted this, and a preview that reads each edge over its own horizon goes to Phase 4. The [M16 plan](docs/m16-harvesters-plan.md#work-plan) records the choices made in the build, and the [M16 guide](docs/m16-harvesters.md) covers harvesters and application summaries. M16 adds facet schema `0-3-0`, so `0.3.0` publishes it as current, not `0-2-0` as M17's step 5 allowed for.

### M17 · Validation with users and release 0.3.0

1. **Task sessions.** Run sessions with people in each of the four roles, including whoever gave the utility feedback ([decision 10](#decisions-needed)). Each person works unaided through set tasks, on one of:
    - the reference workload, extended with warehouse consumers and boundary flows
    - pilot data, if the pilot has started

   Record whether each task was completed, how long it took, and where people got stuck. If the pilot runs during Phase 3, combine these sessions with its interface feedback.
2. **Early sessions.** Run 30-minute sessions on the same tasks after M12 and after M14. Change direction if they show that the work isn't helping.
3. **Fix and defer.** Fix whatever stops a task from being completed. Send other requests to the scoping of Phase 4, ranked by how often they came up.
4. **Scale.** Time the registers, impact analysis, policy checks and scheduled issuance on M11's long-ledger generator, extended with harvested events, against the reference workload's budgets.
5. **Release `0.3.0`.** Publish through the existing release workflow, with release notes and an upgrade guide from `0.2.x`. If Phase 3 changes no facet, facet schema `0-2-0` stays current. `0.2.x` keeps its support until 3 June 2027.

## Acceptance criteria

Phase 3 adds these criteria to AC-01 to AC-28. Those must keep passing, apart from AC-23, which has never run. AC-23 moves into Phase 3 with the [pilot](#the-pilot-in-phase-3).

| ID | Scenario | Pass condition |
| --- | --- | --- |
| AC-29 | Register only a source, send the reference workload's events, run endpoint discovery and apply its suggestions. Backfill the same period from Marquez into a second deployment. | Every unregistered endpoint is in a suggested group, or in a flagged group with a reason. Applied suggestions resolve the accepted endpoints, and a rebuild reproduces them. The backfill produces the same graph as live ingest. A second backfill changes nothing. |
| AC-30 | Draft agreements for a report's undeclared flows. One flow has cadence, row counts and column lineage. Another has a single observation. Propose and activate one draft. | The first draft carries selectors, cadence, volume range, permitted attributes and contract, each with its basis. The second leaves out the terms its evidence can't support. Purpose is required. The proposal changes no finding. The activation makes the flow governed, and the agreement records that it was drafted from evidence. |
| AC-31 | Import a DUAS document, and an ODPS product with two input ports, one of which cites a contract. Import both again, then import a changed DUAS document under the same identity. | The DUAS document and the port with a contract become proposals that carry the source digest. The other port is listed with a reason. The repeat returns the original receipts. The changed document is refused. |
| AC-32 | In the browser, a steward proposes an agreement, a consumer-only party tries to activate it, and the provider's party activates it. Replay the browser's command file through the CLI. | The consumer-only activation is refused. The activation shows its effect before it's sent. The CLI replay returns the original receipt. Readers and producers see no write actions. The new screens meet WCAG 2.2 AA with a keyboard alone. |
| AC-33 | Open the consumer register for a dataset that is read directly, through a confirmed transit path, through an inferred path, and by a harvested warehouse consumer. Export the register. | Each consumer shows its agreement, purpose, contract pin, last movement, attributes read and evidence basis. The inferred consumer is shown separately. The browser, the API and the export agree. |
| AC-34 | Register version 2 of a dataset's contract, which drops one attribute and retypes another. Run impact analysis. One consumer reads the dropped attribute, one has column evidence without it, and one has no column evidence. | The first is affected, with its last read. The second is unaffected, with its agreement's permission shown. The third is *unknown*. Each shows whether its pin admits version 2. |
| AC-35 | Open the external transfer register. It holds inbound and outbound boundary flows, one of them an outbound flow of a classified dataset with no active agreement. | Every boundary flow is listed with its direction, counterparty and authority. The classified outbound flow with no agreement comes first. |
| AC-36 | Check a policy in CI against three reports: a compliant one, one with an undeclared outbound flow of personal data, and one whose coverage can't support a rule. | The first passes. The second fails and names the finding. The third reports *unknown*, and passes or fails as the policy states. The JSON and JUnit outputs agree. |
| AC-37 | Schedule a report and stop the service through one scheduled run. Then let a policy fail while the webhook receiver is unavailable. | Scheduled reports are ordinary issued reports. The missed run is recorded. The webhook is signed, retried until the receiver responds, and lists the new, changed and withdrawn findings. |
| AC-38 | Harvest access history in which a dashboard reads two columns of a pinned dataset. Re-read the same window, then stop the harvester. | The dashboard appears as a consumer with its columns, and the attribute checks evaluate against its agreement. The edge's coverage is harvested. The re-read changes nothing. Stopping the harvester produces a gap, never dormancy. |
| AC-39 | An application reads a dataset 10,000 times in an hour, through the SDK helper. | GLineage receives one observation for the consumer, dataset and hour, with the count. It counts as one delivery for the period. |
| AC-40 | Run the task sessions. | The share of participants who complete each task unaided meets the product owner's target, and the validation report records the results. |

## Decisions made

The product owner made these decisions on 20 December 2026, apart from decision 4, made on 21 December 2026, decisions 8 and 9, made on 22 December 2026, and decision 7, made on 23 December 2026.

| # | Decision | Choice |
| --- | --- | --- |
| 1 | What the utility feedback means | The six gaps [above](#what-too-light-means-in-021) match it. Its author is invited to the M17 sessions ([decision 10](#decisions-needed)). |
| 2 | Change the order after the MVP | Bring the consumer register, impact analysis and policy checks forward from Phase 4, and file-based agreement import from Phase 6. Move the transfer-gateway harvester to Phase 4. The specification's [after-the-MVP list](GLineage%20Product%20Specification.md#after-the-mvp) now gives this order. |
| 3 | Start Phase 3 while Phase 2's pilot is open | Start now, and close Phase 2 without its pilot. The pilot moves into Phase 3 and runs on the newest release when its owner settles its decisions, as [the pilot in Phase 3](#the-pilot-in-phase-3) describes. This replaces the recommendation to keep Phase 2 "In progress" until the pilot validated. |
| 4 | Registry writes in the browser | Allow them, reversing Phase 2's read-first scope. Each write is the registry command the CLI sends, under the person's own grants, and is offered as a file for CI. Made on 21 December 2026. |
| 5 | How much evidence a drafted term needs | Cadence and volume from at least five observations. Attributes from any column lineage. A contract only through a registered mapping. Otherwise the term is left out. |
| 6 | Import formats and versions | Data Usage Agreement Specification and Open Data Product Standard files, at the versions current at kickoff, which the [M12 plan](docs/m12-discovery-onboarding-plan.md) pins. Imports only propose, and never activate. |
| 7 | The first warehouse | Snowflake, read from its access and query history, which need Enterprise edition or higher. Access history may lag by up to 3 hours, so harvested coverage trails the present by about 4.5 hours. Made on 23 December 2026. |
| 8 | Policy file format | JSON with a published schema. A policy file is the data of a `register_policy` registry command, so the registry's validation and the CLI's command IDs apply to it. Made on 22 December 2026. |
| 9 | Who may export registers | A separate grant, `register:export`, so operators decide who can take a copy of the graph before Phase 5's read controls arrive. Reading a register needs only `graph:read`. Made on 22 December 2026. |

## Decisions needed

| # | Decision | Recommendation | Owner | Needed before |
| --- | --- | --- | --- | --- |
| 10 | Task sessions | Four to six people across the four roles, 45 minutes each. The target: four in five participants complete each task unaided. Shorter sessions after M12 and M14. | Product owner | M17 |
| 11 | Whether `0.3.0` waits for the pilot | No, as `0.2.0` didn't. The release notes say whether the pilot has run, and AC-23 stays open until it does. | Product owner | M17 step 5 |

The pilot owner's decisions are listed with [the pilot](#the-pilot-in-phase-3).

Each milestone gets its own plan in `docs/` before it starts, with design choices for the product owner to confirm, as Phase 2's milestones did.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Drafts from evidence rubber-stamp undeclared flows | Flows become governed because they were seen, not because anyone agreed to them | A draft changes nothing on its own. A person must write the purpose. Only the provider's party activates. Agreements and report rows show which were drafted from evidence. |
| Browser writes weaken the record that CI files provide | Registrations can't be reproduced from a repository | Every write is a registry command with a command ID, offered as a file. The ledger records who sent it. |
| Registers and dataset pages drift into a catalogue | GLineage is seen as another catalogue, the risk the concept definition names | No search, glossary or asset documentation. People reach pages from findings, edges and contracts. Catalogue export follows in Phase 4. |
| The awaiting list and notifications drift into a workflow tool | GLineage takes on approvals, which are a non-goal | No assignment, reminders or approval states beyond the registry's own. Notifications report results only. |
| Policy checks are mistaken for enforcement | People expect GLineage to stop flows, which it can't | A check reports results and can fail a build. GLineage never blocks a flow, and the guide says so. |
| Harvested evidence is late and coarse | Findings look more certain than the evidence allows | Checkpoints cover only intervals read completely. Coverage shows harvested separately from instrumented, and instrumented wins a tie. |
| Reading warehouse metadata needs broad grants | A harvester credential becomes a target | Harvesters run outside the service, with documented least-privilege grants. Their credentials never reach the ledger. |
| Exports make the graph easier to copy | Who holds which data is exposed more widely, before Phase 5's read controls | Exports need their own grant and carry the checkpoint they reflect. |
| Phase 3 is larger than Phase 2 | It runs late | Milestones are ordered by value. M16 can move to Phase 4 without changing the others. |
| The product still feels light after Phase 3 | Adoption stalls again | Sessions after M12 and M14 test the direction early. Re-scope if they show no improvement. |
| The pilot doesn't run | Phase 2's claims stay unvalidated on real data, and AC-23 stays open | Release notes keep saying so. The pilot runs on the newest release when its owner settles its decisions. |

## After Phase 3

With decision 2 confirmed, the order after Phase 3 is:

```mermaid
flowchart LR
  P3["Phase 3<br/>Onboarding, registers, policy<br/>checks, warehouse harvester"] --> P4["Phase 4<br/>Boundary harvester,<br/>catalogue export"]
  P4 --> P5["Phase 5<br/>Read controls, audit,<br/>history queries"]
  P5 --> P6["Phase 6<br/>Adapters, import connectors,<br/>scale-out"]
```

| Phase | Scope | Entry condition |
| --- | --- | --- |
| 4 · Boundary harvester and catalogue export | The transfer-gateway harvester. Catalogue export of runtime observations, and an optional declared-lineage export that is off by default. Previews that read each edge over its own horizon, as M16's harvested consumers need. The views that M17's sessions ask for. | Release `0.3.0`, and a boundary interface with a readable transfer log |
| 5 · Read controls, audit and history | As in the Phase 2 plan. Read auditing now also covers exports and registers. | A deployment with more than one reader community |
| 6 · Adapters, import connectors and scale-out | Custom contract adapters, agreement import from marketplace and ticketing APIs, and scale-out | As in the Phase 2 plan |

The specification's [after-the-MVP list](GLineage%20Product%20Specification.md#after-the-mvp) gives this order, and the Phase 2 plan's [After Phase 2](GLineage%20Phase%202%20Plan.md#after-phase-2) section records that it replaces the order there.
