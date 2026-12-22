# GLineage MVP stakeholder demonstration

> This guide records the terminal demonstration of the `0.1.0rc1` release candidate. From M10, the [browser demonstration](stakeholder-demo.md) replaces it, with the same scenes viewed in the browser.

GLineage shows which data shares between teams are covered by an agreement. It works from the OpenLineage events that pipelines already emit, and it says when the evidence is strong enough to conclude that an agreed share has stopped moving. This guide runs a 30-minute demonstration of the `0.1.0rc1` release candidate on one laptop. The packaged quickstart runs the service in Docker, and you drive it from your own terminal. Every command was rehearsed against a fresh quickstart on 24 November 2026.

The MVP has an HTTP API and a command-line interface, not a web interface, so the demonstration runs in a terminal. All data is fictional: a CRM store supplies datasets to a Billing application.

## Run of show

| Scene | Minutes | What stakeholders see | Acceptance criteria |
| --- | --- | --- | --- |
| [1](#scene-1--one-command-produces-governed-dormant-and-unverified-results) | 4 | One command starts GLineage and issues a report with a governed, a dormant and an unverified agreement. | AC-01, AC-04, AC-11 |
| [2](#scene-2--a-repaired-gap-turns-unverified-into-dormant) | 5 | A monitor repairs a recorded gap. Reissuing the same report turns *unverified* into *dormant* and keeps the original report. | AC-04, AC-15 |
| [3](#scene-3--an-ordinary-pipeline-run-becomes-evidence) | 6 | An ordinary OpenLineage run appears as an undeclared flow. A retry is recognised, and a pipeline credential cannot read the graph. | AC-01, AC-07, AC-08 |
| [4](#scene-4--recording-the-agreement-after-the-fact) | 6 | A backdated agreement turns the flow *governed*. Both reports and the finding's history remain. | AC-02, AC-15 |
| [5](#scene-5--operating-it) | 5 | Status, quarantine, raw retention, and a rebuild that reproduces the graph. | AC-07 |
| Questions | 4 | [Common questions](#questions-stakeholders-ask) and [limits](#limits-and-decisions-before-the-pilot). | |

The acceptance criteria are those in the [product specification](../GLineage%20Product%20Specification.md#acceptance-criteria).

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
```

Every write is appended to a ledger and acknowledged with a receipt. The projector turns the ledger into a graph of observed shares and the coverage evidence behind them. A report evaluates that graph at a chosen end time and ledger checkpoint, then is stored unchanged.

| Term | Meaning |
| --- | --- |
| Endpoint | A system or data store owned by a team, such as `store://quickstart-crm` or `app://quickstart-billing`. |
| Observation | Confirmed movement of one dataset from a provider endpoint to a consumer endpoint, linked to the run events that prove it. |
| Agreement | A versioned declaration that a provider may share selected datasets with a consumer, from an effective time. |
| Monitoring scope | A monitor's responsibility for a provider, direction, datasets and counterparties. |
| Checkpoint, gap, heartbeat | A checkpoint attests that delivery evidence is complete for a period. A gap records a period in doubt. A heartbeat shows the monitor is alive. |

A report gives each edge one primary finding, the first that applies in this order.

| Order | Finding | Meaning |
| --- | --- | --- |
| 1 | Claim mismatch | An event names an agreement that does not apply to it. |
| 2 | Expired but flowing | Data moved after its agreement lapsed. |
| 3 | Undeclared flow | Data moved with no agreement. |
| 4 | Drift | Cadence or volume fell outside the agreed tolerance. |
| 5 | Version lag | The agreement pins a contract version the provider has superseded. |
| 6 | Dormant agreement | Complete coverage proves nothing moved through the stated time. |
| 7 | Unverified agreement | Nothing was seen, and the evidence cannot prove absence. |
| 8 | Governed flow | Data moved under an effective agreement. |

The demonstration shows findings 3, 6, 7 and 8. The automated suite covers the rest.

## Prepare

Before stakeholders join, start the service, install the GLineage CLI on your machine and load the demo helpers into the terminal you will present from.

### Where the commands run

Docker runs the service: the GLineage API and its PostgreSQL database. You use Docker only to start the service, to fetch the credentials it generates, and to reset it afterwards. Every demo command runs in your own terminal. The `glineage` CLI is installed on your machine, files are written to your project folder, and `curl` plays the part of a pipeline.

```mermaid
flowchart LR
  terminal["Your terminal<br/>glineage CLI, curl, demo files"] -- "HTTP on 127.0.0.1:8088" --> api["GLineage API<br/>(Docker)"]
  api --> db[("PostgreSQL<br/>(Docker)")]
```

Everything the demo creates lives under `.glineage-local/`, which git ignores. The CLI's Python environment is in `.glineage-local/venv`, and the quickstart credentials and command files are in `.glineage-local/demo`.

**You need:** Docker with Compose, [uv](https://docs.astral.sh/uv/), `zsh` or `bash`, `curl` and `uuidgen`. Run every step from the project folder. The quickstart uses ports 8088 and 55450. If those are taken, set `GLINEAGE_QUICKSTART_PORT` and `GLINEAGE_QUICKSTART_DB_PORT` before step 1 and keep them set in the same terminal.

1. Start the service. The first build takes a few minutes and later runs reuse the cache. The log keeps the ID of the sample report for scene 1.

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

3. Install the CLI from this project folder into its own Python 3.12 environment. You only need to do this once. uv downloads Python 3.12 if your machine does not have it. Without uv, run `python3.12 -m venv .glineage-local/venv` and then `.glineage-local/venv/bin/pip install .`.

    ```sh
    uv venv --python 3.12 .glineage-local/venv
    uv pip install --python .glineage-local/venv/bin/python .
    .glineage-local/venv/bin/python -m glineage.cli --version
    ```

    The last command prints `glineage 0.1.0rc1`.

4. Paste the helpers. `lineage` runs the CLI as one of the quickstart's roles, `send` posts an OpenLineage event as a pipeline would, and the rest read times and values for later commands. They use the environment from step 3, so your default Python version does not matter. The first line removes any shell aliases with the same names, such as those a zsh framework may define.

    ```sh
    unalias lineage ago field keys finding_of interruption_of finding_history send resend 2>/dev/null
    DEMO="$PWD/.glineage-local/demo"
    PY="$PWD/.glineage-local/venv/bin/python"
    export GLINEAGE_URL="http://127.0.0.1:${GLINEAGE_QUICKSTART_PORT:-8088}"

    lineage()    { "$PY" -m glineage.cli --auth-file "$DEMO/auth.json" --principal "$@"; }
    ago()   { "$PY" -c "import sys, datetime as d; print((d.datetime.now(d.timezone.utc) - d.timedelta(minutes=int(sys.argv[1]))).strftime('%Y-%m-%dT%H:%M:%SZ'))" "$1"; }
    field() { "$PY" -c "import json, sys; print(json.load(sys.stdin)[sys.argv[1]])" "$1"; }
    keys()  { "$PY" -c "import json, sys; print(', '.join(sorted(json.load(sys.stdin))))"; }
    finding_of()      { "$PY" -c "import json, sys; print(next(r for r in json.load(sys.stdin)['rows'] if r['edge']['dataset']['name'] == sys.argv[1])['findingDetails'][0]['id'])" "$1"; }
    interruption_of() { "$PY" -c "import json, sys; print(next(r for r in json.load(sys.stdin)['rows'] if r['edge']['dataset']['name'] == sys.argv[1])['coverage']['interruptions'][0]['receiptId'])" "$1"; }
    finding_history() { lineage reader --json finding show "$1" | "$PY" -c "import json, sys; [print(f['status'], f['code'], 'in report', f['reportId']) for f in json.load(sys.stdin)]"; }

    PRODUCER=$("$PY" -c "import json, sys; print(next(t for t, p in json.load(open(sys.argv[1]))['tokens'].items() if p == 'producer'))" "$DEMO/auth.json")
    send()   { curl -s "$GLINEAGE_URL/api/v1/lineage" -H "Authorization: Bearer $PRODUCER" -H "Content-Type: application/json" --data-binary @-; echo; }
    resend() { send < "$DEMO/complete.json"; }

    SAMPLE=$(grep -o 'Sample report [0-9a-f-]*' "$DEMO/quickstart.log" | cut -d' ' -f3)
    ANCHOR=$(lineage reader --json report show "$SAMPLE" | field reportEnd)
    ```

5. Check that the service is ready and the helpers work. Expect `{"status":"ready"}` followed by the sample report's end time.

    ```sh
    curl -s "$GLINEAGE_URL/readyz"; echo
    echo "$ANCHOR"
    ```

The quickstart created one credential per role. Each command in the scenes names the role it acts as.

| Role | Can do |
| --- | --- |
| `operator` | Register endpoints, mappings, sources and scopes. Read operational status. |
| `reader` | Read the graph, agreements, evidence and reports. |
| `producer` | Send run events for the billing pipeline's source, and nothing else. |
| `monitor` | Send heartbeats, checkpoints, gaps and repairs for the CRM scopes. |
| `steward` | Propose and activate agreements on behalf of the CRM team, and read the pages that show them. |
| `billing-steward` | Propose agreements on behalf of the billing team, which consumes CRM's data. Only the CRM team can activate them. |
| `issuer` | Issue immutable reports. |
| `maintainer` | Read quarantine diagnostics, correct evidence, rebuild the projection and remove raw payloads. |

**Rehearse from a fresh start.** Scene 4 uses fixed command IDs, so a second run on the same data receives a conflict. To reset, delete the quickstart's data and the demo files, then repeat steps 1, 2, 4 and 5. The CLI environment from step 3 stays. IDs and times in your output will differ from the examples below.

```sh
docker compose -f compose.quickstart.yaml -p "${GLINEAGE_QUICKSTART_PROJECT:-glineage-quickstart}" down -v
rm -rf .glineage-local/demo
```

## Scene 1 · One command produces governed, dormant and unverified results

The sample report already distinguishes a governed flow, a share proven idle and a share GLineage cannot vouch for. The quickstart printed its ID, which step 4 saved as `SAMPLE`.

```sh
lineage reader report show "$SAMPLE"
```

```text
Report through 2026-11-24T15:06:22Z at checkpoint 20
Endpoints  1/2 instrumented · 0 silent · 1 unobserved
Edges  1/3 instrumented · 0 silent · 2 unobserved · low coverage
store://quickstart-crm → app://quickstart-billing  warehouse://quickstart / crm.customers  governed_flow
  Each observation has effective agreement authority
store://quickstart-crm → app://quickstart-billing  warehouse://quickstart / crm.invoices  unverified_agreement
  Recorded loss or invalidation interrupts checkpoint coverage
store://quickstart-crm → app://quickstart-billing  warehouse://quickstart / crm.renewals  dormant_agreement
  Complete checkpoint coverage supports inactivity through the stated time
  Coverage complete through 2026-11-24T14:06:22Z
  Coverage pending from 2026-11-24T14:06:22Z to 2026-11-24T15:06:22Z
```

**Say:**

- "One command built the service, started its database, created scoped credentials, sent an ordinary pipeline run, recorded three agreements and issued this report."
- "Customers is **governed**: data moved, and an agreement was in force when it moved."
- "Renewals is **dormant**. The CRM monitor attested that it had every delivery for four hours, and there were none. GLineage says how far that proof goes and marks the last hour as still pending."
- "Invoices is **unverified**. The monitor reported a missing hour, so GLineage will not call it idle. It does not guess."
- "The coverage lines count endpoints and edges separately. 'Low coverage' appears even when nothing is wrong, so a clean report is never mistaken for full visibility."

## Scene 2 · A repaired gap turns unverified into dormant

A monitor reconciles the missing hour and records a repair. Reissuing the report for the same end time changes the finding, and the original report stays exactly as issued.

```sh
GAP=$(lineage reader --json report show "$SAMPLE" | interruption_of crm.invoices)
lineage reader coverage show "$GAP"

cat > "$DEMO/repair.json" <<EOF
{"commandId": "demo-invoices-repair", "kind": "repair", "scopeId": "crm.invoices",
 "supersedesReceiptId": "$GAP", "reason": "The source re-sent the missing hour"}
EOF
CP=$(lineage monitor --json coverage repair "$DEMO/repair.json" | field checkpoint)
REPAIRED=$(lineage issuer --json report issue --at "$ANCHOR" --min-checkpoint "$CP" | field reportId)
lineage reader report show "$REPAIRED"
finding_history "$(lineage reader --json report show "$SAMPLE" | finding_of crm.invoices)"
```

The gap record shows who reported it, why and for which hour. The reissued report now reads as follows.

```text
Edges  2/3 instrumented · 0 silent · 1 unobserved · low coverage
store://quickstart-crm → app://quickstart-billing  warehouse://quickstart / crm.invoices  dormant_agreement
  Complete checkpoint coverage supports inactivity through the stated time
  Coverage complete through 2026-11-24T14:06:22Z
```

```text
issued unverified_agreement in report 7815b703-a9f6-450c-90f8-08e08cb3a396
withdrawn unverified_agreement in report 7cc1d84b-3c00-4133-931d-9a967603e704
```

**Say:**

- "The repair is a new record that references the gap. Nothing was edited or deleted."
- "The report for the same moment now says *dormant*, and coverage rose from one instrumented edge to two."
- "The history shows the earlier finding and its withdrawal. Anyone can still open the original report with `lineage reader report show "$SAMPLE"`."

## Scene 3 · An ordinary pipeline run becomes evidence

This is the event an Airflow task sends through its standard OpenLineage HTTP transport, with no GLineage-specific fields. Here `curl` sends it from your machine. The run reads a dataset that nobody has agreed to share.

```sh
RUN=$(uuidgen)
STARTED=$(ago 30)
COMPLETED=$(ago 25)
send <<EOF
{"eventType": "START", "eventTime": "$STARTED", "producer": "https://example.org/billing-pipeline",
 "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/\$defs/RunEvent",
 "run": {"runId": "$RUN"}, "job": {"namespace": "glineage-quickstart", "name": "billing"},
 "inputs": [{"namespace": "warehouse://quickstart", "name": "crm.payments"}], "outputs": []}
EOF

cat > "$DEMO/complete.json" <<EOF
{"eventType": "COMPLETE", "eventTime": "$COMPLETED", "producer": "https://example.org/billing-pipeline",
 "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/\$defs/RunEvent",
 "run": {"runId": "$RUN"}, "job": {"namespace": "glineage-quickstart", "name": "billing"},
 "inputs": [], "outputs": []}
EOF
resend
resend
COMPLETE=$(resend | field receiptId)
CP=$(resend | field checkpoint)
lineage reader report preview --min-checkpoint "$CP"
curl -s "$GLINEAGE_URL/api/v1/edges" -H "Authorization: Bearer $PRODUCER"; echo
```

```text
{"receiptId":"9b4672e5-…","checkpoint":22,"receivedAt":"2026-11-24T15:06:27.088424Z"}
{"receiptId":"87600607-…","checkpoint":23,"receivedAt":"2026-11-24T15:06:27.248790Z"}
{"receiptId":"87600607-…","checkpoint":23,"receivedAt":"2026-11-24T15:06:27.248790Z"}

store://quickstart-crm → app://quickstart-billing  warehouse://quickstart / crm.payments  undeclared_flow
  The observation has no covering agreement or applicable lapse

{"code":"forbidden","message":"The principal lacks the required permission"}
```

**Say:**

- "The pipeline needed no change. The input arrived on START and completion arrived later. GLineage joined them into one observation."
- "Registered naming rules placed `crm.payments` in the CRM store and the job in Billing. Unknown names still appear, under stable provisional IDs."
- "Pipelines retry. The repeated COMPLETE returned the same receipt and recorded nothing new."
- "The new share is an **undeclared flow**: data moved, but no agreement covers it."
- "The pipeline's credential can write lineage for its own jobs, but it cannot read the enterprise graph."

## Scene 4 · Recording the agreement after the fact

Teams often approve a share elsewhere and record it later. The steward records the agreement with an effective time 40 minutes ago, before the run. The same report end is then issued again.

```sh
REPORT_T=$(ago 0)
FIRST=$(lineage issuer --json report issue --at "$REPORT_T" | field reportId)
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
lineage steward agreement activate "$DEMO/activation.json"
CP=$(lineage steward --json agreement activate "$DEMO/activation.json" | field checkpoint)
SECOND=$(lineage issuer --json report issue --at "$REPORT_T" --min-checkpoint "$CP" | field reportId)

lineage reader report show "$FIRST" | grep -A1 crm.payments
lineage reader report show "$SECOND" | grep -A1 crm.payments
finding_history "$(lineage reader --json report show "$FIRST" | finding_of crm.payments)"
```

```text
Receipt 408d3516-… revision v1 at checkpoint 24
Receipt 62741804-… revision v1 at checkpoint 25
Receipt 62741804-… revision v1 at checkpoint 25

store://quickstart-crm → app://quickstart-billing  warehouse://quickstart / crm.payments  undeclared_flow
  The observation has no covering agreement or applicable lapse
store://quickstart-crm → app://quickstart-billing  warehouse://quickstart / crm.payments  governed_flow
  Each observation has effective agreement authority

issued undeclared_flow in report 49766ca1-…
withdrawn undeclared_flow in report 5d0ebfa1-…
```

**Say:**

- "Only someone acting for the provider's team, CRM here, can activate an agreement. The consumer can propose terms but cannot activate them."
- "The activation was backdated, and GLineage keeps both times: when it took effect and when it was recorded."
- "Sending the same activation again returned the same receipt. A CI job can retry safely."
- "For the same report end, the finding moved from *undeclared* to *governed*. The first report still says *undeclared*, and the history links the two."
- "Run `lineage reader agreement show crm-payments` to show who proposed and activated it, and when."

## Scene 5 · Operating it

The operator sees projection progress, ingest counts and monitor freshness in one place. Rejected input is kept with a reason, and raw payloads can be removed without losing the evidence the rules need.

```sh
lineage operator operator status
REJECTED=$(echo '{"eventType": "COMPLETE"' | send)
echo "$REJECTED"
lineage maintainer operator diagnostic "$(echo "$REJECTED" | field receiptId)"

lineage reader --json evidence show "$COMPLETE" | keys
lineage maintainer operator reduce-raw --before "$(ago -1)"   # everything received until a minute from now
lineage reader --json evidence show "$COMPLETE" | keys
resend
lineage maintainer operator rebuild
```

```text
"projectionLag": 0,  "ingest": {"accepted": 4, "rejected": 0},
"monitoring": [{"scopeId": "crm.invoices", "status": "live", …}, …],
"projector": {"state": "running", "consecutiveFailures": 0, …}

{"code":"malformed_event","message":"Malformed OpenLineage run event","path":"","receiptId":"4830a327-…","checkpoint":26}
  "code": "malformed_event", "reason": "Malformed OpenLineage run event", "rawPayload": "{\"eventType\": \"COMPLETE\"\n"

admission, normalized, original, receipt, sourceId
{"removed": 5}
admission, normalized, receipt, sourceId
{"receiptId":"87600607-…","checkpoint":23,…}
{"checkpoint": 26, "generation": 2, "matchesActive": true}
```

**Say:**

- "Status shows the graph is current with the ledger, which monitors are live, and that the projector is healthy."
- "A broken submission is not lost. It gets a receipt and a reason, and only an operator can see its raw bytes."
- "Evidence keeps two forms: what the rules need, and the original payload. Raw retention removed the originals, and the normalized evidence remains."
- "Even after removal, a retry of the same event is still recognised."
- "A rebuild from the ledger reproduced the live graph exactly. Backup and restore were checked the same way."

To finish, run the reset commands from [Prepare](#prepare).

## Evidence behind the demo

The release candidate was qualified on 24 November 2026 with the following checks.

| Check | Result |
| --- | --- |
| Automated tests | 214 passed against PostgreSQL 16.14, with 90% line coverage of the service code. |
| Live Airflow | Airflow 2.11.2 with OpenLineage provider 2.21.0 sent unmodified events. The packaged image produced the expected graph. |
| Marquez compatibility | GLineage and Marquez 0.50.0 accepted the same plain and enriched payloads, and both preserved all six GLineage facet placements. |
| Backup and restore | A `pg_dump` restore into a separate database reproduced the issued report, evidence and graph. |
| Reference workload | 480 events at 215 per second, with an ingest p95 of 76 ms and a report p95 of 32 ms. 48 transit handoffs were confirmed within 1.2 s. |
| Code review | One critical, one high and six medium issues were found and fixed. See the [M5 code review](m5-code-review.md). |

The demonstration shows AC-01, AC-02, AC-04, AC-07, AC-08, AC-11 and AC-15 live. The automated and compatibility checks also cover the rest: AC-03 for lapses and amendments, AC-05 for wrong claims, and AC-06 for transit paths. They also cover AC-09 for drift and version lag, AC-10 for Marquez compatibility, AC-12 for run conflicts, AC-13 for endpoint identity and aliases, and AC-14 for concurrent overlapping agreements. The [implementation plan](../GLineage%20Implementation%20Plan.md) records each milestone's evidence.

## Questions stakeholders ask

**Do our pipelines need to change?** No. Airflow and other OpenLineage producers point their existing HTTP transport at GLineage. Optional GLineage facets add agreement claims, delivery IDs and endpoint identity where teams want them.

**Does GLineage block unapproved data movement?** No. It records approvals made elsewhere and reports where observed movement and agreements disagree. Access enforcement and approval workflows stay in existing tools.

**Why is a feed "unverified" rather than "dormant"?** Absence needs proof. GLineage reports *dormant* only when a monitor attests complete delivery evidence for the whole period. Otherwise it says what is missing.

**What happens when a delivery is lost?** The monitor records a gap. Affected agreements stay *unverified* until a repair, even if the monitor keeps sending heartbeats.

**Can an issued report change?** No. Reports are immutable. Reissuing the same report end at a later checkpoint creates a new report and appends superseding or withdrawn findings, so the trail stays complete.

**How are mistakes in evidence corrected?** An operator appends a correction with a reason, replacing or withdrawing an event. The original record stays in the ledger, and a withdrawal can itself be reversed.

**What data does GLineage keep?** The fields the rules need, as normalized evidence with receipts and history. Raw payloads, including custom facets, can be removed on a retention schedule.

**How fast is it?** The reference workload above ran on one laptop. The pilot owner sets the real workload and targets before pilot validation.

**Who can see what?** Each credential carries explicit permissions. Pipelines and monitors can only write, and only within their own scope. Readers see the enterprise graph, raw rejected payloads are visible to operators only, and agreements are activated by the provider's team.

## Limits and decisions before the pilot

These are deliberate MVP boundaries:

- There is no web interface. Stakeholders use the CLI or the JSON API.
- Development credentials exist only in the quickstart. A deployment validates bearer tokens from the enterprise's token issuer.
- Reader access covers the whole enterprise graph. Field-level read controls, SSO and read auditing follow the MVP.
- Access enforcement, approval workflows, catalogues, contract parsing and cross-enterprise federation are out of scope. An ODCS contract adapter is the first post-MVP item.

Some work remained open from the code review: nine low-severity findings, and a performance risk in transit paths whose deliveries lack delivery IDs. Phase 2 M6 closed both, as the [M6 guide](m6-pilot-readiness.md) records.

The pilot needs these decisions:

| Decision | Owner | Needed before |
| --- | --- | --- |
| A representative source, workload, retention policy and acceptance targets | Pilot owner | Pilot validation |
| The pilot source and monitor that will attest completeness | Pilot owner and platform team | Pilot validation |
| The canonical facet schema host, which replaces the placeholder `schemas.glineage.example`, and package names. M6 chose `arrufus.github.io/glineage`; package names remain open. | Product owner | Public release |
| Maintenance ownership and timing of the OpenLineage community review | Product owner | Public release |
