# GLineage stakeholder demonstration in the browser

GLineage shows which data shares between teams are covered by an agreement. It works from the OpenLineage events that pipelines already emit, and it says when the evidence is strong enough to conclude that an agreed share has stopped moving. This guide runs a 35-minute demonstration on one laptop, with stakeholders watching the browser interface.

The packaged quickstart runs the service in Docker. Pipelines, monitors and stewards still act from scripts, as they would in practice, so you send their events and commands from your terminal. Everything stakeholders read, they read in the browser. All data is fictional: a CRM store supplies datasets to a Billing application.

The browser tests run these six scenes against the packaged image in CI. They send the same requests through the API that the scripts here send through the CLI. The [MVP demonstration](mvp-stakeholder-demo.md) is the terminal version this guide replaces.

## Run of show

| Scene | Minutes | What stakeholders see | Acceptance criteria |
| --- | --- | --- | --- |
| [1](#scene-1--the-sample-report-tells-governed-dormant-and-unverified-apart) | 4 | A report with a governed, a dormant and an unverified agreement, its coverage, and its graph. | AC-01, AC-04, AC-11 |
| [2](#scene-2--a-repaired-gap-turns-unverified-into-dormant) | 5 | A monitor repairs a recorded gap. The reissued report says *dormant*, the original still says *unverified*, and the finding's history links them. | AC-04, AC-15, AC-26 |
| [3](#scene-3--an-ordinary-pipeline-run-becomes-evidence) | 6 | An ordinary OpenLineage run appears as an undeclared flow, traced to the run. Retries are recognised, and the pipeline's credential reads nothing. | AC-01, AC-07, AC-08, AC-24 |
| [4](#scene-4--recording-the-agreement-after-the-fact) | 6 | A backdated agreement turns the flow *governed*. Both reports remain, and the agreement shows who recorded it. | AC-02, AC-15, AC-26 |
| [5](#scene-5--operating-it) | 5 | Status, a quarantined submission, raw retention and a rebuild that reproduces the graph. | AC-07 |
| [6](#scene-6--a-policy-checked-in-ci-and-on-a-schedule) | 5 | A policy fails the sample report from the terminal, as a CI job would, and every report shows the policy's result. A schedule issues a report on time and keeps that result with it. | AC-36 and AC-37, in part |
| Questions | 4 | [Common questions](#questions-stakeholders-ask) and [limits](#limits-and-decisions-before-the-pilot). | |

AC-01 to AC-15 are in the [product specification](../GLineage%20Product%20Specification.md#acceptance-criteria), AC-24 to AC-28 in the [Phase 2 plan](../GLineage%20Phase%202%20Plan.md), and AC-36 and AC-37 in the [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#acceptance-criteria).

## How GLineage works

```mermaid
flowchart LR
  pipelines["Pipelines<br/>Airflow and other OpenLineage producers"] -- "run events" --> ingest["Authenticated ingest<br/>validates and returns a receipt"]
  monitors["Monitors"] -- "heartbeats, checkpoints,<br/>gaps and repairs" --> ingest
  people["Stewards and operators"] -- "endpoints, agreements,<br/>monitoring scopes" --> registry["Registry"]
  ingest --> ledger[("Append-only ledger")]
  registry --> ledger
  ledger --> projector["Projector<br/>graph and coverage"]
  projector --> reconcile["Reconciliation at report end T<br/>and ledger checkpoint K"]
  reconcile --> reports["Immutable reports<br/>and finding history"]
  reports --> browser["Browser interface<br/>and CLI"]
```

Every write is appended to a ledger and acknowledged with a receipt. The projector turns the ledger into a graph of observed shares and the coverage evidence behind them. A report evaluates that graph at a chosen end time and ledger checkpoint, then is stored unchanged. The browser reads the same API as the CLI.

| Term | Meaning |
| --- | --- |
| Endpoint | A system or data store owned by a team, such as `store://quickstart-crm` or `app://quickstart-billing`. |
| Edge | One dataset moving from a provider endpoint to a consumer endpoint. |
| Observation | Confirmed movement on an edge, linked to the run events that prove it. |
| Agreement | A versioned declaration that a provider may share selected datasets with a consumer, from an effective time. |
| Monitoring scope | A monitor's responsibility for a provider, direction, datasets and counterparties. |
| Checkpoint, gap, heartbeat | A checkpoint attests that delivery evidence is complete for a period. A gap records a period in doubt. A heartbeat shows the monitor is alive. |

Each edge in a report has one primary finding, the first that applies in this order. The graph colours each line by it.

| Order | Finding | Meaning |
| --- | --- | --- |
| 1 | Claim mismatch | An event names an agreement that does not apply to it. |
| 2 | Expired but flowing | Data moved after its agreement lapsed. |
| 3 | Undeclared flow | Data moved with no agreement. |
| 4 | Out-of-scope attributes | Data moved attributes the agreement doesn't permit. |
| 5 | Drift | Cadence, volume or schema fell outside the agreement. |
| 6 | Version lag | The agreement pins a contract version the provider has superseded. |
| 7 | Dormant agreement | Complete coverage proves nothing moved through the stated time. |
| 8 | Unverified agreement | Nothing was seen, and the evidence cannot prove absence. |
| 9 | Governed flow | Data moved under an effective agreement. |

The demonstration shows undeclared, dormant, unverified and governed. The browser tests show the rest, and the [M8 guide](m8-contract-checks.md) and [M9 guide](m9-classification-adoption.md) show the contract findings, classification and adoption.

## Prepare

Before stakeholders join, start the service and install the CLI. Then load the script helpers into the terminal you will present from, and open the browser.

### Where things run

```mermaid
flowchart LR
  terminal["Your terminal<br/>glineage CLI and curl,<br/>acting as pipeline, monitor and steward"] -- "HTTP on 127.0.0.1:8088" --> api["GLineage API and interface<br/>(Docker)"]
  browser["Your browser<br/>127.0.0.1:8088/ui/"] -- "same origin" --> api
  api --> db[("PostgreSQL<br/>(Docker)")]
```

Everything the demo creates lives under `.glineage-local/`, which git ignores. The CLI's Python environment is in `.glineage-local/venv`, and the quickstart credentials and command files are in `.glineage-local/demo`.

**You need:**
- Docker with Compose, [uv](https://docs.astral.sh/uv/), `zsh` or `bash`, `curl` and `uuidgen`
- a current Chrome, Edge, Firefox or Safari

Run every step from the project folder. The quickstart uses ports 8088 and 55450. If those are taken, set `GLINEAGE_QUICKSTART_PORT` and `GLINEAGE_QUICKSTART_DB_PORT` before step 1 and keep them set in the same terminal.

1. Start the service. The first build takes a few minutes, because it also builds the interface, and later runs reuse the cache. The log keeps the ID of the sample report for scene 1.

    ```sh
    mkdir -p .glineage-local/demo
    ./quickstart | tee .glineage-local/demo/quickstart.log
    ```

2. Copy the credentials the quickstart generated to your machine. This is the last Docker command until you reset.

    ```sh
    docker compose -f compose.quickstart.yaml -p "${GLINEAGE_QUICKSTART_PROJECT:-glineage-quickstart}" \
      cp glineage:/var/lib/glineage/auth.json .glineage-local/demo/auth.json
    chmod 600 .glineage-local/demo/auth.json
    ```

3. Install the CLI from this project folder into its own Python 3.12 environment. Do this once, and again after you update the project, so the CLI has the newest commands.

    ```sh
    uv venv --python 3.12 .glineage-local/venv
    uv pip install --python .glineage-local/venv/bin/python .
    ```

4. Paste the helpers.
    - `lineage` runs the CLI as one of the quickstart's roles.
    - `send` posts an OpenLineage event as a pipeline would, and `resend` posts the saved COMPLETE event again.
    - `caught_up` waits until the projection has reached a checkpoint, so what you show next includes what you just sent.
    - The rest read times and values for later commands.

    The first line removes any shell aliases with the same names.

    ```sh
    unalias lineage ago field interruption_of caught_up send resend 2>/dev/null
    DEMO="$PWD/.glineage-local/demo"
    PY="$PWD/.glineage-local/venv/bin/python"
    export GLINEAGE_URL="http://127.0.0.1:${GLINEAGE_QUICKSTART_PORT:-8088}"

    lineage()   { "$PY" -m glineage.cli --auth-file "$DEMO/auth.json" --principal "$@"; }
    ago()       { "$PY" -c "import sys, datetime as d; print((d.datetime.now(d.timezone.utc) - d.timedelta(minutes=int(sys.argv[1]))).strftime('%Y-%m-%dT%H:%M:%SZ'))" "$1"; }
    field()     { "$PY" -c "import json, sys; print(json.load(sys.stdin)[sys.argv[1]])" "$1"; }
    interruption_of() { "$PY" -c "import json, sys; print(next(r for r in json.load(sys.stdin)['rows'] if r['edge']['dataset']['name'] == sys.argv[1])['coverage']['interruptions'][0]['receiptId'])" "$1"; }
    caught_up() { lineage reader --json report preview --min-checkpoint "$1" > /dev/null && echo "Projected through checkpoint $1"; }

    PRODUCER=$("$PY" -c "import json, sys; print(next(t for t, p in json.load(open(sys.argv[1]))['tokens'].items() if p == 'producer'))" "$DEMO/auth.json")
    send()   { curl -s "$GLINEAGE_URL/api/v1/lineage" -H "Authorization: Bearer $PRODUCER" -H "Content-Type: application/json" --data-binary @-; echo; }
    resend() { send < "$DEMO/complete.json"; }

    SAMPLE=$(grep -o 'Sample report [0-9a-f-]*' "$DEMO/quickstart.log" | cut -d' ' -f3)
    ANCHOR=$(lineage reader --json report show "$SAMPLE" | field reportEnd)
    echo "Sample report $SAMPLE ends at $ANCHOR"
    ```

5. Open `http://127.0.0.1:8088/ui/` in the browser, using your port if you changed it. The **Development sign-in** lists the quickstart's roles. Zoom the page so the back row can read it.

The quickstart created one credential per role. Each step names the role it acts as, in the terminal or in the browser. To change role in the browser, choose **Sign out**, then the role.

| Role | Can do | Sees in the browser |
| --- | --- | --- |
| `reader` | Read the graph, agreements, contracts, evidence, registers and reports | Reports, Graph, Agreements, Contracts, Datasets, Transfers |
| `reviewer` | Read what `reader` reads, export the registers, register policies, and issue reports and schedules | What `reader` sees, Issue a report, and **Export CSV** and **Export JSON** on the registers |
| `issuer` | Issue immutable reports, and not read them | Issue a report |
| `operator` | Register endpoints, mappings, sources and scopes, accept what discovery suggests, and read operational status | Operations, Discovery |
| `maintainer` | Read quarantine diagnostics, correct evidence, rebuild the projection and remove raw payloads | Diagnostics |
| `producer` | Send run events for the billing pipeline's source, and nothing else | Nothing to show |
| `airflow` | Send run events for a second source, `quickstart-airflow`, which the [M5 release check](m5-release.md#reproduce-release-qualification) registers for a live Airflow run. The demonstration doesn't use it. | Nothing to show |
| `monitor` | Send heartbeats, checkpoints, gaps and repairs for the CRM scopes | Nothing to show |
| `steward` | Act for the CRM team: draft, propose, activate, amend, suspend and terminate its agreements, supersede its contract versions, and override classification | What `reader` sees, Awaiting, and each of those actions where it applies |
| `billing-steward` | Act for the Billing team: draft and propose agreements, which only the CRM team can activate | What `reader` sees, Awaiting, and **Draft an agreement** and **Propose a revision** |

The browser holds its sign-in in memory only. Reloading a page, or typing an address, signs in again and then returns to that page.

**Rehearse from a fresh start.** Scenes 4 and 6 use fixed command IDs, so a second run on the same data receives a conflict. To reset, delete the quickstart's data and the demo files, then repeat steps 1, 2, 4 and 5. The CLI environment from step 3 stays. IDs and times will differ from those here.

```sh
docker compose -f compose.quickstart.yaml -p "${GLINEAGE_QUICKSTART_PROJECT:-glineage-quickstart}" down -v
rm -rf .glineage-local/demo
```

## Scene 1 · The sample report tells governed, dormant and unverified apart

**In the browser**, as `reader`:

1. **Reports** lists one issued report. Open it by its report end.
2. The report shows three edges from `store://quickstart-crm` to `app://quickstart-billing`:
    - `crm.customers` is a *governed flow*
    - `crm.invoices` is an *unverified agreement*
    - `crm.renewals` is a *dormant agreement*

   **Coverage** counts 3 edges, 1 instrumented, and shows **Low edge coverage**.
3. Open the `crm.renewals` edge. **Coverage** gives **Complete through**, an hour before the report end, and **Pending** for that last hour.
4. Go back and choose **Show this report as a graph**. One line joins the two endpoints, coloured by the highest-precedence finding on its three edges. The table below lists all three.

**Say:**

- "One command built the service, created scoped credentials, sent an ordinary pipeline run, recorded three agreements and issued this report."
- "Customers is **governed**: data moved, and an agreement was in force when it moved."
- "Renewals is **dormant**. The CRM monitor attested that it had every delivery for four hours, and there were none. GLineage says how far that proof goes and marks the last hour as still pending."
- "Invoices is **unverified**. The monitor reported a missing hour, so GLineage won't call it idle. It doesn't guess."
- "Coverage counts endpoints and edges separately. 'Low edge coverage' appears even when nothing is wrong, so a clean report is never mistaken for full visibility."
- "The graph and its table say the same thing. The table is there for anyone who can't use the drawing."

## Scene 2 · A repaired gap turns unverified into dormant

**In the terminal**, the monitor records a repair that references the gap:

```sh
GAP=$(lineage reader --json report show "$SAMPLE" | interruption_of crm.invoices)
cat > "$DEMO/repair.json" <<EOF
{"commandId": "demo-invoices-repair", "kind": "repair", "scopeId": "crm.invoices",
 "supersedesReceiptId": "$GAP", "reason": "The source re-sent the missing hour"}
EOF
caught_up "$(lineage monitor --json coverage repair "$DEMO/repair.json" | field checkpoint)"
echo "$ANCHOR"
```

**In the browser:**

1. Sign out, and sign in as `issuer`. **Issue a report** is the only screen. Enter the report end the terminal printed and choose **Issue**. The screen gives the new report's ID and says the issuer can't read it.
2. Sign out, and sign in as `reader`. **Reports** now lists two reports for the same report end. Open the newer one. `crm.invoices` is a *dormant agreement*, and **Coverage** counts 2 instrumented edges.
3. Open the older, sample report. `crm.invoices` is still *unverified*. Open its edge, then **History of this finding**. It was issued in the sample report and withdrawn in the new one.

**Say:**

- "The repair is a new record that references the gap. Nothing was edited or deleted."
- "Issuing and reading are separate grants. The issuer made the report and can't read it."
- "The report for the same moment now says *dormant*, and coverage rose from one instrumented edge to two."
- "The original report is unchanged, and the history links the finding to its withdrawal."

## Scene 3 · An ordinary pipeline run becomes evidence

**In the terminal**, a pipeline sends the events an Airflow task sends through its standard OpenLineage HTTP transport, with no GLineage-specific fields. The run reads a dataset nobody has agreed to share. Its COMPLETE event is sent four times, as retries would.

```sh
RUN=$(uuidgen)
send <<EOF
{"eventType": "START", "eventTime": "$(ago 30)", "producer": "https://example.org/billing-pipeline",
 "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/\$defs/RunEvent",
 "run": {"runId": "$RUN"}, "job": {"namespace": "glineage-quickstart", "name": "billing"},
 "inputs": [{"namespace": "warehouse://quickstart", "name": "crm.payments"}], "outputs": []}
EOF
cat > "$DEMO/complete.json" <<EOF
{"eventType": "COMPLETE", "eventTime": "$(ago 25)", "producer": "https://example.org/billing-pipeline",
 "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/\$defs/RunEvent",
 "run": {"runId": "$RUN"}, "job": {"namespace": "glineage-quickstart", "name": "billing"},
 "inputs": [], "outputs": []}
EOF
resend; resend; resend
COMPLETE=$(resend | field receiptId)
caught_up "$(resend | field checkpoint)"
curl -s "$GLINEAGE_URL/api/v1/edges" -H "Authorization: Bearer $PRODUCER"; echo
echo "$RUN"
```

Every COMPLETE returns the same receipt. The last command is refused with `forbidden`, because the pipeline's credential can't read the graph.

**In the browser**, as `reader`:

1. On **Reports**, leave **Preview a report** empty and choose **Preview**. It evaluates the report up to now, without issuing it.
2. `crm.payments` is an *undeclared flow*. Open its edge. **Observations** lists the run by the ID the terminal printed, and its evidence receipts open the normalized events.
3. Sign out, and sign in as `producer`. The interface has **Nothing to show**.

**Say:**

- "The pipeline needed no change. The input arrived on START and completion arrived later. GLineage joined them into one observation."
- "Pipelines retry. The repeated COMPLETE returned the same receipt and recorded nothing new."
- "The new share is an **undeclared flow**: data moved, but no agreement covers it. Every finding leads back to the events behind it."
- "The pipeline's credential can write lineage for its own jobs. It can't read the enterprise graph, through the API or in the browser."

## Scene 4 · Recording the agreement after the fact

Teams often approve a share elsewhere and record it later.

**In the terminal**, choose a report end:

```sh
REPORT_T=$(ago 0); echo "$REPORT_T"
```

**In the browser**, as `issuer`, issue a report for that report end, as in scene 2.

**In the terminal**, the steward records the agreement with an effective time 40 minutes ago, before the run, and sends the activation twice:

```sh
EFFECTIVE=$(ago 40)
cat > "$DEMO/proposal.json" <<EOF
{"version": 1, "commandId": "demo-payments-propose", "kind": "propose_agreement",
 "data": {"agreementId": "crm-payments", "revisionId": "v1", "purpose": "Payment reconciliation",
          "providerId": "store://quickstart-crm", "consumerId": "app://quickstart-billing",
          "selectors": [{"namespace": "warehouse://quickstart", "name": "crm.payments"}], "validFrom": "$EFFECTIVE"}}
EOF
cat > "$DEMO/activation.json" <<EOF
{"version": 1, "commandId": "demo-payments-activate", "kind": "activate_agreement",
 "data": {"agreementId": "crm-payments", "revisionId": "v1", "effectiveAt": "$EFFECTIVE"}}
EOF
lineage steward agreement propose "$DEMO/proposal.json"
lineage steward agreement activate "$DEMO/activation.json"
caught_up "$(lineage steward --json agreement activate "$DEMO/activation.json" | field checkpoint)"
```

Both activations return the same receipt.

**In the browser:**

1. As `issuer`, issue the same report end again.
2. As `reader`, open the newest report from **Reports**. `crm.payments` is a *governed flow*. Choose **Other reports for this report end** to list both.
3. Open the older report. `crm.payments` is still an *undeclared flow*. Open its edge, then **History of this finding**: issued in the first report and withdrawn in the second.
4. Open **Agreements**, then `crm-payments`. Revision v1 is active, proposed by `steward` and activated by `steward`, effective from the backdated time.

**Say:**

- "Only someone acting for the provider's team, CRM here, can activate an agreement. The consumer can propose terms but cannot activate them."
- "The activation was backdated, and GLineage keeps both times: when it took effect and when it was recorded."
- "Sending the same activation again returned the same receipt. A CI job can retry safely."
- "For the same report end, the finding moved from *undeclared* to *governed*. The first report still says *undeclared*, and the history links the two."

## Scene 5 · Operating it

**In the browser**, as `operator`, **Operations** shows the version, how far projection is behind the ledger, the projector's health, ingest counts, and each monitor's freshness and invalidations.

**In the terminal**, a broken submission:

```sh
echo '{"eventType": "COMPLETE"' | send
```

It is refused with `malformed_event` and a receipt.

**In the browser**, as `maintainer`, open **Diagnostics** and look up that receipt. It shows the reason and the raw bytes that were sent.

**In the terminal**, print the address of the run's evidence from scene 3:

```sh
echo "$GLINEAGE_URL/ui/evidence/$COMPLETE"
```

**In the browser**, open that address and sign in as `reader`, which returns you to it. The evidence holds the `normalized` fields the rules read and the `original` event.

**In the terminal**, remove raw payloads, retry the event, and rebuild:

```sh
lineage maintainer operator reduce-raw --before "$(ago -1)"   # everything received until a minute from now
resend
lineage maintainer operator rebuild
```

In the browser, choose **Reports** and then the browser's **Back** button, which reads the evidence again. It keeps `normalized` and no longer has `original`. The retry returned the receipt from scene 3, and the rebuild reports `"matchesActive": true`.

**Say:**

- "Status shows the graph is current with the ledger, which monitors are live, and that the projector is healthy."
- "A broken submission isn't lost. It gets a receipt and a reason, and only an operator can see its raw bytes."
- "Evidence keeps two forms: what the rules need, and the original payload. Raw retention removed the originals, and the normalized evidence remains."
- "Even after removal, a retry of the same event is still recognised."
- "A rebuild from the ledger reproduced the live graph exactly."

## Scene 6 · A policy checked in CI and on a schedule

A governance team writes down the rules every report must pass, and wants to hear on time when one fails. GLineage still blocks nothing.

**In the terminal**, the reviewer writes a policy with two rules: no CRM data reaches Billing without an agreement, and no agreement is left unverified. They validate it, register it, and check it against the sample report from scene 1, as a CI job would:

```sh
cat > "$DEMO/policy.json" <<'EOF'
{"policyId": "crm-billing-shares", "policyVersion": 1,
 "title": "CRM data reaches Billing only under an agreement, and an idle agreement is proven idle",
 "environments": ["production"], "unknown": "fail",
 "rules": [
  {"ruleId": "no-undeclared", "kind": "no_findings", "codes": ["undeclared_flow", "expired_but_flowing"]},
  {"ruleId": "no-unverified", "kind": "no_findings", "codes": ["unverified_agreement"]}]}
EOF
lineage reviewer policy validate "$DEMO/policy.json"
lineage reviewer policy register "$DEMO/policy.json"
lineage reviewer policy check crm-billing-shares --report "$SAMPLE"; echo "Exit status $?"
```

The policy fails, and the check exits with status 1:

- `no-unverified` fails on `crm.invoices`, the unverified agreement.
- `no-undeclared` is *unknown*. No monitor covers `crm.customers`, and `crm.invoices` had a gap, so nothing shows that no undeclared data moved on them. The policy says an unknown rule fails it.

**In the terminal**, the reviewer schedules a report every two minutes that checks the policy. The first run is a minute from now. Each run waits 15 seconds for late events, then issues its report.

```sh
START=$(ago -1)   # a minute from now
cat > "$DEMO/schedule.json" <<EOF
{"version": 1, "commandId": "demo-schedule-register", "kind": "register_schedule",
 "data": {"scheduleId": "crm-billing-every-2m", "revision": 1, "environment": "production",
          "startsAt": "$START", "intervalSeconds": 120, "settleSeconds": 15, "policies": ["crm-billing-shares"]}}
EOF
lineage reviewer registry send "$DEMO/schedule.json"
lineage reviewer schedule show crm-billing-every-2m
```

**In the browser**, as `reader`:

1. Open the sample report from **Reports**. Its **Policies** section checked the policy when the page opened. It gives the same two results, and lists the rows behind each.
2. Open the newest report issued by `issuer`, from scene 4. The repair and the agreement cleared the failure. Both rules are now *unknown*, because no monitor covers `crm.customers` or `crm.payments`, so the policy still fails.
3. About 75 seconds after you registered the schedule, its first run has issued a report. Choose **Reports** again. The newest report was issued by `schedule:crm-billing-every-2m`. Open it. Its **Policies** section names the schedule and shows the results the run stored with the report.
4. Choose the schedule's name. **Schedule runs** lists the run. It was issued a few seconds after it fell due, the policy fails, and every finding is new, because there was no previous report. Another run follows every two minutes.

**Say:**

- "A policy is a versioned file of rules, kept in version control like the registry's other files. GLineage checks it against any issued report or preview, from the CLI, a CI job or the browser."
- "The check exited with status 1, so a CI job that runs it fails the build. GLineage itself still blocks nothing."
- "*Unknown* isn't a pass. Where no monitor covers an edge, GLineage can't prove that nothing undeclared moved on it. This policy counts that as a failure. Another policy could let it pass, and still list it."
- "The repair and the agreement cleared the failures. What's left is coverage: to pass, the CRM team would monitor customers and payments."
- "A schedule issues an ordinary, immutable report at fixed UTC times, under its own name, and keeps the policy's results with it. It records every run, including any it missed or issued late."
- "In a deployment, each run also sends a signed webhook with the results and what changed since the previous report. The quickstart has no receiver, so the [M15 check](m15-policy-checks.md#run-the-end-to-end-check) shows the webhooks, their retries and a missed run."

To finish, run the reset commands from [Prepare](#prepare). Until then, the schedule issues a report every two minutes.

## Evidence behind the demo

| Check | Result |
| --- | --- |
| The scenes | The browser tests run all six scenes against the packaged image in CI, on a service seeded by the quickstart's own seeding. |
| Accessibility | Every screen passes axe's WCAG 2.2 AA rules, and every journey in the browser tests is made by keyboard alone. |
| Figures | Every count, finding and reason a screen shows is compared with the API document it came from. |
| Graph timing | On the local reference workload, on a laptop, the graph opens in 76 ms at p95, against the pilot profile's 2,000 ms report budget. |

The [M10 plan](m10-browser-interface-plan.md) records the browser interface's design, choices and test results.

## Questions stakeholders ask

**Do our pipelines need to change?** No. Airflow and other OpenLineage producers point their existing HTTP transport at GLineage. Optional GLineage facets add agreement claims, delivery IDs and endpoint identity where teams want them.

**Does GLineage block unapproved data movement?** No. It records approvals made elsewhere and reports where observed movement and agreements disagree. A policy check can fail a CI build, and a schedule's webhook can raise an alarm, but access enforcement and approval workflows stay in existing tools.

**Why is a feed "unverified" rather than "dormant"?** Absence needs proof. GLineage reports *dormant* only when a monitor attests complete delivery evidence for the whole period. Otherwise it says what is missing.

**Can an issued report change?** No. Reports are immutable. Reissuing the same report end at a later checkpoint creates a new report and appends superseding or withdrawn findings, so the trail stays complete.

**How do people sign in?** Through the enterprise's OpenID Connect provider, and the grants come from its groups. The role picker exists only in the quickstart.

**Who can see what?** Each sign-in carries explicit grants, and the interface shows only the screens they allow. The API checks every request as well. Pipelines and monitors can only write, readers see the enterprise graph, raw rejected payloads are visible to operators only, and agreements are activated by the provider's team.

**Can it read data contracts?** Yes. Since M7, providers register ODCS contracts. Reports check observed schemas and attributes against them, rank flows by classification, and show who pins which contract version. The browser shows all of it.

## Limits and decisions before the pilot

These are deliberate boundaries:

- The interface reads, previews and issues reports. Since [M13](m13-stewardship.md), stewards also draft, revise, activate, amend, suspend and terminate agreements in it, supersede contract versions and override classifications, and operators accept discovery's suggestions. Run events and coverage still come from pipelines and monitors, and policies, schedules and the rest of the registry from scripts or CI, as in practice.
- Reader access covers the whole enterprise graph. Field-level read controls and read auditing follow later phases.
- Access enforcement, approval workflows, catalogues and cross-enterprise federation are out of scope.

The decisions before the pilot stand like this on 5 December 2026:

| Decision | Owner | State |
| --- | --- | --- |
| The pilot source, its monitor, the workload and the acceptance targets | Pilot owner | Agreed by Aegis Solutions Ltd on 5 December 2026. The host, the page-load and rebuild targets, and the names of the producer and the monitor are still open. |
| Package names | Product owner | Claimed: `glineage` on PyPI and `ghcr.io/arrufus/glineage` |
| Maintenance ownership | Product owner | Rotimi Ademola maintains `0.2.x`, with security and correctness fixes until 3 June 2027. |
| The OpenLineage community review | Product owner | The facets stay GLineage's own custom facets. They are proposed for promotion once the pilot and adopters show them in use. |
