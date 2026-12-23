# M15 · Policy checks, scheduled reports and notifications · Plan

**Status** Complete. On 22 December 2026 the product owner made [Phase 3 decision 8](#decisions) and confirmed the eighteen [design choices](#design-choices). All eight steps are done. On the 28-day ledger every check and run meets its budget, and two pages miss the proposed page target. On 23 December 2026 the product owner kept the preview page's policy check as built, and CI passed on the merge to main · 23 December 2026

M15 tells people when governance fails, without their having to look. A policy states rules over a report, such as "no undeclared flow of personal data through an outbound boundary". CI checks a policy against a report and fails the build when a rule fails. A schedule issues reports on its own, checks its policies against each one, and sends a signed webhook that says what changed since the last one. The [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#m15--policy-checks-scheduled-reports-and-notifications) defines the milestone, and its exit is:

> A scheduled report is issued. A policy rule fails on an outbound flow of a classified dataset that has no active agreement. A webhook receives the signed summary, and the same policy fails a CI job against that report.

A policy check reports a result and can fail a build. GLineage never blocks a data flow, as the [concept definition](../GLineage%20%E2%80%94%20Concept%20Definition.md) says of policy checks. M15 builds on Phase 2's immutable reports and finding history, [M9](m9-classification-adoption-plan.md)'s classification and contract supersession, and [M14](m14-registers-impact-plan.md)'s boundary endpoints and transfer register. Code links point at the lines as they stand at commit `1ef9d97`.

## Decisions

The product owner made Phase 3 decision 8, which governs M15, on 22 December 2026.

| Decision | Choice | Why |
| --- | --- | --- |
| Policy file format (Phase 3 decision 8) | JSON with a published schema. A policy file is the data of a `register_policy` registry command, so the registry's validation and the CLI's command IDs apply to it. The schema is published at `https://arrufus.github.io/glineage/spec/policy/1/Policy.json`, as the conformance case schema is. | The CLI's core install already validates JSON Schema, so a CI job can check a policy file without the service. JSON keeps one format across registration files, command IDs and the API. YAML is easier to write and allows comments. But the CLI would need a YAML parser, and the contract adapter already has to guard against YAML 1.1 reading `NO` as false, as its [conformance case](../conformance/contract-adoption.case.json) shows. A policy's `description` holds what a comment would. |

The Phase 3 plan sets a short task session after M14. It hasn't run, because [decision 10](../GLineage%20Phase%203%20Plan.md#decisions-needed) on task sessions is open. Steps 1 to 5 don't depend on it. If it runs before step 6, its findings shape the screens.

## Where M15 starts

| Input | State at `1ef9d97` |
| --- | --- |
| Issued reports | `POST /api/v1/reports` issues an immutable report under `report:issue`, and records who issued it ([report_history.py:62](../src/glineage/report_history.py#L62), [0003](../src/glineage/migrations/0003_agreements_reports.sql#L17)). Issuing takes an advisory lock on the report's series, so concurrent requests for the same report give one report. |
| Finding history | A series is the rule version, the settings and the request, including the report end ([report_history.py:64](../src/glineage/report_history.py#L64), [reconciliation.py:49](../src/glineage/reconciliation.py#L49)). Within a series, each issue records new, changed and withdrawn findings ([report_history.py:32](../src/glineage/report_history.py#L32)). Reports at different ends are different series, so nothing compares one day's report with the next. A finding's fingerprint covers its observations and receipts, which change with every window. |
| Findings and coverage | Nine finding codes. Each report row has its edge, findings, coverage level, classification with its rank, and active agreement. The report gives edge and endpoint coverage counts and fractions, and `lowEdgeCoverage` below `GLINEAGE_LOW_COVERAGE_THRESHOLD`. An edge is *silent* when every active monitor is overdue, and *unobserved* when no monitor covers it ([coverage.py:320](../src/glineage/coverage.py#L320)). |
| Superseded pins | A `version_lag` finding names each superseded contract an active agreement pins, with the supersession record and the time it took effect ([reconciliation.py:251](../src/glineage/reconciliation.py#L251)). |
| Boundary endpoints | A report row names its endpoints by ID only. A boundary endpoint's direction and counterparty are on its registration, which can't change once made ([storage.py:331](../src/glineage/storage.py#L331)). M14's transfer register reads them. |
| Registry commands | Each command is `{version, commandId, kind, data}`, and each kind maps to one write permission ([api.py:117](../src/glineage/api.py#L117)). The CLI and the service share the command ID function ([commands.py:14](../src/glineage/commands.py#L14)). Classification records change no projected record, and reports read them from the ledger at their checkpoint. |
| Background work | Each Uvicorn worker runs a projector thread, and the workers share the work by claiming one checkpoint row with `FOR UPDATE SKIP LOCKED` ([projection.py:447](../src/glineage/projection.py#L447)). The pilot runs four workers. Nothing else runs in the background, and nothing issues a report on its own. |
| Outbound requests | The service makes none. The server dependencies hold no HTTP client ([pyproject.toml:18](../pyproject.toml#L18)), and the CLI calls the API with the standard library. |
| Configuration | Environment variables, checked at startup, such as `GLINEAGE_AUTH_FILE` for the mounted auth file ([api.py:761](../src/glineage/api.py#L761)). No setting names an outside address or a secret beyond the auth file. |
| CLI | `glineage report preview` and `report issue` ([cli.py:448](../src/glineage/cli.py#L448)). The CLI exits 0 on success, 1 on an error, and 2 while a report is pending ([cli.py:693](../src/glineage/cli.py#L693)). Its core install depends only on `jsonschema` and `referencing` ([pyproject.toml:12](../pyproject.toml#L12)). |
| Published schemas | The facet schemas and the conformance case schema, each immutable once published under the canonical site ([publish_schemas.py:27](../tools/publish_schemas.py#L27)). |
| Grants | Fourteen permissions ([auth.py:14](../src/glineage/auth.py#L14)), none for policies. The quickstart's `reviewer` has `graph:read` and `register:export`, and its `issuer` has `report:issue` ([quickstart.py:41](../src/glineage/quickstart.py#L41)). |
| Interface | The report overview shows coverage, classification, finding counts and rows ([reports.tsx:126](../ui/src/screens/reports.tsx#L126)). The operations screen shows the service's status and monitors, under `operator:read` ([operations.tsx:107](../ui/src/screens/operations.tsx#L107)). |

## Scope

**In M15**

- Policy documents with four kinds of rule, a published schema, and the `register_policy` command under a new grant, `policy:write`
- Policy checks of an issued report, a schedule's newest report or a preview, through the API and `glineage policy check`, with JSON, JUnit XML and Markdown outputs
- Example CI jobs for GitHub Actions and GitLab CI
- Schedules, registered as `register_schedule` and `close_schedule` commands, that issue reports at fixed UTC times and check their policies
- Missed and late runs recorded, and one instance issuing each run
- The changes between a schedule's consecutive reports: new, changed and withdrawn findings
- Signed webhooks after each scheduled report, with retries, to targets set in configuration
- Policy results on the report overview, and schedules, runs and deliveries on the operations screen
- Fixtures, OpenAPI, CLI and interface tests, timings on the 28-day ledger, an end-to-end check, `tools/check_m15.py`, and a guide

**Not in M15**

- **Enforcement.** A check can fail a build, but GLineage never blocks a flow.
- **Email and chat formats.** The Phase 3 plan leaves them out. A webhook receiver can forward a summary to either.
- **Acknowledgements, assignment and reminders.** A notification reports results. It isn't a task, as the Phase 3 plan's risk on workflow tools says.
- **A rule language.** The four kinds of rule are built in. There is no expression language such as Rego or CEL, and no custom rule.
- **Cron expressions and time zones.** A schedule runs at fixed intervals from a UTC start ([design choice 8](#design-choices)).
- **Redelivery from the interface.** Operators see each delivery, but can't resend one. A missed notification can be read from the report it names.
- **Asymmetric signatures.** Webhooks carry Standard Webhooks' symmetric `v1` signature only.
- **Rules over registers outside a report.** Rules read a report, so their results can be reproduced. A rule over the transfer register across environments, or over edges that cross environments, can follow.
- **Harvested coverage.** M16 adds the harvested level. The edge coverage rule counts instrumented edges until then.

## How it works

### Policies

A policy is a JSON document with an ID, a version, the environments it applies to, what *unknown* counts as, and its rules:

```json
{
  "policyId": "outbound-governance",
  "policyVersion": 1,
  "title": "What leaves the enterprise is governed",
  "description": "Personal data may leave only under an active agreement, and monitors must cover nine edges in ten.",
  "environments": ["production"],
  "unknown": "fail",
  "rules": [
    {"ruleId": "no-undeclared-personal-outbound", "kind": "no_findings",
     "codes": ["undeclared_flow", "expired_but_flowing"], "minimumClassification": "personal", "boundary": "outbound"},
    {"ruleId": "edge-coverage", "kind": "edge_coverage", "minimum": 0.9},
    {"ruleId": "current-pins", "kind": "current_pins", "maxDays": 30},
    {"ruleId": "outbound-authority", "kind": "outbound_authority", "minimumClassification": "personal"}
  ]
}
```

`glineage policy register FILE` wraps the document in a `register_policy` command with the CLI's command ID, so sending an unchanged file again returns its original receipt. A policy ID keeps its versions. A version can't be registered twice with different documents, as contract versions can't, and the newest version is the policy ([design choice 2](#design-choices)). `register_policy` needs `policy:write` ([design choice 3](#design-choices)).

`glineage policy validate FILE` checks a document against the published schema without the service, so a pull request can check a policy before anyone registers it.

### Rules

Each rule reads one report, and the boundary endpoints' registrations at its checkpoint ([design choice 4](#design-choices)). Each passes, fails, or is *unknown*, and names the rows, agreements or counts behind its result.

| Kind | Fails when | *Unknown* when |
| --- | --- | --- |
| `no_findings` | A selected row has one of the rule's `codes`. Rows can be selected by `minimumClassification`, a label on the classification list at or above which a row's dataset ranks, and by `boundary`, `outbound` or `inbound`, for rows whose consumer or provider is a boundary endpoint of that direction. Agreement-level findings count only when the rule selects by neither, because they name no dataset. | No selected row fails, and a selected row's coverage isn't instrumented |
| `edge_coverage` | The share of the report's edges that are instrumented is below `minimum`, a number from 0 to 1 | The report has no edges |
| `current_pins` | An agreement in the report pins a contract version that was superseded more than `maxDays` before the report end, as its `version_lag` finding records | Never. Pins and supersessions are registry records, which need no coverage. |
| `outbound_authority` | A row whose consumer is an outbound boundary endpoint has no active agreement at the report end. Rows can also be selected by `minimumClassification`. | No selected row fails, and a selected row's coverage isn't instrumented |

A rule that reads rows can only judge the edges GLineage has observed. So a row whose coverage is silent or unobserved makes a passing rule *unknown*, because some of its movement may not have reached GLineage ([design choice 5](#design-choices)). A flow GLineage never observed is in no rule. The edge coverage rule is there for that, and the guide pairs it with the others.

A policy fails if any rule fails. When `unknown` is `fail`, an *unknown* rule fails the policy too. When it is `pass`, the policy passes with its unknown rules listed. Every policy states one or the other, because neither is a safe default ([design choice 6](#design-choices)). A label in a rule that the classification list doesn't hold makes the rule fail, with the reason, so a renamed label can't quietly pass.

### Policy checks

`POST /api/v1/policy-checks` takes a policy and a report, under `graph:read`, and records nothing:

- **The policy:** a registered policy by `policyId`, at its newest version or a named one, or a whole policy document, which is validated as `register_policy` would validate it
- **The report:** an issued report by `reportId`, a schedule's newest report by `scheduleId`, or a preview's request

A policy that doesn't apply to the report's environment is refused with `422`. The response names the policy and its version, the report and its checkpoint, the outcome, and each rule's result with the items behind it.

`glineage policy check` sends the same request, prints the results, and exits 0 when the policy passes and 1 when it fails ([design choice 7](#design-choices)). It writes the results in three forms:

- `--json-output FILE`: the API's response
- `--junit FILE`: JUnit XML, with one test suite for the policy and one test case for each rule. A failed rule is a `failure`. An *unknown* rule is `skipped` when the policy's `unknown` is `pass`, and a `failure` of type `unknown` when it is `fail`. So the JUnit file and the JSON give the same outcome.
- `--summary FILE`: Markdown, to append to GitHub's `$GITHUB_STEP_SUMMARY`

An error, such as a service that can't be reached, also exits 1, but writes no result files. So a job can tell an error from a failure by the files it kept.

### Example CI jobs

`examples/ci/` holds a GitHub Actions workflow and a GitLab CI job. Each installs `glineage`, reads `GLINEAGE_URL` and `GLINEAGE_TOKEN` from the CI system's secrets, validates the repository's policy files, and checks them against a schedule's newest report:

- **GitHub Actions** has no built-in JUnit display. The job appends the Markdown summary to `$GITHUB_STEP_SUMMARY`, and keeps the JUnit and JSON files with `actions/upload-artifact`.
- **GitLab CI** reads JUnit XML through `artifacts: reports: junit:`, and shows failures on the merge request and in the pipeline's Tests tab. The job sets `when: always`, so the report is kept when the check fails.

Neither uses a third-party action. A test runs each example's commands against a test service, so the examples can't fall behind the CLI.

### Schedules

A schedule is a `register_schedule` command:

```json
{"scheduleId": "production-daily", "revision": 1, "environment": "production", "lookbackSeconds": 604800,
 "startsAt": "2027-01-04T06:00:00Z", "intervalSeconds": 86400, "settleSeconds": 900,
 "policies": ["outbound-governance"], "notify": ["governance"]}
```

It runs at `startsAt` and every `intervalSeconds` after, in UTC ([design choice 8](#design-choices)). Each run issues the report whose end is the run's time, after waiting `settleSeconds`, so that events sent shortly after that time arrive first. A new revision of the schedule replaces the old one from its checkpoint, and keeps its runs. `close_schedule` ends it. Both need `report:issue`, because each run issues a report on the schedule's behalf ([design choice 9](#design-choices)).

At each run, the service does the following:

1. It claims the run, so no other worker or instance takes it.
2. It issues the report under the schedule's own principal, `schedule:production-daily`, which the report records as its issuer. The report is an ordinary immutable report.
3. It checks the schedule's policies against the report, each at its newest version.
4. It compares the report with the schedule's previous report.
5. It stores the run's results, and queues a webhook for each target it names.

A run becomes due `settleSeconds` after its time. One claimed more than another `settleSeconds` after that is recorded as late, with its delay. When the service finds that a newer run is already due, it records the older one as missed, with no report, and issues only the newest ([design choice 10](#design-choices)). So an outage is never skipped silently, and a long one doesn't send a burst of webhooks. The next webhook lists the missed and late runs, and a missed report can still be issued by hand with `glineage report issue --at`.

**One instance per run.** Each worker runs a scheduler thread beside its projector. A run is a row keyed by schedule and run time, claimed by inserting it, with a lease of ten minutes. If its worker dies, another takes the run when the lease expires. Issuing is already idempotent for a series and checkpoint, so a retaken run can't issue a second report ([design choice 11](#design-choices)).

### Changes since the previous report

A run compares its report with the schedule's previous issued report, finding by finding. A finding is its subject, an edge or an agreement, with its code, as finding history keys it:

- **New:** in this report, not the previous one
- **Withdrawn:** in the previous report, not this one. Each says whether its edge is still in the report, or had no movement in this window.
- **Changed:** in both, with a different reason, or under a different agreement revision

Observations, receipts and counts change with every window, so they don't count as a change ([design choice 12](#design-choices)). A schedule's first report lists all its findings as new.

### Notifications

After each run, the service sends each target the schedule names a JSON webhook, signed as [Standard Webhooks](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md) 1.0.0 specifies ([design choice 13](#design-choices)):

- **Headers.** `webhook-id`, the delivery's ID, which stays the same across retries, so a receiver can drop repeats. `webhook-timestamp`, the attempt's Unix time. `webhook-signature`, `v1,` and the Base64 HMAC-SHA256 of the ID, the timestamp and the body, joined by full stops.
- **Body.** `type` is `glineage.schedule.run`, `timestamp` is the report's issue time, and `data` holds:
    - the schedule, the run time, the report's ID, end and checkpoint, and the previous report's ID
    - missed and late runs since the previous report
    - each policy's outcome, with its failed and unknown rules and the items they name
    - the new, changed and withdrawn findings, at most 20 of each, with their full counts
    - a summary of a few lines

  The body names edges, datasets, codes and reasons, and links to the report rather than copying its evidence. Each policy's rules list at most 20 items each. So the body stays near the specification's guidance of 20 KB.
- **Retries.** A 2xx response delivers. Anything else, or no response within 15 s, is retried on the specification's example schedule, from 5 seconds to 24 hours apart, with jitter, for about three days. A `Retry-After` header is respected within that schedule. A 410 ends the delivery as *gone*. Redirects aren't followed. Each attempt is recorded, and operators see deliveries on the operations screen ([design choice 14](#design-choices)).

**Targets are configuration.** `GLINEAGE_WEBHOOKS_FILE` names a JSON file, mounted read-only as the auth file is. It gives each target's name, URL and the path to a file holding its secret, `whsec_` followed by 24 to 64 random bytes in Base64. A target can hold a second, older secret while a receiver rotates, and then each webhook carries both signatures. URLs must be HTTPS, apart from loopback addresses for tests. A schedule names targets, never URLs. So no registry record holds an address or a secret, and nobody who can write registry commands can direct the service's requests ([design choice 15](#design-choices)). A run whose target isn't configured records a failed delivery that says so.

### Screens and commands

| Screen | What M15 adds | Needs |
| --- | --- | --- |
| Report overview | A **Policies** section. For a scheduled report, the results its run stored and sent. For any other issued report, or a preview, the policies that apply to its environment, checked when the page opens. Each failed or unknown rule links to its rows. | `graph:read` |
| Operations | **Schedules**, each with its next run, its last outcome and its missed and late runs. **Deliveries**, each with its target, status, attempts, last response and next attempt. | `operator:read` |

Tables follow the M10 pattern, with a keyboard alone. The CLI gains:

- `glineage policy register`, `policy validate`, `policy show` and `policy check`
- `glineage schedule show` and `schedule runs`
- `glineage operator deliveries`

Schedules are registered as command files with `glineage registry send`, as M13's files are.

## Storage, projection and replay

- **Two new ledger kinds and one closure.** `register_policy`, `register_schedule` and `close_schedule` change no projected record. Rules and the scheduler read them from the ledger at a checkpoint, as reports read classification. So a rebuild leaves them as they were.
- **One migration.** `0015` adds `schedule_run` and `webhook_delivery`. A run holds its claim, status, delay, report ID, policy results and changes. A delivery holds its body, target, attempts, status and next attempt time. Like issued reports, they are records of what the service did, not projection, so a rebuild keeps them.
- **No secrets stored.** Webhook URLs and secrets stay in configuration. A delivery records its target's name.
- **Rule version.** Policies don't change reconciliation, so reports keep `phase2-draft-2` ([design choice 16](#design-choices)).

## Interfaces

- **Registry.** `register_policy` under `policy:write`. `register_schedule` and `close_schedule` under `report:issue`.
- **Reads.** Under `graph:read`:
    - `GET /api/v1/policies`
    - `POST /api/v1/policy-checks`
    - `GET /api/v1/reports/{id}/policies`
    - `GET /api/v1/schedules` and `GET /api/v1/schedules/{id}/runs`

  Under `operator:read`: `GET /api/v1/operator/deliveries`.
- **Grants.** `policy:write` joins the permissions.
- **Schema.** `Policy.json` version 1, packaged with the CLI and published under the canonical site.
- **Settings.** `GLINEAGE_WEBHOOKS_FILE`, optional. Without it, schedules still run, and their deliveries fail as unconfigured.
- **OpenAPI.** It gains the routes, the command kinds, the results and the webhook's body as a schema, and the interface tests check every exchange against it.
- **Quickstart.** The `reviewer` gains `policy:write` and `report:issue`, so one person can write a policy and schedule it ([design choice 17](#design-choices)).
- **Fixtures.**
    - A policy case: a compliant report, a report with an undeclared outbound flow of personal data, and a report whose coverage can't support a rule, for AC-36
    - A scheduled run whose service stops through one run, and a receiver that refuses deliveries before it accepts one, for AC-37
- **Long ledger.** `--policies N` registers a policy with all four rules and a daily schedule. It times N checks of an issued report and of a preview, and a scheduled run from claim to queued webhook.

## Work plan

Each step ends with its tests passing against PostgreSQL 16.14.

| Step | Work | Tests | Done when |
| --- | --- | --- | --- |
| 1 · Policies and rules | The policy model, `register_policy`, `policy:write`, the schema, the four rules, `POST /api/v1/policy-checks` and `GET /api/v1/policies` | Each rule passing, failing and *unknown*, with each selector. Labels off the list. Agreement-level findings. `unknown` as `pass` and as `fail`. Versions and conflicts. A document checked inline equals the registered one. The schema accepts what the model accepts. Checks timed on the 28-day ledger. | A policy can be registered and checked against any report. |
| 2 · Checks in CI | `glineage policy check`, `validate`, `register` and `show`, the three outputs, and the example jobs | AC-36's three reports. The JSON, JUnit and Markdown give the same outcome. Exit codes. An error writes no result file. The examples' commands run against a test service. | A CI job fails on a failing policy, and shows why. |
| 3 · Schedules | `register_schedule` and `close_schedule`, the scheduler thread, migration `0015`'s runs, and the schedule reads | Runs at their times, on a test clock. Late and missed runs. A new revision and a closure. Two services on one database issue each run once. A worker that dies holding a lease. Runs survive a rebuild. | Reports are issued on time, by one instance, and no run goes unrecorded. |
| 4 · Changes and results | The comparison between a schedule's reports, and each run's stored policy results | New, changed and withdrawn findings, against hand-built report pairs. Observations alone change nothing. The first report. Withdrawn findings whose edge stayed or went. | Each run says what changed since the last. |
| 5 · Notifications | The webhook targets setting, the body, signing, the delivery thread, `webhook_delivery` and `GET /api/v1/operator/deliveries` | AC-37. Signatures verified by an independent implementation of the specification. Rotation with two secrets. Retries against a receiver that fails, times out, asks to wait and returns 410. No redirect followed. Startup refuses a bad file. No secret in a log, a response or the ledger. | A receiver gets each run's signed summary, however long it was down, within the retry period. |
| 6 · Screens | Policy results on the report overview, and schedules, runs and deliveries on the operations screen | Journeys by keyboard alone, with axe on each new section and state. Every exchange checked against OpenAPI. No screen sets HTML from data. Pages timed on the 28-day ledger. | A reviewer sees a report's policy results, and an operator sees each schedule and delivery. |
| 7 · Interfaces | OpenAPI, CLI output, the quickstart's reviewer, the fixtures, the published schema and the long-ledger timings | The OpenAPI test, CLI output tests, the schema publishing check and the runner's policy tests | The interfaces are documented and tested. |
| 8 · Guide and end-to-end check | `tools/check_m15.py`; a `docs/m15-policy-checks.md` guide; pointers in the getting-started guide, the M6 pilot guide and the README; CI; and progress in the Phase 3 plan | `check_m15` runs the exit against the installed package and against the image. A schedule issues a report, a rule fails on the classified outbound flow, a local receiver verifies the webhook's signature, and `glineage policy check` exits 1 against the same report with JUnit that names the rule. It stops the service through one run and finds it recorded. | `check_m15` and the earlier checks pass, and CI is green. |

Step 1 comes first, because every other step reads policy results. Step 2 can then run beside step 3. Step 4 follows step 3, and step 5 follows step 4. Step 6 follows steps 1 to 5. Steps 7 and 8 come last.

**Progress, 22 December 2026.**

- **Step 1 is done.** [policies.py](../src/glineage/policies.py) holds the policy model, `register_policy`, the four rules, and the checks that `POST /api/v1/policy-checks` and `GET /api/v1/reports/{id}/policies` serve. `GET /api/v1/policies` lists policies by ID, version and environment. [Policy-1.json](../src/glineage/schemas/Policy-1.json) is the schema, published with the others.
- **Choices made in the build of step 1.**
    - **A policy's versions must rise.** A version older than the newest is refused with `409 stale_policy_version`, which names the newest. Without it, a late registration of an old version would change nothing, because the newest version is the policy, and its sender couldn't tell.
    - A rule whose label isn't on the classification list fails with the reason code `unknown_label`.
- **Step 2 is done.** [cli_policies.py](../src/glineage/cli_policies.py) adds `glineage policy validate`, `register`, `show` and `check`, with the JSON, JUnit and Markdown outputs. [examples/ci/](../examples/ci/) holds the GitHub Actions workflow and the GitLab CI job, and [test_m15_ci_examples.py](../tests/test_m15_ci_examples.py) runs their commands in bash against a service on loopback.
- **Choices made in the build of step 2.**
    - **`policy check` exits 2 while a preview is pending**, as every other command does on a `202`, and writes no result file. A failed policy exits 1.
    - `policy validate` also refuses a rule ID used twice, which the schema can't say.
    - The Markdown escapes the punctuation in each value, so a name or reason can't change the summary's layout.
    - The examples install `glineage>0.2.1`, because `glineage policy` came after `0.2.1`. They pin each action to a commit, as the repository's own workflows do.
- **Step 3 is done.** [schedules.py](../src/glineage/schedules.py) holds `register_schedule`, `close_schedule`, the runner and the scheduler thread. Migration [0015](../src/glineage/migrations/0015_policies_schedules.sql) adds `schedule_run` and `webhook_delivery`. `GET /api/v1/schedules` and `GET /api/v1/schedules/{id}/runs` read them.
- **Choices made in the build of step 3.**
    - **`startsAt` must be a whole second**, so every run time is one. The interval runs from 60 seconds to 366 days, and the settle time must be shorter than the interval.
    - **A revision's runs are those due after it was registered.** So registering a schedule whose start has passed records no missed runs for the time before it existed.
    - **Lateness is measured from when a run fell due to when its report was issued**, not to when it was claimed. A run that waits for projection after its claim is late too, which is what its readers see.
    - **Revisions must rise, and a closed schedule takes no new revision.** An older revision gets `409 stale_schedule_revision`, and a revision of a closed schedule gets `409 schedule_closed`.
    - A run that fails is tried again a minute later, three times at most, while it is the newest due. A claim whose worker stopped before a newer run fell due is recorded as missed, with the code `abandoned`.
- **Step 4 is done.** Each run stores its policy results and its changes since the schedule's previous report, and `GET /api/v1/reports/{id}/policies` serves a scheduled report's stored results.
- **Choices made in the build of step 4.**
    - A finding has changed when its reason, its reason code or its agreement revision differs.
    - **A late run counts itself among the late runs since the previous report**, so its webhook says that it was late.
    - **A run checks and compares the report it has just issued without reading it back, and keeps that report's findings**, in `schedule_run.findings`. The next run compares with them, not with the previous report. A report with a stated week's window is 72 MB on the 28-day ledger, and reading two back added a quarter to each run's time. A test shows that the kept findings and results are those the stored report gives.
    - `GET /api/v1/reports/{id}/policies` serves a scheduled report's stored results without reading the report.
- **Step 5 is done.** [webhooks.py](../src/glineage/webhooks.py) reads the targets file, signs and sends each webhook, and retries it. `GET /api/v1/operator/deliveries` and `glineage operator deliveries` list deliveries. [test_m15_webhooks.py](../tests/test_m15_webhooks.py) verifies signatures with code written from the specification, and covers rotation, each kind of retry, redirects, startup refusals and secrets.
- **Choices made in the build of step 5.**
    - **A `Retry-After` header can lengthen a wait, never shorten it**, and the longest wait is a day. So a receiver can't make the service retry faster than the schedule.
    - A run that names a target the configuration lacks records that delivery as failed when it queues it, with the code `target_not_configured`.
    - Each worker leases due deliveries with `FOR UPDATE SKIP LOCKED`, so several workers send each webhook once.
- **Step 6 is done.** [policies.tsx](../ui/src/screens/policies.tsx) adds the report overview's **Policies** section, the operations screen's **Schedules** and **Webhook deliveries**, and a page of a schedule's runs. [policies.spec.ts](../ui/e2e/policies.spec.ts) runs each by keyboard alone, with axe on each section and state.
- **Choices made in the build of step 6.**
    - **The operations screen shows schedules only with `graph:read`**, which the schedule reads need, as reports do. An operator without it sees why.
    - **A schedule's runs have a page of their own**, `/schedules/{id}`, linked from the operations screen and from each scheduled report.
    - A preview's checks send the page's report end and checkpoint, so each reads the report the page shows.
    - The pages set the marks `glineage:policies-shown`, `glineage:schedules-shown`, `glineage:deliveries-shown` and `glineage:runs-shown` for timing.
    - **The browser tests' service is seeded in process before it starts**, on a clock the seed sets, by `seed_policies` in [interface_scenario.py](../tools/interface_scenario.py). A schedule only runs after its registration, so a service on the real clock couldn't show a missed or late run. The seed closes its schedule after the 13:00 run, so the service's own scheduler has nothing to do while the tests read.
- **Step 7 is done.** OpenAPI documents the routes, the command kinds, the results and the webhook's body. The interface tests check every exchange against it. The quickstart's `reviewer` and the pilot's register reviewer gain `policy:write` and `report:issue`. The CLI gains `glineage schedule show` and `schedule runs`. `tools/long_ledger.py --policies N` times the checks and scheduled runs, and the new pages too with `--browser`.
- **Choices made in the build of step 7.**
    - **Paged reads name the next page's cursor `cursor`**, as every earlier list does.
    - **`report:issue` is now a registry write grant**, because it registers schedules. So [M13's check route](m13-stewardship.md) accepts an issuer, and refuses each command it may not send. Its test now says so.
    - The conformance tests count no checkpoint for an issue step, because issuing records nothing in the ledger.
    - The pilot's auth example gives its register reviewer the two grants, rather than adding a principal, so one person writes a policy and schedules it, as [design choice 17](#design-choices) has the quickstart's reviewer do.
    - **The long ledger's schedule is hourly**, not daily, so each sample is one run, beside its window issued by hand. It is closed once timed, so a service started on the ledger to time pages has no run to issue.
- **Step 8 is done.** [check_m15](../tools/check_m15.py) runs AC-36 with the CLI and the GitLab example's commands, AC-37 from the schedule's runs, its deliveries and the receiver's signature checks, and the browser scenes. It passes locally, as do `check_m1` to `check_m4`, `check_m7` to `check_m10` and `check_m12` to `check_m14`. CI ran it after `check_m14` in both jobs on the merge to main, and passed, with `check_marquez`, which wasn't run locally. M15 took the service job past its 15-minute limit, so the limit is now 25 minutes. The [M15 guide](m15-policy-checks.md) covers policies, checks, schedules and webhooks, and the README, the getting-started guide and the M6 pilot guide point to it.
- **On the 28-day ledger**, as the [M15 guide's timings](m15-policy-checks.md#timings) list:
    - A check of an issued report took 6 ms at p95. A preview's check took 0.97 times the preview, and a scheduled run 1.02 times issuing its window, so each meets its budget. Before runs kept their findings, a run took 1.26 times.
    - A rebuild took 561 s, within the proposed 30 minutes.
    - **Two pages miss the proposed 2 s at p95**, though each opens within 4 s the first time. A report with a stated week's window is 72 MB, and its page takes about 2.9 s, whichever issued it. The same environment's report with no window stated opens in 45 ms. A preview's page takes 2.6 s, because it checks its policies after its report shows, which evaluates the preview again. On 23 December 2026 the product owner kept that check on opening the page, as built, because the report itself shows as fast as before M15. Every other new page opens within 50 ms.

## Acceptance

| Criterion | What M15 closes |
| --- | --- |
| AC-36 · Check a policy in CI against three reports: a compliant one, one with an undeclared outbound flow of personal data, and one whose coverage can't support a rule. | All of it |
| AC-37 · Schedule a report and stop the service through one scheduled run. Then let a policy fail while the webhook receiver is unavailable. | All of it |

**Quality gates.**
- All existing tests pass, along with the new M15 tests.
- `check_m1` to `check_m4`, `check_m7` to `check_m10`, `check_m12` to `check_m15` and `check_marquez` pass, and CI is green on the merge to main.
- On the 28-day ledger, a policy check of an issued report meets the report budget of 2,000 ms at p95. A check of a preview adds at most 10% to the preview's own time. A scheduled run, from claim to queued webhook, adds at most 10% to issuing its report.
- Every new section meets WCAG 2.2 AA under axe, using a keyboard alone.
- Reports issued before the upgrade don't change.

## Design choices

These choices come from this plan, not from the Phase 3 plan. The product owner confirmed them on 22 December 2026.

1. **Four built-in kinds of rule, not a rule language.** The Phase 3 plan names four rules. A language such as Rego or CEL would let teams write any rule, but each policy would then be a program to review, test and secure, and its results would be harder to explain. Built-in rules can each say why they failed, in the words the reports use. A new kind of rule can be added in a later schema version.
2. **A policy is versioned like a contract, and the newest version applies.** A changed rule then gets a new version, and results name the version they used. Older results stay explainable. A version can't be registered twice with different documents, so a version always means one document.
3. **A new grant, `policy:write`.** A policy decides when builds fail and who is told, which is a governance decision, not an operator's. The grant keeps it apart from `registry:write`, which registers endpoints and sources.
4. **Rules read one report, and boundary endpoints' registrations.** So a check gives the same result whenever it runs against the same report, in CI or on a schedule. Endpoint registrations can't change, so reading them later reads what held at the report's checkpoint. Rules over registers outside a report wait until they are needed.
5. **A row-reading rule is *unknown* when a row it selects isn't instrumented.** A finding GLineage saw is a fact, so a rule fails on it whatever the coverage. But a pass is a claim that nothing broke the rule, which only complete evidence supports. This is how M14's impact analysis treats *unaffected*.
6. **Each policy states what *unknown* counts as.** A default of `fail` would fail every build on a deployment still adding monitors. A default of `pass` would let missing evidence pass silently. Making each policy choose means someone decided.
7. **`policy check` exits 0 or 1, as the CLI does.** CI systems fail a job on any non-zero code. An error also exits 1, but writes no result files, and prints its reason. A separate code for a failed policy would differ from every other command's convention for little gain.
8. **Fixed UTC intervals, not cron.** A start time and an interval in seconds, of at least 60, cover hourly, daily and weekly reports. They have no daylight saving and no parser, and can't be read two ways. Cron expressions can follow if teams ask.
9. **Schedules need `report:issue`.** Each run issues a report as the schedule. So registering a schedule needs the grant that issuing a report needs, and the schedule records who registered it. The report records the schedule as its issuer.
10. **After an outage, only the newest due run is issued, and older ones are recorded as missed.** Issuing every missed run would send a burst of reports and webhooks, each about a window nobody is waiting on. Recording them keeps the outage visible, and a missed report can still be issued by hand.
11. **Runs are claimed by inserting a row, with a lease.** This works across workers and instances without a leader or a queue, as the projector's claim does. The lease lets another worker take a run whose worker died. Issuing's series lock means a retaken run can't issue twice.
12. **A changed finding has a different reason or agreement, not different evidence.** Observations and receipts change with every window, so comparing them would mark every finding changed. Comparing the reason and the agreement shows what people act on.
13. **Standard Webhooks, with symmetric signatures.** The specification is open, under the Apache 2.0 licence, and has receiver libraries in several languages, so teams needn't write their own verifier. HMAC-SHA256 needs only the standard library. Asymmetric `v2a` signatures can follow.
14. **About three days of retries, then the delivery fails, visibly.** Three days is the specification's example, and covers a weekend outage. Retrying forever would build an unbounded queue. A failed delivery is on the operations screen, and its report is still there to read.
15. **Webhook targets and secrets are configuration, and schedules name targets.** This is the Phase 3 plan's rule, and it also means that nobody with registry access can make the service send requests to an address they choose. A target is set by whoever deploys the service.
16. **No rule change.** Policies read reports, they don't make findings, so reports keep rule version `phase2-draft-2`.
17. **The quickstart's reviewer writes and schedules policies.** The Phase 3 plan's governance reviewer is "told when a policy fails". Giving the M14 reviewer both grants lets the guide show the whole journey as one person. A deployment can split the grants.
18. **The standard library sends webhooks.** The service gains no HTTP client dependency. Each delivery is one POST with a timeout, which `urllib` does, as the CLI already does.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Policy checks are mistaken for enforcement | People expect GLineage to stop flows, which it can't | A check reports results and can fail a build. The guide says that GLineage never blocks a flow. |
| A rule passes because GLineage never saw the flow | A governance reviewer trusts a pass that rests on missing monitors | Row rules are *unknown* without instrumented coverage. The edge coverage rule fails on a low share. The guide shows the two together. |
| Unknown rules fail every build | Teams set `unknown` to `pass` and stop looking | Each unknown names the row and coverage behind it, so teams see what to monitor. Results list unknown rules even when they pass. |
| Several instances issue the same run | Duplicate reports and webhooks | Runs are claimed by key, with a lease, and issuing is idempotent per series and checkpoint. Step 3 tests two services on one database. |
| A webhook secret leaks | Anyone can forge notifications | Secrets live in a mounted file, never in the ledger, a response or a log, and a test keeps it so. Rotation with two secrets needs no downtime. |
| A webhook URL reaches an internal service | The service becomes a way into the network | Only configuration names URLs, and only HTTPS. Redirects aren't followed. |
| An outage sends a burst of webhooks | Receivers and people are flooded | Only the newest due run is issued. Each run sends one webhook to each target. |
| Notifications drift into a workflow tool | GLineage takes on approvals, a non-goal | Notifications report results. There is no acknowledgement, assignment or reminder. |
| "Changed" is noisy or misses changes | People stop reading the summary | Step 4 tests the comparison on report pairs built for each kind of change. The summary links to the report for the detail. |
| A schedule's report is slow on a long ledger | Runs fall behind, or slow ingest | Scheduled reports are issued on their own connection, as issuing is now. The long ledger times a run against the report budget. |
| The task session after M14 hasn't run | The screens may not match what people need | Steps 1 to 5 come first and don't depend on it. If it runs before step 6, its findings shape the screens. |

## References

- [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#m15--policy-checks-scheduled-reports-and-notifications), and AC-36 and AC-37 in its [acceptance criteria](../GLineage%20Phase%203%20Plan.md#acceptance-criteria)
- [Concept definition](../GLineage%20%E2%80%94%20Concept%20Definition.md) on policy checks
- [M9 plan](m9-classification-adoption-plan.md) on classification and supersession, and [M14 plan](m14-registers-impact-plan.md) on boundary endpoints and *unknown*
- [Standard Webhooks specification](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md), version 1.0.0
- [GitLab unit test reports](https://docs.gitlab.com/ci/testing/unit_test_reports/)
- [GitHub Actions job summaries](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#adding-a-job-summary), and [storing data with artifacts](https://docs.github.com/en/actions/tutorials/store-and-share-data)
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/)
