# M4 stakeholder demo · When can we trust the absence of a delivery?

CRM has three agreements to supply Billing. The walkthrough shows how GLineage distinguishes verified inactivity, missing evidence, and a measurable deviation from the agreement.

A **heartbeat** records that the source was recently in touch. A **checkpoint** attests that delivery evidence is complete over a stated period. A **gap** marks a period where completeness is in question. A report gives the time through which it can support a conclusion.

## Run the demo

From the GLineage folder, start a disposable PostgreSQL database and run the walkthrough. The script starts a temporary local service with its own scoped credentials. All records are fictional.

```sh
GLINEAGE_POSTGRES_PORT=55440 docker compose -p glineage-m4-demo up -d --wait postgres

GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55440/glineage \
  uv run --locked --extra server python tools/check_m4.py --pause
```

Share the terminal and press **Enter** before each scene. Omit `--pause` to run the whole walkthrough as a check. The example uses recent historical times so the service can verify them against its actual receipt clock. The schema, credentials, and service are removed at exit.

```sh
GLINEAGE_POSTGRES_PORT=55440 docker compose -p glineage-m4-demo down
```

### 1. Compare three feeds at the same report time

| Feed | What the source reports | What the report shows |
| --- | --- | --- |
| **Customers** | A complete four-hour period with zero deliveries. | **Dormant** through the checkpoint. The rest of the time up to the report end is marked as pending coverage. |
| **Invoices** | A known one-hour gap followed by a fresh heartbeat. | **Unverified**. The source is live and the evidence for the missing hour remains incomplete. |
| **Settlement** | One confirmed delivery of 12 rows and an agreement limit of 10. | **Drift**. The report links the measurement and applicable agreement. |

Ask where a reviewer should investigate first. The settlement measurement is actionable. The invoice gap requires evidence recovery, even though the source responded recently.

### 2. Show what a late delivery changes

An older customer delivery arrives after the source attested that the checkpoint was complete. It occurred outside the report's displayed movement window. GLineage still links its receipt to the coverage interruption and changes the customer's finding from **dormant** to **unverified**.

### 3. Repair the invoice gap and reissue the same report

The invoice source reconciles the missing hour and submits a repair referencing the gap. Invoices are now **dormant** through the repaired checkpoint. The same report time at a later record number shows a withdrawal of the original customer dormancy finding. Reviewers can still retrieve the originally issued report.

### 4. Rebuild and restart

The operator expires the raw source request bodies and rebuilds the graph and coverage from retained records. The service verifies the same report, the unresolved customer interruption, and the original invoice gap evidence after restart.

## Operate scoped monitoring

Register a producer or monitor source and a scope for its endpoint, direction, dataset selector, counterparties and effective window. A delegated monitor uses its own credential with `coverage:write` and the source ID named in the scope. Use either explicit `counterpartyEndpointIds` or `allCounterparties: true`. The latter attests to exhaustive coverage of the named direction and dataset selector.

The service applies migration `0005_coverage.sql` on startup and rebuilds its coverage projection from retained evidence. For a separately started service, set `GLINEAGE_TOKEN` to the credential for each role, or use the loopback flags `--auth-file` and `--principal`. The demo supplies its own credentials.

| Action | CLI | Grant |
| --- | --- | --- |
| Register a scope | `glineage coverage register scope.json` | `registry:write` |
| End or amend a scope's effective period | `glineage coverage close close.json` with `scopeId` and `effectiveTo` | `registry:write` |
| Attest complete delivery evidence for an interval | `glineage coverage checkpoint checkpoint.json` | `coverage:write` with the scope's source ID |
| Record source recency | `glineage coverage heartbeat heartbeat.json` | `coverage:write` with the scope's source ID |
| Report a known gap | `glineage coverage gap gap.json` | `coverage:write` with the scope's source ID |
| Resolve a known gap or invalidation | `glineage coverage repair repair.json` | `coverage:write` with the scope's source ID |
| Inspect the coverage, scope, or repair record by receipt | `glineage coverage show RECEIPT_ID` | `graph:read` |

