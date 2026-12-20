# M12 discovery and onboarding · Start from the runs your pipelines already send

From M12, GLineage can be set up from the evidence it receives, without anyone writing a registry command. It suggests job scopes for a source from the runs it refused, and endpoints and mappings for the names its runs use. It drafts agreements for the undeclared flows a report finds. It imports agreements that already exist as Data Usage Agreement Specification or Open Data Product Standard files, and it backfills history from Marquez. Each suggestion is a registry command that a person accepts, under the grants they already hold. Only the provider's party activates an agreement, as before.

The [M12 plan](m12-discovery-onboarding-plan.md) records the design and its decisions. [Part 3 of the getting-started guide](getting-started.md#part-3--set-glineage-up-for-your-own-pipelines) walks through it on a small setup, from a source with no scopes to a report with one governed flow and one that awaits its provider.

## Run the end-to-end check

Start the disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m12.py
```

To check the backfill too, start Marquez 0.50.0 and give its address:

```sh
docker compose --profile compatibility up -d --wait marquez
uv run --locked --extra server python tools/check_m12.py --marquez-url http://127.0.0.1:55000
```

Add `--pause` to wait for **Enter** before each scene when you show the check to someone. Each run uses disposable schemas and short-lived local credentials and removes them on exit. Marquez keeps the events it is sent, so each run gives its jobs a namespace of its own. CI runs the check against a locally started service, and against the quickstart image with Marquez. Five scenes follow.

1. **From only a source to registered endpoints (AC-29).** The check registers a source with no scopes from flags, and sends a workload of six runs, which are all refused. It accepts the one scope suggestion, which covers both jobs, and sends the runs again. Discovery puts all five unregistered endpoints in three groups. Accepting them registers the CRM store and the billing application, and maps billing's own output to billing. The report shows two undeclared flows between them, and a rebuild reproduces it.
2. **Backfill from Marquez (AC-29).** The check registers a second deployment from the commands the first one saved, without their aliases, and backfills the period from Marquez. It gives the graph live ingest gave, and a second backfill finds every event already received. A backfill of the first deployment, which received the same events live, also finds every event already received.
3. **Drafts (AC-30).** The check registers the [ODCS customer contract](../conformance/contracts/odcs/customer-contract.odcs.yaml) and issues a report. The customer flow has five hourly runs with row counts and column lineage. Its draft has a cadence of one hour, a volume of 118 to 130 rows a delivery, the two columns the lineage names, and the contract, each with its basis. The orders flow has one run, and its draft leaves those four terms out, with a reason each. A proposal without a purpose is refused. The two proposals change no finding, and each flow lists its proposal. The provider activates the customer proposal, which then governs the flow and keeps the draft it was made from.
4. **Imports (AC-31).** The check imports a usage agreement and a data product with two input ports through the CLI. The usage agreement and the port that cites a registered contract become proposals that carry their documents' digests. The other port is listed with `contract_not_registered`. Importing both again returns the original receipts, and a changed usage agreement under the same identity is refused with `import_conflict`.
5. **Every flow governed or awaiting its provider.** The final report has one governed flow, and one undeclared flow that awaits its provider. After raw reduction, a rebuild and a restart, the report, the agreements and their origins are unchanged.

## Suggest a source's scopes

A source may report only the jobs in its scopes, and a run from any other job is refused with `job_out_of_scope`. GLineage keeps each refusal as a diagnostic. So you can register a source with no scopes, connect its producer, and scope it from what it sent:

```sh
glineage source register --source-id billing-airflow --environment production
glineage discover scopes --source billing-airflow
glineage discover accept GROUP_ID --source billing-airflow
```

`discover scopes` needs `diagnostics:read`, because diagnostics are operator records. It lists the refused jobs that the source's current registration still doesn't admit, grouped by namespace and the longest name prefix they share. `--split N` divides each group at the next N segments of its names. Accepting a suggestion registers the source again, with its existing scopes and the new one. A run that was refused stays refused: the producer's later runs arrive as normal, and a [backfill](#backfill-from-marquez) can send the earlier ones.

## Register what discovery finds

A name that no mapping covers gets an unregistered endpoint of its own, so GLineage still reports its flows. `discover endpoints` groups the unregistered endpoints by kind, environment, namespace and the longest name prefix they share. Each group lists its members, with the edges and observations each has, and what accepting it would register. It needs `graph:read`. `--environment` lists only the groups with a member seen from that environment, and `--split N` divides groups as for scopes.

| Status | What accepting it sends | Options |
| --- | --- | --- |
| `suggested` | A `register_endpoint`, a `register_mapping` for the group's names, and a `set_alias` for each member | `--party` is required. `--endpoint-id` and `--endpoint-type` change the suggested endpoint. `--existing --endpoint-id ID` maps the group to an endpoint that is already registered. |
| `flagged` | The same, once you choose the environment | The group's members were seen from sources in several environments, so `--environment` is required too. |
| `aliases_only` | A `set_alias` for each member, to the endpoint a registered rule already resolves them to | None. The members arrived before the rule did. |

A run keeps the mappings it started with, so a new mapping covers later runs only. The aliases move the runs already received onto the new endpoint. `discover accept` reads the groups again and builds its commands from that read, so it never sends what an older listing showed. It sends them in order and stops at the first refusal, saying how many it sent. A group's ID comes from its content, so it stays the same between reads while the group doesn't change.

## Draft agreements from a report

`discover agreements --report ID` drafts an agreement for each undeclared flow in an issued report. `--preview`, with `--at`, `--environment` and `--lookback-seconds`, drafts from a preview instead, which stores nothing and can't be proposed. `--draft ID` asks for one draft, and may be repeated. Drafts need `graph:read`.

A draft covers one row: one provider, one consumer and one dataset. It reads the observations the row cites. Each term names its basis, or why it is left out:

| Term | Drafted from | Left out when |
| --- | --- | --- |
| `providerId`, `consumerId`, `selectors` | The row's endpoints, and its dataset's namespace and name | Never |
| `validFrom` | The earliest observation the row cites | Never |
| `cadenceSeconds` | The median gap between deliveries, rounded up to a second. The report's tolerance applies, and the term lists any gap the tolerance wouldn't admit. | Fewer than five deliveries |
| `volumeLimits` | The smallest and largest delivery measurement, in rows when every measurement counts rows, otherwise in bytes | Fewer than five delivery measurements |
| `permittedAttributes` | Every attribute the observations show was read or moved, from column lineage or a flagged input schema, as M8 counts them | No observation has column evidence |
| `contractRefs` | The provider's contract that describes the dataset, by M9's rule, at its newest registered version | No contract of the provider's describes the dataset |
| `purpose` | Nothing. A person writes it. | Always |

To propose a draft, give its report, its ID and a purpose:

```sh
glineage agreement propose --report REPORT_ID --draft DRAFT_ID --purpose Invoicing --agreement-id crm-billing-customers --revision-id v1
```

The proposal's `origin` cites the report and the draft. The registry drafts again from the report and keeps that draft in `origin.draft`, so a reader can compare the agreed terms with what the evidence gave, even if the person proposing changed them. An origin that names no undeclared row of an issued report is refused with `422 draft_not_found`. The drafted agreement and revision IDs come from the edge and the terms, and `--agreement-id` and `--revision-id` replace them.

A proposal changes no finding. A report row with an undeclared flow lists `pendingProposals`: each revision never activated whose endpoints and selectors cover the row, with when it was proposed, by whom, and its origin. `report show` prints each as *Awaits its provider*. A row's `activeAgreement` shows the origin of the agreement that governs it. Only the provider's party can activate. Activating with `--effective-at` before the first run lets the agreement cover the runs already received, because an agreement starts at the later of its `validFrom` and its activation.

## Import agreements from files

`agreement import` proposes agreements from a document that already records them. The import is one registry command, `import_agreements`, under `agreement:write`. Imports only propose. Activation stays with the provider's party.

```sh
glineage agreement import billing-crm-customers.duas.json --format duas --consumer app://billing
glineage agreement import billing.odps.yaml --format odps --consumer app://billing
```

| Format | Versions | What becomes a proposal |
| --- | --- | --- |
| [Data Usage Agreement Specification](https://github.com/datamesh-architecture/datausageagreement-specification) | 0.0.1 | The agreement, as `duas:ID`. Its contract is the one registered under `provider.dataContractId`. If it cites none, give `--provider` and `--selector NAMESPACE NAME`. It is valid from its start date, and through its end date. |
| [Open Data Product Standard](https://github.com/bitol-io/open-data-product-standard) | v1.0.0 and v1.1.0 | Each input port, as `odps:PRODUCT:PORT`, for the contract it cites, pinned to the port's version if it is registered, otherwise to the newest |

The CLI reads the media type from the file's extension, `.json`, `.yaml` or `.yml`, and sends the document's digest, so the service checks what it receives. Each document is validated against the vendored schema of the version it names. `--purpose` gives a purpose to items whose document gives none.

- **What it returns.** The receipt lists the proposals it appended, each with its own receipt, and the items it didn't propose, each with a reason:

  | Reason | The item |
  | --- | --- |
  | `rejected` | Is a usage agreement whose status is rejected |
  | `deprecated_port` | Is a deprecated input port |
  | `no_contract_cited` | Cites no contract, and the import names no provider and selectors |
  | `contract_not_registered` | Cites a contract ID that no provider registered |
  | `several_providers` or `several_contract_types` | Cites a contract ID that more than one provider, or more than one contract type, uses |
  | `no_matchable_dataset` | Cites a contract that names no dataset GLineage can match to OpenLineage |
  | `no_purpose` | Has no purpose, and the import gives none |

- **Repeats and changes.** GLineage keeps each document in the ledger with its digest, keyed by format and identity: the agreement's ID, or the product's ID and version. Importing the same document again returns the original receipts. A different document under the same identity is refused with `409 import_conflict`. A new product version is a new import.
- **Origins.** Each proposal's `origin` names the format, the version, the document's digest, the item and how its contract was pinned. Revision IDs are `import-` and the start of the digest.
- **People.** GLineage records endpoints, not people, and keeps documents for good. A usage agreement whose consumer is a person is refused with `consumer_is_person`, and a data product that lists its team's members with `product_names_people`, before anything is stored. Remove `team.members` before importing a product.
- **Authority.** The importing principal must be able to propose each item, as for any proposal. An item that would join an endpoint to itself is refused with `invalid_proposal`.

## Backfill from Marquez

`backfill marquez` reads the run events Marquez holds for a period and sends each one to GLineage's ingest address:

```sh
GLINEAGE_TOKEN=THE_SOURCE_TOKEN glineage backfill marquez --url http://marquez:5000 --after 2026-11-01T00:00:00Z --before 2026-12-01T00:00:00Z --namespace billing-airflow
```

- **Which token.** Send under the token of the source whose producer emitted the events. GLineage keys a run by its source, so the same run sent under another source would be counted twice. The source's scopes must admit the jobs first.
- **Which period.** `--after` is inclusive and `--before` exclusive. End the period where live ingest began. An event GLineage already received is counted as already received, so a period that overlaps live ingest, or a second backfill, counts nothing twice.
- **What it sends.** Marquez serves each event from its own model, which writes every property it knows and the event left out as null. OpenLineage doesn't allow null there, so the command drops each null member and sends the rest. That gives back the event as its producer sent it, so GLineage recognises the events it already holds. An event Marquez changed in any other way is refused with `409 event_conflict`, and never counted twice.
- **Reading.** Marquez orders events by event time alone, and paging by offset could skip or repeat events that share a time. So the command reads by time slice, each in one request. A slice that fills `--limit`, 1,000 events by default, is halved and read again. `--namespace` keeps only the runs of jobs in one namespace, because Marquez can't filter by namespace.
- **The result.** The command prints how many events it read, and how many were accepted, already received, conflicting, out of scope, too large or malformed. It lists each event refused, and exits 1 if any was refused for a reason other than having already been received. `--json` prints the result as one object.
- **Coverage.** Backfilled events carry no checkpoints, so for the time before GLineage was connected, a flow with no observed movement stays *unverified*, never *dormant*. A backfilled event inside an interval that a checkpoint already attests invalidates it as a late delivery, as any late event does. Liveness doesn't count backfilled runs, because they arrive long after their event time.

The command needs no Marquez credentials, because Marquez serves its API without them by default. If `MARQUEZ_TOKEN` is set, it is sent as a bearer token, for a Marquez behind a proxy.

## Keep registrations in version control

`discover accept`, the flag forms of `source register` and `agreement activate`, `agreement propose --draft` and `agreement import` each take `--save DIR`. It writes each command to the folder before sending it, named by the UTC time to the microsecond, its place in the run and its command ID. Files from several runs sort in the order they were sent, and a file is never overwritten. A command ID comes from the command's content, so sending a saved file again, through the file form of its command, returns the original receipt.

To register a new deployment from saved files, send every file except the aliases. An alias needs its unregistered endpoint to be known, and a new deployment has received no runs. Its runs resolve through the mappings instead, as `check_m12` shows.

## Upgrade, back up and roll back

The service applies migration `0013` on startup. It adds an index on the refusals by source, for the scope suggestions, and the table of imported documents. It doesn't rebuild the projection. Reports keep rule version `phase2-draft-2`: origins and pending proposals are on rows and agreement reads, not in findings, so finding histories don't change. Imported documents are registry commands, which keep no raw submission, so raw reduction keeps them, as it keeps contract documents.

Take a backup before you upgrade, as the [M5 backup check](m5-release.md#verify-a-backup-and-restore) describes. An earlier service refuses to start on a database with migrations it doesn't know, so rolling back means restoring that backup, and everything recorded since the backup is lost.

## Timings

`tools/long_ledger.py --hours 672 --discovery 2000` builds the pilot profile's 28 days, 360,375 ledger entries. In its last hour, 2,000 runs read 100 datasets that no mapping covers, and 200 runs of 20 jobs outside the source's scopes are refused. Through the API in process, over five reads each:

| Read | What it returned | p95 |
| --- | --- | --- |
| Endpoint groups | 4 groups holding all 100 unregistered endpoints | 182 ms |
| Scope suggestions | 1 suggestion covering the 20 refused jobs | 6 ms |
| Drafts of an issued report | 100 drafts, citing 2,000 observations | 77 ms |
| One draft | 20 observations | 16 ms |

Each is well within the pilot's report budget of 2,000 ms. With the same discovery traffic on two hours, the endpoint groups took 11 ms, so they grow with the ledger. The other reads don't.

## What later milestones add

- **The browser.** M13 shows discovery and drafts in the browser, with the other registry writes.
- **Boundaries.** Evidence can't show a boundary's direction or counterparty, so operators register boundary endpoints by hand.
- **Other backends.** Backfill from other OpenLineage backends can follow through the same command, and imports from marketplaces or ticketing systems are planned for Phase 6.
