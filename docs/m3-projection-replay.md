# M3 stakeholder demo · From customer data to audit evidence

A fictional CRM supplies customer exports and invoice updates to Billing and customer data to Analytics. The walkthrough follows what GLineage can establish about those deliveries, how an operator corrects the record, and which evidence remains available to an auditor.

An **evidence ID** is the receipt for a message GLineage recorded. A **checkpoint** is the record number through which GLineage has built its current view. All business timestamps in the demo are UTC on 23 November 2026.

## Run the demo

Allow about 10 minutes to present. The presenter needs Docker Compose, uv, and the GLineage project folder. Run these commands from that folder.

```sh
GLINEAGE_POSTGRES_PORT=55440 docker compose -p glineage-m3-demo up -d --wait postgres

GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55440/glineage \
  uv run --locked --extra server python tools/demo_m3.py --pause
```

Share the terminal and press **Enter** to advance through each scene. The script starts a temporary local service, creates scoped demo credentials, and loads fictional evidence into a fresh database schema. Each scene checks its results against the service before displaying them. Omit `--pause` for an unattended rehearsal of all six scenes. Evidence IDs vary on each run.

The script removes the service, schema, and credentials when it exits. Stop the demo database when you have finished presenting.

```sh
GLINEAGE_POSTGRES_PORT=55440 docker compose -p glineage-m3-demo down
```

## Walk through the six scenes

### 1. Late information completes the batch record

Billing's 09:05 completion arrives first, without the input name. The 09:00 start then arrives with the input. The display moves from **zero to one delivery**, dated **09:05 UTC**. An exact retry of the start returns the same evidence ID.

Ask the audience which time belongs in the report if the input details arrive late. Point to the completion time, when the transfer happened. The evidence IDs let a reviewer trace the completion and the details used to identify the input.

### 2. Billing counts distinct deliveries

Billing receives four stream updates. Two name the same delivery, and two cover the same time period. A completion message supplies job status only. The screen shows **two deliveries**. A separately identified final delivery brings the total to **three**.

The period from 10:20 to 10:40 crosses an agreement change at **10:30 UTC**. The report uses **revision v2** for the delivery recorded at 10:40 and shows where the period crossed from v1 to v2. This gives the reviewer the context to explain which terms applied.

### 3. Analytics reviews confirmed and possible transfers

The route is **CRM → Relay A → Relay B → Analytics**. The first Analytics export has no shared handoff ID, so it appears as **one inferred candidate and zero confirmed edges** for Analytics.

The script then shows a matching handoff, a handoff with no field-level lineage, and a handoff with conflicting IDs. Across the four examples, the graph has **one confirmed delivery, two inferred candidates, and one excluded path**. The confirmed delivery includes both the CSV and JSON forms. It appears once in the report under the approved CRM-to-Analytics agreement.

Point out the filter rules and the relay's internal agreement claim in the supporting evidence. The filter helped decide which customer records to send. The end-to-end report checks the agreement claims made by the source and destination, while keeping the relay's claim available for investigation.

### 4. An operator corrects evidence and records why

The producer resends the same update with a different dataset name. GLineage rejects the conflict and keeps a diagnostic receipt. It also records an unreadable submission with its own diagnostic reason. A contradictory abort suspends the batch delivery until an authorized operator withdraws the abort.

The operator then replaces the misspelled dataset name with `legacy.customer_exports`. Show the **original and correction evidence IDs** on screen. Each ID still retrieves what was recorded at that point, and the replacement links to the receipt it corrected.

### 5. The corrected delivery is linked to CRM

The corrected export was initially recorded under an unregistered source identity. The registry links it to **CRM**, and the same delivery appears under the registered CRM source with its existing evidence IDs.

The demo also tries to merge an older registered CRM identity into CRM. That merge would create overlapping agreements for the same Billing feed and time, so GLineage blocks it and identifies the conflicting agreement.

### 6. Evidence survives raw expiration, rebuild and restart

The operator expires the original request bodies, rebuilds the graph from retained records, and restarts the service. The demo shows the number of bodies removed, the **matching checkpoint**, and the ID of a report issued before the corrections.

The rebuilt graph, exact original and corrected evidence, diagnostic reasons, and previously issued report are available after restart. The script also checks that a **simulated missing-delivery record** remains available for later coverage assessment. The demo injects that record as a fixture. Monitoring submissions and coverage assessment are part of M4.