A scope file is a version 1 registry command. Example data for an existing CRM source follows.

```json
{
  "version": 1,
  "commandId": "register-crm-invoices",
  "kind": "register_scope",
  "data": {
    "scopeId": "crm-invoices",
    "sourceId": "crm-source",
    "endpointId": "store://crm",
    "direction": "outbound",
    "dataset": {"namespace": "warehouse://demo", "name": "crm.invoices"},
    "counterpartyEndpointIds": ["app://billing"],
    "effectiveFrom": "2026-11-23T07:00:00Z"
  }
}
```

Coverage files carry `commandId`, `scopeId`, and `kind`. Checkpoint and gap intervals are half-open. Operators can set an explicit `observedAt` on a heartbeat. It otherwise uses the receipt time. An identical, authorized command retry returns the original receipt.

```json
{
  "commandId": "complete-crm-invoices-0700-1100",
  "kind": "checkpoint",
  "scopeId": "crm-invoices",
  "interval": {"start": "2026-11-23T07:00:00Z", "end": "2026-11-23T11:00:00Z"}
}
```

Wait for durable ingest receipts for all eligible deliveries before attesting, including when the qualifying count is zero. Report known gaps before advancing completeness and include a reason. To replace an earlier checkpoint with corrected bounds, submit a checkpoint with a new command ID and `supersedesReceiptId`. To clear a gap or projected invalidation, submit a repair with that receipt ID and a reason. A repair can address a whole record or a specified interval. Use the report's `minCheckpoint` to wait for the latest evidence.

### Read a coverage-qualified report

The report uses its requested end time `T` and the committed record number `K`. Liveness uses timely heartbeats and in-scope run updates received by `T`. Completeness uses matching checkpoints known at `K`. Within each scope, the service clips checkpoint periods to the scope and report ends, joins adjacent periods, and applies unresolved gaps and evidence invalidations. A dormancy conclusion requires continuous coverage from one qualifying scope and an agreement effective for the entire inactivity interval. Recent confirmed movement can establish activity outside the displayed movement lookback. Inferred movement appears with its evidence and can make an otherwise dormant-looking agreement unverified.

Cadence compares successive distinct delivery times within an agreement revision. The earlier delivery can precede the report window. Corrected historical coverage can support a cadence comparison after the monitor stops reporting. Volume uses attributable OpenLineage statistics in rows or bytes. A statistic with a valid reported period is assessed as an interval measurement. Inclusive limits account for tolerance. Cumulative, missing, incompatible, or ambiguous measurements are reported as unknown. [OpenLineage input statistics](https://openlineage.io/docs/spec/facets/dataset-facets/input-dataset-facets/input_statistics/), [OpenLineage output statistics](https://openlineage.io/docs/spec/facets/dataset-facets/output-dataset-facets/output_statistics/)

Endpoint and edge coverage have separate totals and percentages computed before applying a finding filter. Isolated registered endpoints remain in their selected environment. Inferred-only candidates outside declared edges or confirmed movement appear separately. An empty denominator is shown as unavailable.

Use `glineage report preview` for coverage counts, the primary reason for each edge, and the interval still pending. Add the global flag `--json` to see measurement values and receipt references.

M4 reports use rule version `mvp-draft-3`. The defaults are a 24-hour heartbeat, 20% cadence tolerance, zero additional volume tolerance, and an 80% low-coverage threshold. Deployments can set `GLINEAGE_HEARTBEAT_SECONDS`, `GLINEAGE_CADENCE_TOLERANCE`, `GLINEAGE_VOLUME_TOLERANCE`, and `GLINEAGE_LOW_COVERAGE_THRESHOLD`. Scopes store their heartbeat interval on registration. Agreements can override cadence and volume tolerance.
