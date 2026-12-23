# M15 policy checks, scheduled reports and notifications · Rules a report must pass, reports on time, and word when they fail

From M15, GLineage holds the rules a team sets for its data flows, checks them in CI and on a schedule, and says when they fail:

- **Policies.** A policy is a versioned document of rules a report must pass, such as "personal data leaves only under an active agreement". GLineage checks it against an issued report, a schedule's newest report or a preview, through the API, the CLI and a CI job.
- **Schedules.** A schedule issues an environment's report at fixed UTC times, and checks its policies against each one. It records every run, including the runs it missed and the ones it issued late.
- **Notifications.** After each run, GLineage sends a signed webhook to each target the schedule names. The webhook gives the policies' results and what changed since the previous report. A delivery that fails is retried for about three days.

GLineage never blocks a flow. A check can fail a build, and a webhook can raise an alarm. The [M15 plan](m15-policy-checks-plan.md) records the design and its decisions. The [M10 guide](m10-browser-interface.md) covers sign-in and the screens that read.

## Run the end-to-end check

The check needs what [the M10 check](m10-browser-interface.md#run-the-end-to-end-check) needs: Docker, Node 26.14.0 and the interface built. Start the disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
npm --prefix ui ci
npm --prefix ui run build
(cd ui && npx playwright install chromium)
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m15.py
```

Add `--pause` to wait for **Enter** before each scene when you show the check to someone. `GLINEAGE_TEST_IMAGE` runs it against an image, as for the M10 check.

The policies run on a service of their own. A schedule runs only after its registration, so the service's database is seeded before it starts, on a clock the seed sets. The seed replays the [policy case](../conformance/policy-checks.case.json), in which a CRM sends its customer table to a bank under an agreement, and a monitor covers the export. It registers the [example policy](../examples/ci/policies/personal-data-outbound.json) and an hourly schedule that checks it and notifies two targets, one of which the configuration lacks:

- **11:00.** The run issues a report that passes, and its webhook is delivered.
- **12:00.** The customer table also leaves for a partner under no agreement. The service is stopped, so the run is missed. An issuer issues that hour's report by hand.
- **13:00.** Orders leave for the bank under a new agreement that no monitor covers. The service is back at 13:20, so the run is late. Its report fails, and the receiver refuses the webhook's first attempt and accepts its retry.

Six scenes follow:

1. **AC-36, the CLI.** `glineage policy check` checks the policy file against the three reports. The 11:00 report passes, and the check exits 0. The 12:00 report fails two rules for the partner's undeclared export, and the 13:00 report has two rules *unknown* for the unmonitored orders. Unknown counts as a failure in this policy, so both checks exit 1. Each JSON result equals the API's, and each JUnit file gives the same outcome.
2. **AC-36, the CI job.** The [GitLab example](../examples/ci/gitlab-ci.yml)'s commands run in bash against the schedule's newest report. The job fails, and keeps its JUnit file.
3. **AC-37.** The schedule's runs are the 13:00 run, issued late, the 12:00 run, missed, and the 11:00 run, issued. The 13:00 webhook was refused with 503, then delivered with the same webhook ID. The receiver checked every attempt's signature with code of its own. Each delivery to the target the configuration lacks failed, and says so.
4. **The reports in the browser.** A reader opens each report. The scheduled report shows the results its run stored, and each unknown rule's row opens by keyboard. The report issued by hand, and a preview, show the policy checked when the page opens.
5. **Operations.** An operator sees both schedules, with the hourly schedule's missed and late runs, its runs page, and every delivery. The status filter leaves the failed deliveries. An operator without `graph:read` sees the deliveries, and is told why the schedules aren't shown.
6. **The contract.** Every API exchange the pages made matches OpenAPI.

Every browser test moves by keyboard alone, runs axe's WCAG 2.2 AA rules on each new section and state, and fails on a breach of the Content Security Policy.

## Policies

A policy is a JSON document with an ID, a version, the environments it applies to, what *unknown* counts as, and its rules. This is the example in [examples/ci/policies/](../examples/ci/policies/personal-data-outbound.json):

```json
{
  "policyId": "personal-data-outbound",
  "policyVersion": 1,
  "title": "Personal data leaves only under an active agreement",
  "environments": ["production"],
  "unknown": "fail",
  "rules": [
    {"ruleId": "no-undeclared-personal-outbound", "kind": "no_findings", "codes": ["undeclared_flow", "expired_but_flowing"],
     "minimumClassification": "personal", "boundary": "outbound"},
    {"ruleId": "edge-coverage", "kind": "edge_coverage", "minimum": 0.5},
    {"ruleId": "current-pins", "kind": "current_pins", "maxDays": 30},
    {"ruleId": "outbound-authority", "kind": "outbound_authority", "minimumClassification": "personal"}
  ]
}
```

A policy without `environments` applies to every environment. It has up to 50 rules, each with an ID of its own. Its schema is [`Policy.json` version 1](https://arrufus.github.io/glineage/spec/policy/1/Policy.json), which the CLI also carries.

| Kind | Fails when | *Unknown* when |
| --- | --- | --- |
| `no_findings` | A selected row has one of the rule's `codes`. `minimumClassification` selects rows whose dataset ranks at or above a label on the classification list. `boundary`, `outbound` or `inbound`, selects rows whose consumer or provider is a boundary endpoint of that direction. Agreement-level findings count only when the rule selects by neither, because they name no dataset. | No selected row fails, and a selected row's coverage is neither instrumented nor harvested |
| `edge_coverage` | The share of the report's edges that are instrumented or harvested is below `minimum`, from 0 to 1. From M16, `levels` names the levels that count, such as `["instrumented"]`. | The report has no edges |
| `current_pins` | An agreement in the report pins a contract version superseded more than `maxDays` before the report end, as its `version_lag` finding records | Never |
| `outbound_authority` | A row whose consumer is an outbound boundary endpoint has no active agreement at the report end. `minimumClassification` can select the rows too. | No selected row fails, and a selected row's coverage is neither instrumented nor harvested |

A rule that reads rows can only judge the edges GLineage observes. So a selected row whose coverage is silent or unobserved makes a passing rule *unknown*, because some of its movement may not have reached GLineage. A flow GLineage never observed is in no rule, which is why a policy should pair its rules with an `edge_coverage` rule. A label that the classification list doesn't hold makes its rule fail, with the reason, so a renamed label can't quietly pass.

A policy fails when any rule fails. When `unknown` is `fail`, an *unknown* rule fails the policy too. When it is `pass`, the policy passes and lists its unknown rules. Every policy states which, because neither is a safe default.

**Registering.** `glineage policy register FILE` sends the document as a `register_policy` command, which needs `policy:write`. The command's ID comes from the document, so sending an unchanged file again returns its original receipt. Each version must be newer than the newest registered, or the service refuses it with `409 stale_policy_version`, which names the newest. A registered version with a different document gets `409 policy_version_conflict`. The newest version is the policy.

**Validating.** `glineage policy validate FILE...` checks documents against the schema without the service, so a pull request can check a policy before anyone registers it. It also refuses a rule ID used twice.

## Checking a policy

`POST /api/v1/policy-checks` needs `graph:read` and records nothing. It takes a policy and a report:

- **The policy:** `policyId`, at its newest version or the `policyVersion` named, or `policy`, a whole document, which is validated as `register_policy` would validate it
- **The report:** `reportId`, an issued report, `scheduleId`, the schedule's newest report, or `preview`, a report request with `reportEnd`, `environment`, `lookbackSeconds` and `minCheckpoint`

The result names the policy and the report, the outcome, the counts, and each rule's result with its reason and the items behind it. A rule lists up to 100 rows, agreements or pins, and `itemCount` gives them all. A policy that doesn't apply to the report's environment gets `422 policy_not_applicable`. An unknown policy, report or schedule gets `404`, and a preview that projection hasn't reached gets `202`.

`GET /api/v1/reports/{id}/policies` gives a report's results. For a scheduled report, they are what its run stored and sent. For any other report, they are the policies that apply to its environment, checked now.

`glineage policy check` sends the same request:

```sh
glineage policy check personal-data-outbound --schedule production-daily
glineage policy check --file policies/personal-data-outbound.json --report 6f1c…
glineage policy check personal-data-outbound --preview --at 2027-01-04T06:00:00Z --environment production
```

It prints each rule's result and the items behind it. It exits 0 when the policy passes and 1 when it fails, and 2 when a preview is still pending. Three options write the result:

- `--json-output FILE`: the API's response
- `--junit FILE`: JUnit XML, with a test suite for the policy and a test case for each rule. A failed rule is a `failure`. An *unknown* rule is a `failure` of type `unknown` when the policy's `unknown` is `fail`, and `skipped` when it is `pass`. So the JUnit file gives the outcome the JSON gives.
- `--summary FILE`: Markdown, appended, as GitHub's `$GITHUB_STEP_SUMMARY` expects

An error, such as a service that can't be reached, also exits 1, but writes no result file. A job can tell an error from a failure by the files it kept.

## In CI

[`examples/ci/`](../examples/ci/) holds a [GitHub Actions workflow](../examples/ci/github-actions.yml) and a [GitLab CI job](../examples/ci/gitlab-ci.yml). Each installs `glineage`, validates the repository's policy files in `policies/`, and checks each file against a schedule's newest report. So a change to a policy is checked in its pull request, before anyone registers it.

Each reads three settings from the CI system: `GLINEAGE_URL`, `GLINEAGE_TOKEN`, a token whose principal has `graph:read`, and `GLINEAGE_SCHEDULE`. GitHub has no built-in JUnit display, so the workflow appends the Markdown summary to the job's summary, and keeps the JSON and JUnit files as an artifact. GitLab reads the JUnit files, and shows a failed rule on the merge request and in the pipeline's **Tests** tab. Both keep the files when a check fails. Neither uses a third-party action. A test runs both examples' commands against a test service, so they keep up with the CLI.

`glineage policy` arrived after `0.2.1`, so the examples install a later version.

## Schedules

A schedule is a `register_schedule` command, sent with `glineage registry send FILE`:

```json
{"version": 1, "commandId": "production-daily-1", "kind": "register_schedule", "data": {
  "scheduleId": "production-daily", "revision": 1, "environment": "production", "lookbackSeconds": 604800,
  "startsAt": "2027-01-04T06:00:00Z", "intervalSeconds": 86400, "settleSeconds": 900,
  "policies": ["personal-data-outbound"], "notify": ["governance"]}}
```

It runs at `startsAt`, a whole second, and every `intervalSeconds` after, from 60 seconds to 366 days, in UTC. Each run issues the report whose end is the run's time, after waiting `settleSeconds`, 900 by default and less than the interval, so events sent just after that time arrive first. Each run checks the schedule's policies, each at its newest version, which must apply to the schedule's environment. Registering and closing need `report:issue`, because each run issues a report on the schedule's behalf.

**The window.** `lookbackSeconds` is optional, as in any report request. Without it, each row reads its agreement's cadence window, or a week for an edge no agreement covers. A stated lookback applies to every row, and each row lists every observation in it, so a long lookback makes a large report. On the 28-day ledger, a report of the busiest environment's 60 edges is 0.5 MB with no lookback stated, and 72 MB with a week stated. The larger report takes about 3 s to open in the browser. So give a schedule the window its question needs, such as the hour before each run of an hourly schedule.

At each run, the service does the following:

1. It claims the run, so no other worker or instance takes it. A claim lasts ten minutes, and another worker takes the run if its worker stops.
2. It issues the report under the schedule's own principal, `schedule:production-daily`, which the report records as its issuer. The report is an ordinary issued report.
3. It checks the schedule's policies against the report.
4. It compares the report with the schedule's previous report.
5. It stores the run's results, and queues a webhook for each target the schedule names.

**Late and missed runs.** A run is due `settleSeconds` after its time. One issued more than another `settleSeconds` after it fell due is late, and records its delay. When a newer run is already due, the service records the older one as missed, with no report, and issues only the newest. So an outage is never skipped silently, and a long one doesn't send a burst of webhooks. The next webhook lists the runs missed and late since the previous report, counting itself when it is late. A missed report can still be issued by hand with `glineage report issue --at`.

**Changes.** A run compares its report with the schedule's previous issued report, finding by finding, as finding history keys them:

- **New:** in this report, not the previous one
- **Withdrawn:** in the previous report, not this one. Each says whether its edge is still in the report.
- **Changed:** in both, with a different reason or reason code, or under a different agreement revision

Observations, receipts and counts change with every window, so they aren't changes. A schedule's first report lists all its findings as new.

**Revisions and closing.** A new revision replaces the schedule from its registration, and keeps its runs. Its revision must be newer than the newest. Each revision runs from the first run due after it was registered. `close_schedule` ends the schedule at its `effectiveAt`, or when received, and runs at or after it don't happen. A closed schedule takes no new revision.

**Reading schedules.** Under `graph:read`, `GET /api/v1/schedules` lists each schedule's current revision, closure, next run, last run, and its missed, failed and late runs. `GET /api/v1/schedules/{id}/runs` pages through its runs, newest first. `glineage schedule show [SCHEDULE_ID]` and `glineage schedule runs SCHEDULE_ID` print them.

## Webhooks

**Targets are configuration.** `GLINEAGE_WEBHOOKS_FILE` names a JSON file, mounted read-only as the auth file is:

```json
{"targets": [
  {"name": "governance", "url": "https://hooks.example.com/glineage",
   "secretFile": "/etc/glineage/webhooks/governance.secret",
   "previousSecretFile": "/etc/glineage/webhooks/governance-old.secret"}
]}
```

A schedule names targets, never URLs, so no registry record holds an address or a secret, and nobody who can send registry commands can direct the service's requests. URLs must be HTTPS, apart from loopback addresses for tests, with no credentials. Each secret file holds `whsec_` followed by 24 to 64 random bytes in Base64. To make one:

```sh
python3 -c 'import base64, os; print("whsec_" + base64.b64encode(os.urandom(32)).decode())' > governance.secret
```

Startup stops on a bad file, naming the problem but never a secret. Without the setting, schedules still run, and each delivery fails as unconfigured. A run that names a target the file lacks records a failed delivery that says so.

**Signing.** Each webhook is signed as [Standard Webhooks](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md) 1.0.0 specifies, so its libraries can verify it:

- `webhook-id`: the delivery's ID, the same on every attempt, so a receiver can drop repeats
- `webhook-timestamp`: the attempt's Unix time in seconds
- `webhook-signature`: `v1,` and the Base64 HMAC-SHA256, under the secret's bytes, of the ID, the timestamp and the body, joined by full stops

While a receiver rotates its secret, set `previousSecretFile`. Each webhook then carries both signatures, separated by a space, and either verifies it. A receiver that doesn't use a library can verify a webhook like this:

```python
import base64, hashlib, hmac

def verified(secret, headers, body):
    key = base64.b64decode(secret.removeprefix("whsec_"))
    signed = f"{headers['webhook-id']}.{headers['webhook-timestamp']}.".encode() + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    return any(hmac.compare_digest(expected, item.split(",", 1)[1])
               for item in headers["webhook-signature"].split() if item.startswith("v1,"))
```

It should also refuse a timestamp more than a few minutes from its own clock.

**The body.** `type` is `glineage.schedule.run`, `timestamp` is the report's issue time, and `data` holds:

- the schedule, its revision and environment, and the run time
- the report's ID, end, checkpoint and issue time, and its paths in the interface and the API
- the previous report's ID
- the runs missed and late since the previous report
- each policy's outcome, with its failed and unknown rules and up to 20 of their items each
- the new, changed and withdrawn findings, up to 20 of each, with their full counts
- a summary of a few lines, such as "Policy personal-data-outbound version 1 failed: 0 failed, 2 unknown and 2 passed."

The body links to the report rather than copying its evidence, so it stays near the specification's guidance of 20 KB. Its schema is `WebhookScheduleRun` in [the OpenAPI contract](../contracts/openapi.yaml).

**Retries.** A 2xx response delivers. Anything else, or no response within 15 seconds, is tried again after 5 seconds, 5 minutes, 30 minutes, 2 hours, 5 hours, 10 hours, 14 hours, 20 hours and 24 hours, with jitter, for about three days. A `Retry-After` header can lengthen a wait, up to a day. A 410 ends the delivery as *gone*. Redirects aren't followed. After its last attempt, a delivery fails, and its report can still be read.

**Deliveries.** Under `operator:read`, `GET /api/v1/operator/deliveries` pages through deliveries, newest first, by `status` and `scheduleId`. Each gives its target, its status, every attempt with its response status or error and duration, and its next attempt. `glineage operator deliveries` prints them.

Every worker runs a scheduler thread and a delivery thread beside its projector. A run is claimed once across every worker and instance, and a delivery is leased by one at a time.

## In the browser

| Page | What M15 adds | Needs |
| --- | --- | --- |
| Report | A **Policies** section. A scheduled report shows the results its run stored and sent, and links to its schedule. Any other issued report, or a preview, shows the policies that apply to its environment, checked when the page opens. Each failed or unknown rule lists its rows, which open the edge, and its agreements. | `graph:read` |
| **Operations** | **Schedules**, each with its period, its next run, its last run and its outcome, and its missed, failed and late runs. Then **Webhook deliveries**, each with its target, status, attempts, last response and next attempt, filtered by status. Schedules need `graph:read` too, and an operator without it is told so. | `operator:read` |
| Schedule runs | A schedule's runs, newest first, each with its outcome, its report, when it was issued and its delay, and its changes since the previous report | `graph:read` |

## From the CLI

```sh
glineage policy validate policies/*.json
glineage policy register policies/personal-data-outbound.json
glineage policy show
glineage policy show personal-data-outbound --version 1
glineage policy check personal-data-outbound --report 6f1c… --junit policy.xml
glineage registry send production-daily.json
glineage schedule show production-daily
glineage schedule runs production-daily
glineage operator deliveries --status failed
```

`policy show` takes `--environment` to list only the policies that apply to it. `schedule runs` and `operator deliveries` take `--cursor` for the next page, and `--json` prints the API's document.

## Upgrade

M15 adds migration `0015`, which needs no rebuild:

- `schedule_run`, a schedule's runs, and `webhook_delivery`, their deliveries. Like issued reports, they record what the service did, so a rebuild keeps them.
- Two indexes on the ledger, to read policy and schedule registrations by ID

Policies and schedules change no projected record. Rules and the scheduler read them from the ledger. Reports keep rule version `phase2-draft-2`, so reports issued before the upgrade don't change.

`policy:write` joins the permissions. `report:issue` now registers schedules as well as issuing reports, so both count as registry write grants, and [M13's check route](m13-stewardship.md) accepts both. The pilot's auth example and the quickstart's `reviewer` gain `policy:write` and `report:issue`, so one person can write a policy and schedule it. The quickstart keeps the credentials it made when it first started. To get the new grants, remove the sample's data, as [Part 1 of the getting-started guide](getting-started.md#stop-restart-or-remove-the-sample) describes, and start it again.

Set `GLINEAGE_WEBHOOKS_FILE` only once a schedule notifies a target. The [M6 pilot guide's settings](m6-pilot-readiness.md#service-settings) list it.

## Timings

`tools/long_ledger.py --hours 672 --skip-catch-up --reads 5 --browser 20 --policies 20` builds the pilot profile's 28 days. With `--policies`, it does the following:

1. It registers a policy with one rule of each kind for the busiest environment.
2. It times 20 checks of an issued report, and 20 previews, each beside a check of the same preview.
3. It registers an hourly schedule that states a week's window. It times 20 runs, each beside issuing the same window by hand, with the order alternating so neither always finds the other's pages cached.

It holds a check of an issued report to the profile's report budget of 2,000 ms at p95. It holds a preview's check, and a run, to at most 1.10 times the median of what each stands beside. It exits 1 if one misses. With `--browser`, it also times 20 opens of each new page. The proposed page targets aren't in the profile, so the tool doesn't check them, and the tables below compare them by hand: 2 s at p95, or 4 s on a first open.

On 22 December 2026, on 356,175 ledger entries, the checks and runs took:

| Timing | p50 | p95 |
| --- | ---: | ---: |
| A check of an issued report | 6 ms | 6 ms |
| A preview | 1,299 ms | 1,597 ms |
| A check of the same preview | 1,259 ms | 1,385 ms |
| A scheduled run, from claim to queued webhook | 3,315 ms | 3,551 ms |
| Issuing the same window by hand | 3,262 ms | 3,420 ms |

A check of a preview takes 0.97 times the preview, because evaluating the preview is nearly all of it. A run takes 1.02 times issuing its window. All three meet their budgets.

The new pages took:

| Page | p95 | First open |
| --- | ---: | ---: |
| A scheduled report, with its stored results | 2,850 ms | 2,622 ms |
| The same window issued by hand, with its policies checked as it opens | 3,101 ms | 3,018 ms |
| A report of the same environment with no window stated | 45 ms | 41 ms |
| A preview, with its policies checked | 2,645 ms | 2,670 ms |
| The operations screen, with schedules and deliveries | 31 ms | 25 ms |
| A schedule's runs | 20 ms | 11 ms |

Loading the interface took 81 to 121 ms before each first open. Two kinds of page miss the proposed 2 s at p95, and every page meets 4 s on a first open:

- **A report with a stated week's window** is 72 MB, as [the window](#schedules) explains. Reading it takes about 2.7 s, and the page waits for it, whichever issued it. One issued by hand then checks its policies, which reads the report again, so it is the slower of the two. The same environment's report with no window stated opens in 45 ms.
- **A preview** shows its report, then checks each policy that applies, which evaluates the preview again at the page's checkpoint. So the page takes about twice a preview, though its report shows as soon as a preview without policies would.

A rebuild took 561 s, within the proposed 30 minutes. The report, edge detail and graph pages took what they took in M14.

## What later milestones add

- **M16** harvests warehouse query history, and adds the harvested coverage level. The edge coverage rule counts harvested edges too, and the row rules treat a harvested row as covered. The [M16 guide](m16-harvesters.md#policies) covers both.
- Rules over registers outside one report, such as the transfer register across environments, can follow when they are needed.