## Operator reference

### Delivery evidence

Batch runs assemble dataset and facet evidence through the successful completion. The last value of each facet wins in event-time order. Failed and aborted attempts and contradictory terminals appear in projection diagnostics.

Job mappings accept `processingType` values `batch`, `streaming`, and `long_running`. Set `requireDeliveryMarker` for jobs that repeat cumulative dataset lists. The run keeps the mapping revision selected at its first accepted receipt. In the absence of an explicit job setting, OpenLineage `STREAMING` and `SERVICE` job metadata can select long-running behavior. [OpenLineage job type facet](https://openlineage.io/docs/spec/facets/job-facets/job-type/)

A transit pair uses explicit `DIRECT` field lineage for confirmation. A confirmed join across runs requires a unique causal upstream delivery with the same ID, dataset, and intervening endpoint. Missing or ambiguous correlation yields inferred candidates within the transit lookback. Set `GLINEAGE_TRANSIT_WINDOW_SECONDS` before the database's first M3 startup. The default is 86400 seconds. A row count is attributed where a single final output form provides an attributable measurement. [OpenLineage column lineage facet](https://openlineage.io/docs/spec/facets/dataset-facets/column_lineage_facet/)

### Commands for an existing service

For a separately started service, follow the [M1 startup guide](m1-service.md). The service applies migration `0004_projection_replay.sql` on startup and initializes the M3 projection from retained ledger evidence. On loopback, pass the service's development auth file and choose a scoped principal with the global flags `--auth-file` and `--principal`. Enterprise users supply the appropriate bearer token through `GLINEAGE_TOKEN`. The [HTTP contract](../contracts/openapi.yaml) lists the API and request fields.

| Command | Grant | Result |
| --- | --- | --- |
| `glineage graph observations` | `graph:read` | Confirmed and inferred observations with their evidence IDs and delivered forms. |
| `glineage graph edges` | `graph:read` | Edges supported by confirmed movement. |
| `glineage graph diagnostics` | `graph:read` | Terminal conflicts, incomplete paths, unresolved fields, and handoff issues. |
| `glineage evidence show RECEIPT_ID` | `graph:read` | Normalized evidence, original admission details, and any correction link. |
| `glineage endpoint alias alias.json` | `registry:write` | A version 1 `set_alias` command maps `fromEndpointId` to a registered `toEndpointId`. Cycles and agreement overlaps are checked. |
| `glineage evidence correct correction.json` | `evidence:correct` | An auditable replacement or withdrawal with a stable command receipt. |
| `glineage operator rebuild` | `projection:rebuild` | A separate replay generation compared at the active checkpoint and published atomically. |
| `glineage operator reduce-raw --before DATE_TIME` | `evidence:retain` | Source request bytes and correction bodies received strictly before the chosen RFC 3339 cutoff are removed, including facets the rules do not read. Normalized evidence keeps the fields replay needs and a digest that still detects replays and conflicts. |

Use `--min-checkpoint` to wait for a write to appear in graph reads. Use `--environment` to select a view and `--cursor` to continue a page. Restart pagination after a rebuild cutover.

A correction file includes `commandId`, `supersedesReceiptId`, `reason`, and `action`. Use `replace` with a complete OpenLineage event under `replacement`, or `withdraw` for the event whose movement contribution should be removed. A replacement keeps the logical run and is checked using the original source binding and anchored mapping. To correct a replacement, reference its receipt. A replacement that references a withdrawal reinstates the event. A stale target returns `409 stale_evidence` with the `currentReceiptId` to reference instead. Reusing the command ID with identical content returns the original correction receipt.

A rebuild response with `matchesActive: true` means replay reproduced the active graph at the same checkpoint. A response with `matchesActive: false` means replay repaired a materialized difference. Existing readers retain their consistent view during publication. Aliases use a rebuilt generation, and changes to transit evidence can trigger recalculation across runs. Raw reduction retains normalized accepted events and facets, admission and mapping decisions, timestamps, receipts, deduplication keys, corrections, registry history, gap records, and diagnostic reasons. M3 uses report rule version `mvp-draft-2`, and earlier issued reports remain available by ID.

The [engineering smoke check](../tools/check_m3.py) tests correction, alias, retention, and restart as a shorter regression. Run it with the same disposable `GLINEAGE_TEST_DSN` and `uv run --locked --extra server python tools/check_m3.py`.
