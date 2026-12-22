# M12 · Discovery and agreement onboarding · Plan

**Status** Complete. All seven steps are done, and CI passed on the merge to main. On 21 December 2026 the product owner confirmed the two choices made in the build: a data product that lists its team's members is refused (step 4), and a backfill drops the nulls Marquez adds (step 5) · 21 December 2026

M12 lets people start on pipelines that already emit OpenLineage without writing registry files by hand. GLineage suggests the endpoints, mappings and source scopes its evidence shows, and drafts agreements for the undeclared flows a report finds. It imports agreements that already exist as Data Usage Agreement Specification or Open Data Product Standard files, and it backfills history from Marquez so the first report isn't empty. Every suggestion is a registry command that a person accepts, under the grants they already hold. The [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#m12--discovery-and-agreement-onboarding) defines the milestone, and its exit is:

> The registry starts with only a source. An operator and a steward reach a report in which every flow is either governed or has a proposal awaiting its provider. Neither writes a command file.

M12 builds on the registry and ledger from the MVP, on [M7](m7-contract-registry-plan.md)'s stored documents, on [M8](m8-schema-drift-attributes-plan.md)'s column evidence and on [M9](m9-classification-adoption-plan.md)'s rule for which contracts describe a dataset. Code links point at the lines as they stand at commit `d53d67b`.

## Decisions

The product owner confirmed the two Phase 3 decisions that govern M12 on 20 December 2026.

| Decision | Choice | Why |
| --- | --- | --- |
| How much evidence a drafted term needs (Phase 3 decision 5) | Cadence and volume from at least five observations. Attributes from any column lineage. A contract only through a registered mapping. Otherwise the term is left out. | A term drawn from too little evidence would raise findings the steward didn't mean to agree. |
| Import formats and versions (Phase 3 decision 6) | Data Usage Agreement Specification and Open Data Product Standard files, at the versions current at kickoff. Imports only propose, and never activate. | They are the open formats that already hold agreements. Activation stays with the provider's party. |

[Design choice 11](#design-choices) pins the versions current on 20 December 2026. The product owner also confirmed the plan's thirteen [design choices](#design-choices) on the same day.

## Where M12 starts

| Input | State at `d53d67b` |
| --- | --- |
| Unregistered endpoints | Each dataset or job that no mapping covers gets an endpoint of its own, `urn:glineage:unregistered:` and a key of its kind, environment, namespace and name ([models.py:287](../src/glineage/models.py#L287)). `glineage graph endpoints` lists them among the registered ones, 100 to a page, with no filter. Nothing groups them or suggests a registration. |
| Mapping rules | Registration checks only that the endpoint exists. At resolution the latest rule for each namespace and selector counts, and the most specific selector wins: an exact name, then the longest prefix ([storage.py:91](../src/glineage/storage.py#L91)). So a new rule can take names from another endpoint, and nothing refuses it. The Phase 3 plan said the registry refuses ambiguous rules. It doesn't, and this plan corrects it. |
| Runs keep their mappings | A run's job and datasets resolve at its first event and stay that way ([storage.py:690](../src/glineage/storage.py#L690)). A new mapping changes later runs only. `set_alias` relinks earlier evidence, and it accepts an unregistered endpoint as its source ([storage.py:281](../src/glineage/storage.py#L281)). |
| Out-of-scope submissions | A run from a job outside its source's scopes is refused with `job_out_of_scope` ([storage.py:703](../src/glineage/storage.py#L703)). The refusal is a `diagnostic` ledger entry that names the source and the job ([storage.py:71](../src/glineage/storage.py#L71)). An operator can read one by its receipt ([query.py:400](../src/glineage/query.py#L400)), but nothing lists them. |
| Agreements | A proposal needs a purpose, at least one selector and `validFrom` ([agreements.py:71](../src/glineage/agreements.py#L71)). Nothing records how a proposal was made, and unknown fields are refused. Either endpoint's party may propose. Only the provider's party activates ([agreements.py:216](../src/glineage/agreements.py#L216)). |
| Evidence for terms | Report rows embed each observation's event time and output row count. Column evidence and volume measurements are on the projected observations, which the API serves only by environment. |
| Stored documents | A contract document is kept in the ledger with its SHA-256 digest, keyed by provider, type, ID and version. The same document returns the original receipt, and a changed one is refused ([contract_registry.py:48](../src/glineage/contract_registry.py#L48)). The pattern suits imported documents. The code is specific to contracts. |
| Marquez | Version 0.50.0 is pinned by digest in [compose.yaml](../compose.yaml). [check_marquez.py](../tools/check_marquez.py) reads its events API to check that facets survive (AC-10). Nothing in the service reads Marquez. |
| Getting started | [Part 3](getting-started.md#part-3--set-glineage-up-for-your-own-pipelines) writes nine command files before its report shows two governed flows. |
| The CLI | Every registry command is sent from a file. |

## Scope

**In M12**

- Endpoint discovery: groups of unregistered endpoints, each with the endpoint, mapping and aliases that would register it, or a reason it is flagged
- Source scope suggestions from the out-of-scope submissions a source has sent
- Agreement drafts from an issued report or a preview, with each term's basis, and proposals that record they were drafted from evidence
- Agreement import from Data Usage Agreement Specification documents and Open Data Product Standard input ports, as proposals, with each document kept in the ledger under its digest
- Backfill from Marquez's lineage events API through ordinary ingest
- CLI commands that build registry commands from flags and suggestions, and save them for CI
- Report rows that list the proposals awaiting their provider for an undeclared flow
- Migration `0013`, OpenAPI, CLI and conformance updates, and an end-to-end check, `tools/check_m12.py`
- Part 3 of the getting-started guide, rewritten so that it writes no registry command by hand

**Not in M12**

- **Discovery and drafts in the browser.** M13 adds them, with the other registry writes.
- **Suggestions for boundary endpoints.** Evidence can't show a direction or a counterparty. Operators register boundaries by hand.
- **Readmitting refused events.** An accepted scope admits later runs. Earlier ones come from the producer sending again, or from a backfill.
- **Backfill from other backends,** and from Marquez's other APIs. Other OpenLineage backends can follow through the same command.
- **Imports from marketplace or ticketing APIs** (Phase 6), and other agreement formats.
- **Making the Data Usage Agreement Specification GLineage's own file format.** The concept definition leaves this question open, and M12 leaves it open ([design choice 11](#design-choices)).
- **Rule changes.** Reports keep rule version `phase2-draft-2` ([design choice 13](#design-choices)).

## How it works

### Endpoint discovery

`GET /api/v1/discovery/endpoints` reads the graph at a checkpoint, under `graph:read`, and groups the unregistered endpoints of one environment.

- **Groups.** A group holds the unregistered endpoints of one kind, dataset or job, in one environment and one namespace. Its selector is the longest name prefix that all its names share, cut after the last separator (`.`, `/` or `:`), followed by `*`. A group with one name uses that name exactly. `split=N` divides groups at the next N name segments, for a namespace that holds more than one system ([design choice 2](#design-choices)).
- **What a group shows.** Each group lists the unregistered endpoints it covers, and for each the edges and observations that involve it, and its first and last observed movement.
- **What a group proposes.** Three kinds of registry command, in the order they must be sent:
  - `register_endpoint`, with a suggested ID the operator can change, such as `store://crm-db/crm.public` for datasets or `app://billing-airflow` for jobs. Datasets suggest `data_store` and jobs `application`. The environment is the group's. There is no party ([design choice 3](#design-choices)).
  - `register_mapping`, from the group's namespace and selector to that endpoint
  - `set_alias`, from each unregistered endpoint in the group to that endpoint, because a run keeps the mappings it started with ([design choice 1](#design-choices))
- **Status.** A group is `suggested`, or one of these:
  - `aliases_only`. A registered rule already matches every name, but the runs started before it. The group proposes only the aliases, to that rule's endpoint.
  - `flagged`, with a reason. `takes_names_from_rule` means the new selector would win over a registered rule for names that rule resolves now, and the group names that rule. `replaces_rule` means a rule with the same namespace and selector exists, and the later one would replace it. `alias_refused` means an alias would fail the registry's alias checks.

  Every unregistered endpoint is in exactly one group. A flagged group is shown but can't be accepted through discovery. An operator who means the change registers it by hand.
- **Group IDs.** A group's ID is a digest of its kind, environment, namespace and selector, so it stays the same between reads while the evidence does.
- **Accepting.** `glineage discover accept GROUP --party PARTY` builds the group's commands and sends them in order. `--endpoint-id` and `--endpoint-type` change the suggestion. `--save DIR` keeps the command files. Once the aliases are applied, reports show the registered endpoint, and a rebuild reproduces it, because aliases are ledger commands.

### Source scope suggestions

`GET /api/v1/discovery/scopes?sourceId=` reads the `job_out_of_scope` diagnostics a source has received since its latest registration, under `diagnostics:read`. Migration `0013` adds an index so that the read doesn't scan the ledger.

- Refused jobs are grouped by namespace, with the same prefix rule as endpoints. Each suggestion lists the jobs, how many runs were refused, and the first and last refusal.
- A suggestion proposes the source's registration again with the scope added, because `register_source` replaces the whole binding ([storage.py:252](../src/glineage/storage.py#L252)). It keeps every scope and endpoint the source already has.
- `glineage discover accept` sends it, as for endpoint groups. Once accepted, the refusals predate the source's latest registration, so the suggestion disappears.
- Runs already refused stay refused. The producer's next runs are admitted. Earlier runs come from the producer sending them again, or from a [backfill](#backfill-from-marquez) ([design choice 4](#design-choices)).

So an operator can register a source with no scopes, connect its producer, and scope it from what it sent.

### Agreement drafts

`POST /api/v1/discovery/agreements` drafts a proposal for each undeclared flow in an issued report, given its ID, or in a preview, given the preview's settings. It reads under `graph:read` and stores nothing. A request can name the rows it wants.

A draft covers one row: one provider, one consumer and one dataset ([design choice 5](#design-choices)). It reads the observations the row cites, by their receipts, from the projected observations, which keep column evidence and volume measurements. Each term names its basis:

| Term | Drafted from | Left out when |
| --- | --- | --- |
| `providerId`, `consumerId`, `selectors` | The row's endpoints, and the exact namespace and name of its dataset | Never |
| `validFrom` | The earliest observation the row cites | Never |
| `cadenceSeconds` | The median gap between successive deliveries, rounded up to a whole second. The report's default tolerance applies. The draft lists any observed gap that the tolerance wouldn't admit. | Fewer than five observations |
| `volumeLimits` | The smallest and largest delivery measurement, on a delivery basis, in rows when every measurement counts rows and otherwise in bytes. The report's default tolerance applies. | Fewer than five delivery measurements |
| `permittedAttributes` | Every attribute the observations show was read or moved, from column evidence as M8 counts it ([design choice 7](#design-choices)) | No observation has column evidence |
| `contractRefs` | The provider's contract that describes the dataset, by M9's rule, pinned to its newest registered version that describes it | No contract of the provider's describes the dataset |
| `purpose` | Nothing. A person writes it. | Always |

A draft has no `cadenceTolerance` and no volume `tolerance`, so the report's defaults apply when it is checked, as they do now ([movement_checks.py:10](../src/glineage/movement_checks.py#L10)). Agreement and revision IDs come from the edge and the draft, and the person proposing can change them.

**Proposing a draft.** `glineage agreement propose --report REPORT --draft DRAFT --purpose TEXT` fetches the draft, adds the purpose, and sends a `propose_agreement` whose new `origin` field cites the report and the draft. Only drafts from issued reports can be proposed, so every origin points at a record that can't change ([design choice 6](#design-choices)).

- The registry drafts again from the report, and keeps that draft in the proposal's ledger entry. A reader can then compare the agreed terms with what the evidence gave, even if the person proposing changed them.
- It refuses the origin with `422 draft_not_found` when the report has no undeclared row for the draft.
- A client can't send an import origin. Only the [import command](#agreement-imports) records one.

**Seeing proposals.** A proposal changes no finding. A row with an undeclared flow gains `pendingProposals`, listing each proposed revision whose selectors cover its dataset, with its origin ([design choice 12](#design-choices)). That is how a report shows a flow that awaits its provider. Agreement reads, and the agreement each report row names, show every revision's origin.

### Agreement imports

A new registry command, `import_agreements`, under `agreement:write`, turns a document into proposals:

```json
{
  "version": 1, "commandId": "import-billing-duas-1", "kind": "import_agreements",
  "data": {"format": "DUAS", "consumerId": "app://billing", "document": "…", "mediaType": "application/yaml",
           "digest": "sha256:…"}
}
```

1. **Read and validate.** The document is read as JSON, or as YAML under the same YAML 1.2 core reader as contracts ([yaml_document.py](../src/glineage/contract_adapters/yaml_document.py)). It is validated against the vendored schema of the version it names. `digest` is optional, and a declared digest that differs is refused, as for contracts.
2. **Identity.** A Data Usage Agreement Specification document is identified by its `id`. An Open Data Product Standard document is identified by its `id` and its `version`, which may be absent. The same identity and digest return the original receipts. A different digest under the same identity is refused with `409 import_conflict`, which names the registered digest.
3. **Items.** A Data Usage Agreement Specification document has one item. A data product has one for each input port.
4. **Provider and datasets.** An item names a contract: `provider.dataContractId` in a usage agreement, `contractId` on an input port. GLineage looks for contracts registered under that ID, of any supported type. Exactly one provider must have registered it. That provider is the proposal's provider, and the contract's datasets, as its adapter derives them, are the selectors. The contract is pinned to the port's `version` if that version is registered, and otherwise to the newest registered version ([design choice 9](#design-choices)).
5. **Terms.** A usage agreement gives its `purpose`, its `startDate` as `validFrom` and its `endDate` as `validTo`, both at 00:00 UTC, the end date on the following day. A data product gives its `description.purpose`, or the import command's own `purpose` if the product has none. Its `validFrom` is the time GLineage receives the import. Neither format states a cadence, a volume or attributes.
6. **What isn't proposed.** An item that can't be proposed is listed in the receipt with a reason: no contract cited, the contract isn't registered, more than one provider registered it, the contract names no dataset GLineage can match, the input port is deprecated, the usage agreement was rejected, or there is no purpose. A usage agreement that cites no registered contract can still be proposed if the import names `providerId` and `selectors` itself.
7. **Recording.** The document's ledger entry and one proposal for each item are appended together, under the ledger lock. Each proposal has its own receipt, and an `origin` that names the format and version, the document's identity and digest, the item, and the status the document gave. Agreement IDs are `duas:` and the document's `id`, or `odps:`, the product's `id` and the port's name. Revision IDs come from the digest. A new version of a data product therefore proposes new revisions of the same agreements.
8. **Authority.** For each proposal, the principal must hold the provider's or the consumer's party, as for any proposal. If any item fails this, the whole import is refused.
9. **People.** A usage agreement whose consumer is a `userId` is refused with `422 consumer_is_person` before anything is stored ([design choice 10](#design-choices)).

A usage agreement's `status` doesn't activate anything. `requested` and `approved` become proposals, and the origin keeps the status the document gave. `rejected` is listed and proposes nothing.

`glineage agreement import FILE --format duas|odps --consumer ENDPOINT` builds and sends the command. `--purpose`, `--provider` and `--selector` fill gaps, and `--save DIR` keeps the command file.

### Backfill from Marquez

`glineage backfill marquez --url URL --after T --before T` reads Marquez's lineage events and sends each one, without the nulls Marquez adds (see step 5's progress), to `/api/v1/lineage` under `GLINEAGE_TOKEN` ([design choice 8](#design-choices)). `--namespace` keeps only the runs of jobs in one namespace, because Marquez's API can't filter by namespace.

- **Which token.** The token must be the source whose producer emitted the events. GLineage keys a run by its source ([storage.py:469](../src/glineage/storage.py#L469)). So the same run sent again under the same source is recognised, but under another source it would be counted twice.
- **Which period.** The period should end where live ingest began. Marquez stores each event in its own model and serves it re-serialized ([OpenLineageDao.java](https://github.com/MarquezProject/marquez/blob/0.50.0/api/src/main/java/marquez/db/OpenLineageDao.java)). An event GLineage already received live may therefore differ from Marquez's copy, and it is refused with `409 event_conflict` rather than counted twice.
- **Reading.** `GET /api/v1/events/lineage` takes `after`, which is inclusive, `before`, which is exclusive, `sortDirection`, `limit` and `offset`. It returns only run events, ordered by event time alone, with a `totalCount` that also counts dataset and job events. Pages by offset could skip or repeat events that share an event time, so the command reads by time slice instead. Each slice is read in one page, with a limit larger than it holds. A slice that fills its limit is halved and read again. `totalCount` isn't used.
- **The result.** The command prints how many events were read, and how many were accepted, already received, conflicting, refused as out of scope, too large or malformed. It exits 1 if any event was refused for a reason other than having already been received.
- **Coverage.** Backfilled events carry no checkpoints. So for the time before GLineage was connected, a flow with no observed movement stays *unverified*, never *dormant*. A backfilled event inside an interval that a checkpoint already attests invalidates it as a late delivery, as any late event does ([coverage_notices.py:139](../src/glineage/coverage_notices.py#L139)). Liveness doesn't count backfilled runs, because they arrive long after their event time ([signals.py:18](../src/glineage/signals.py#L18)).
- **Facets.** Marquez keeps GLineage's facets, which `check_marquez` verifies for each placement.

The command needs no Marquez credentials, as Marquez serves its API without them by default. If `MARQUEZ_TOKEN` is set, the command sends it as a bearer token, for a Marquez behind a proxy.

### Commands without files

- `glineage source register --source-id ID --environment ENV` registers a source with no scopes.
- `glineage agreement activate --agreement-id ID --revision-id ID` activates a revision. `--effective-at` schedules it.
- `discover accept`, `agreement propose --draft` and `agreement import` build their commands, as described above.
- Every command the CLI builds takes `--save DIR`, which writes the command file before sending it. Its command ID is derived from its content. Sending the saved file later, through the existing file commands, returns the original receipt, so a team that keeps registrations in CI can commit the files ([design choice 13](#design-choices)).

## Storage, projection and replay

- **Migration `0013`.** It adds an index on the `job_out_of_scope` diagnostics by source, for the scope read. It also adds a table of imported documents, keyed by format, identity and digest, as `0007` does for contract documents.
- **Ledger kinds.** The imported document is a new ledger kind, which the projector passes over, as it does classification commands. Its proposals are ordinary `propose_agreement` entries. The projector must know the new kind, or the first import would stop projection, as the first classification command did in M9.
- **Raw reduction.** Imported documents are registry commands, which keep no raw submission, so they survive `reduce-raw` as contract documents do.
- **No rebuild.** Only new commands carry an origin, and the other additions are reads, so an upgraded projection already matches a rebuild.
- **Rule version.** No rule changes. `origin` and `pendingProposals` are on rows and agreement reads, not in finding details, so finding histories don't change, and reports keep `phase2-draft-2`.

## Interfaces

- **Registry.** `import_agreements`, under `agreement:write`. Proposals gain an optional `origin`.
- **Reads.** `/api/v1/discovery/endpoints` and `/api/v1/discovery/agreements` need `graph:read`. `/api/v1/discovery/scopes` needs `diagnostics:read`, because diagnostics are operator records. Each reads at a checkpoint and takes `minCheckpoint`.
- **OpenAPI.** It gains:
  - the three routes, and components for endpoint groups, scope suggestions, drafts, origins and import receipts
  - `origin` on proposals and agreement reads, and `pendingProposals` on report rows, both optional
  - branches of `RegistryCommand` for `import_agreements`, and for `register_endpoint`, `register_mapping` and `set_alias`, which it lacks today and which discovery builds
- **CLI.**
  - `discover endpoints`, `discover scopes`, `discover agreements` and `discover accept`
  - `agreement propose --draft` and `agreement import`
  - the flag forms of `source register` and `agreement activate`
  - `backfill marquez`
  - `report show` prints the proposals awaiting each undeclared flow.
- **Conformance.**
  - `agreement-import.case.json` covers AC-31's refusals and repeats in registry steps.
  - Case format 1 can't express the discovery reads, so the runner checks them, as M8's and M9's runners check what the format can't.

## Work plan

Each step ends with its tests passing against PostgreSQL 16.14.

| Step | Work | Tests | Done when |
| --- | --- | --- | --- |
| 1 · Discovery reads | Endpoint groups and scope suggestions, the two reads, and the diagnostics index in migration `0013` | Grouping by kind, environment and namespace, prefixes and splits. `aliases_only`, and each flag reason. Every unregistered endpoint in one group. Stable group IDs. Scope suggestions keep the existing binding, and disappear once accepted. | Both reads return every unregistered endpoint and refused job, grouped, with the commands that would register them. |
| 2 · Accepting | `discover accept`, the flag form of `source register`, saved commands, and the missing OpenAPI branches | Acceptance resolves the group's endpoints in reports, and a rebuild reproduces them. Flagged groups can't be accepted. Saved files replay to the original receipts. | An operator registers what discovery suggests without writing a file. |
| 3 · Drafts | The draft read, `origin` on proposals, `agreement propose --draft`, the flag form of `agreement activate`, and `pendingProposals` on rows | Each term at five observations and at four. Gaps the tolerance wouldn't admit. Rows, bytes and measurements on other bases. Column evidence from lineage and from flagged input schemas. Contracts by derived and mapped identity. Purpose required. An origin with no matching row. A proposal changes no finding, and activation makes the flow governed. | AC-30 passes. |
| 4 · Imports | Both formats, their vendored schemas, `import_agreements`, the imports table in migration `0013`, and `agreement import` | AC-31. Both versions of the product standard. Every reason an item is listed. Contract pins. Authority. People refused before storage. Raw reduction and rebuild keep documents and proposals. | AC-31 passes. |
| 5 · Backfill | `backfill marquez` | Against a stub Marquez in the test suite: slices that fill and halve, ties on event time, refusals and conflicts, `MARQUEZ_TOKEN`. Against Marquez 0.50.0 in the compatibility job: the backfill gives the graph that live ingest gave, and a second backfill changes nothing. | AC-29's backfill passes. |
| 6 · Interfaces | OpenAPI, CLI output and the conformance case | The OpenAPI test and documents validated against it, CLI output tests, and the case in the runner | The interfaces are documented and tested. |
| 7 · Guide and end-to-end check | Part 3 of the getting-started guide rewritten, `tools/check_m12.py`, a `docs/m12-discovery-onboarding.md` guide, the README link, CI and Phase 3 plan progress | `check_m12` runs AC-29 to AC-31 through the installed CLI and HTTP API, locally and against the image. Part 3 runs as written from a fresh folder. | `check_m12` and the earlier checks pass, the guide writes no registry command by hand, and CI is green. |

Steps 1, 3 and 5 can start together. Step 2 follows step 1, and step 4 follows step 3, whose `origin` it uses. Steps 6 and 7 come last.

The rewritten part 3 registers a source by flags and sends two runs, which are refused. It accepts the scope GLineage suggests, sends the runs again, and accepts the two endpoint groups. It then issues a report with two undeclared flows. The steward proposes both from drafts, and the provider's party activates one. The next report shows one governed flow, and one undeclared flow that awaits its provider.

When M12 is done, a 30-minute task session tests the direction, as M17 step 2 of the Phase 3 plan sets out, once [Phase 3 decision 10](../GLineage%20Phase%203%20Plan.md#decisions-needed) is made.

**Progress, 20 December 2026.**

- **Step 1 is done.** [discovery.py](../src/glineage/discovery.py) serves `/api/v1/discovery/endpoints` and `/api/v1/discovery/scopes`. Migration `0013` adds the index on `job_out_of_scope` diagnostics by source. OpenAPI documents both reads. It also adds the `RegistryCommand` branches for `register_endpoint`, `register_mapping` and `set_alias`, so tests validate the commands discovery builds.
- **Choices made in the build of step 1.**
    - **One flag reason, not four.** Names that a registered rule already resolves form an `aliases_only` group, which targets that rule's endpoint. So a group never takes names from a rule or replaces one, and its aliases always have a registered target. The one conflict left is a group whose members come from sources in several environments. Its reason is `several_environments`, its suggested endpoint has no environment, and accepting it needs `--environment`.
    - **Scope suggestions come from refusals that the current registration still doesn't admit**, not from refusals since the latest registration, as [design choice 4](#design-choices) put it. Accepting one suggestion registers the source again, so counting only from the latest registration would hide the other suggestions. Runs already refused stay refused, as design choice 4 says.
    - A registration admits a job when a job scope matches it, or when the job maps to one of the source's `jobEndpointIds`.
    - Discovery reads every environment by default. With `environment`, it lists the groups that have a member seen from that environment.
    - Discovery resolves names with the same rule as ingest: an exact selector, then the longest prefix. The rule moved into `most_specific_rule` in [storage.py](../src/glineage/storage.py) so both use it.
    - A group ID is the first 12 hexadecimal characters of a key derived from the group's content, so it stays the same between reads while the group doesn't change.
    - Timing the reads on the 28-day long ledger moves to step 7, because the long ledger's generator gives no unregistered names.
- **Step 2 is done.** [cli_onboarding.py](../src/glineage/cli_onboarding.py) adds `discover endpoints`, `discover scopes` and `discover accept`, and the flag forms of `source register` and `agreement activate`. Each command the CLI builds can be saved with `--save`.
- **Choices made in the build of step 2.**
    - **A command ID derives from the command and a basis**, as `cli-<kind>-<24 hexadecimal characters>`. The basis of an accepted suggestion is the checkpoint it was read at. The basis of a source registration built from flags is the time it was built, because registering again replaces the binding, and the same binding may need sending again after another replaced it. An activation has no basis.
    - `discover accept` reads the suggestions again and builds the commands from that read, so it never sends what an older listing showed. A group that is no longer listed is refused.
    - `--endpoint-id` and `--endpoint-type` change the suggested endpoint. `--existing --endpoint-id` maps a group to an endpoint that is already registered.
    - Commands go in order, and the first refusal stops the rest. The CLI says how many were sent.
    - A saved file is named by the UTC time to the microsecond, its place in the run and its command ID. It never overwrites a file, and files from several runs sort in the order they were sent.
    - The flag form of `agreement activate` came with step 2, beside `source register`, rather than with step 3.
- **Step 3 is done.** [drafts.py](../src/glineage/drafts.py) serves `POST /api/v1/discovery/agreements`. A proposal can cite a draft as its `origin`, and the registry keeps its own draft in `origin.draft`. Rows with an undeclared flow list `pendingProposals`, and a row's `activeAgreement` shows its origin. The CLI adds `discover agreements` and `agreement propose --report --draft --purpose`, and `report show` prints each proposal awaiting its provider. OpenAPI documents the read, the origin and the pending proposals.
- **Choices made in the build of step 3.**
    - **A draft finds the observations its row cites by source, run and event time, and a shared receipt.** The projection's endpoints are resolved first, so an alias recorded after the report doesn't lose them. The read waits for the projection to reach the report's checkpoint.
    - **IDs.** A draft ID comes from the row's edge, so every report gives one edge's draft the same ID. The agreement ID comes from the edge too, and the revision ID from the drafted terms. Drafts of one edge from two reports become two revisions of one agreement, and proposing one draft twice is refused with `agreement_revision_exists`.
    - Cadence counts distinct delivery times. The median gap is rounded up, to at least one second.
    - Volume counts only measurements on a delivery basis. The term says how many measurements were on another basis.
    - Attributes are every attribute any cited observation shows. When lineage omits the dataset or can't trace every field, the term says so with `lineageIncomplete`.
    - Contracts come from the row's classification, which M9 resolves at the report's checkpoint. A contract that describes the dataset only through another activated agreement's mapping keeps that mapping in the drafted reference, so the contract checks can join it.
    - Unknown draft IDs on the read give `404 draft_not_found`, listing them. On a proposal, an origin that names no undeclared row of an issued report gives `422 draft_not_found` at `/data/origin`, and so does a report ID that names no issued report.
    - The read is a `POST`, because a preview's settings are a request body.
    - `pendingProposals` lists each revision never activated whose endpoints and selectors cover the row, with its proposal receipt, time, parties and origin. Rows show origins without the registry's draft, which agreement reads include.
    - A report issued before a tolerance setting existed is drafted with the service's tolerance.
- **Step 4 is done.** [imports.py](../src/glineage/imports.py) adds `import_agreements` for Data Usage Agreement Specification 0.0.1 and Open Data Product Standard v1.0.0 and v1.1.0. The three schemas are vendored unmodified, pinned by SHA-256, and credited in the vendor notice. Migration `0013` adds the table of imported documents. The CLI adds `agreement import`. OpenAPI documents the command, its receipt and the import origin.
- **Choices made in the build of step 4.**
    - **A data product that lists its team's members is refused before it is stored**, with `422 product_names_people`. The plan refused only a usage agreement whose consumer is a person ([design choice 10](#design-choices)). But a product's `team.members` names people by username or email, and the ledger keeps documents for good. A product can be imported once its members are removed. This extends design choice 10, and the product owner confirmed it on 21 December 2026.
    - An item whose contract ID one provider registered under more than one contract type is listed with `several_contract_types`, because the item can't say which it means.
    - The provider follows aliases. The selectors are every OpenLineage identity of the pinned version's datasets.
    - Revision IDs are `import-` and the first 16 hexadecimal characters of the digest. A receipt's `resourceId` is the document's ID, and its `revisionId` is the product's version.
    - The proposals an import appends hold the proposal and the import's receipt ID, without a command of their own, so they can't take a command ID a client might use.
    - A usage agreement's end date before its start date is refused as `invalid_document`. An item whose contract's provider is the import's consumer is refused as `invalid_proposal`, because an agreement can't join an endpoint to itself. Input ports that share a name are refused, because the name is part of the agreement ID.
    - Each document is validated against the schema of the version it names. The v1.1.0 schema also accepts v1.0.0 and v0.9.0 documents, but v1.0.0 requires each port's version and contract, which v1.1.0 doesn't. A v0.9.0 document is refused as unsupported.
    - `providerId` and `selectors` apply only to a usage agreement, and are given together.
    - `agreement import` reads the media type from the file's extension and sends the document's digest, so the service checks what it receives. Sending the same file with the same options again builds the same command.
- **Step 5 is done.** [cli_backfill.py](../src/glineage/cli_backfill.py) adds `backfill marquez`. The suite tests it against a stub Marquez, which serves a period's events as Marquez does: ordered by event time alone, at most the limit, with a count the command ignores.
- **Choices made in the build of step 5.**
    - **Each event is sent without the null members Marquez adds, which departs from [design choice 8](#design-choices).** Step 7's check found that Marquez 0.50.0 serves each event from its own model, which writes every property it knows and the event left out as null: `"facets": null` on the run, the job and each dataset, and nulls inside the facets it models. OpenLineage allows no null there, so GLineage refused every event as malformed. The command now drops each null member, which gives back the event as its producer sent it. Against Marquez 0.50.0, a backfill of events already received live finds every one already received, because GLineage's digest ignores key order and spacing. Neither the OpenLineage schema nor GLineage's facet schemas allow null anywhere, so no event GLineage could accept live loses anything. The product owner confirmed this change to design choice 8 on 21 December 2026.
    - **Slices are halved to the microsecond**, which is the finest time Marquez's query takes. A slice one microsecond wide that still fills its limit is read again with a larger limit, up to 64,000 events, because events that share an event time can't be split. Past that, the command stops and says why.
    - `--limit` sets the events per request, 1,000 by default.
    - The result counts each response: `201` as accepted, `200` as already received, `409` as conflicting, `403 job_out_of_scope` as out of scope, `413` as too large, `422` as malformed, and any other status as refused. Each event refused is listed by run, event type and time. `--json` prints the result as one object.
    - The command's `--url` names Marquez. The global `--url` still names GLineage, before the command.
    - **The check against Marquez 0.50.0 moves to step 7**, into `tools/check_m12.py`, which takes a Marquez URL. CI runs it in the job that already starts Marquez for `check_marquez`.
    - The stub Marquez in the suite now serves events with the nulls Marquez 0.50.0 adds, so the suite covers what the check found.
- **Step 6 is done.** The [agreement import case](../conformance/agreement-import.case.json) runs AC-31 through HTTP: two imports, both again, a changed usage agreement refused, and a report whose undeclared flow awaits both proposals. [test_m12_conformance.py](../tests/test_m12_conformance.py) checks what case format 1 can't state: what each import proposed and listed, the refusal's code, the ledger head after the refusal, and each pending proposal's origin, against OpenAPI.
- **Choices made in the build of step 6.**
    - **Case format 1 stays as it is.** An import appends a proposal for each item after its own receipt, so the generic check of the cases now lets the checkpoint after an import go past the import's own. A registry `200` returns an earlier checkpoint, and a refusal keeps the ledger's head.
    - The OpenAPI and CLI output tests of steps 1 to 4 cover the rest of the step, so it adds no other tests.
- **Step 7 is done.** [check_m12.py](../tools/check_m12.py) runs AC-29 to AC-31 and the milestone's exit through the installed CLI and HTTP API. It passed against a local service and against the image built from the working tree, each with Marquez 0.50.0, and `check_m1` to `check_m4` and `check_m7` to `check_m10` passed beside it. CI runs it in both jobs, with Marquez in the compatibility job. On the merge to main, CI passed, with `check_m12` in both jobs and `check_marquez` beside it in the compatibility job. [Part 3 of the getting-started guide](getting-started.md#part-3--set-glineage-up-for-your-own-pipelines) writes no registry command, and its code blocks ran as written from a fresh folder on that image. The [M12 guide](m12-discovery-onboarding.md) covers each command, and the README links it.
- **Choices made in the build of step 7.**
    - **Part 3 of the getting-started guide describes the unreleased version.** Its first step builds the image and installs the tool from the folder part 1 cloned, and it links the guide as 0.2.1 shipped it. Release 0.3.0, in M17, replaces that step with the published image and package.
    - Part 3 issues its reports with `--min-checkpoint` and keeps the report ID in a shell variable, so its commands run as pasted. Suggestion and draft IDs derive from their content, so the guide prints the IDs every reader gets.
    - **The second deployment of the backfill check replays the saved commands without their aliases.** An alias needs its unregistered endpoint to be known, and a new deployment has received nothing. Its backfilled runs resolve through the mappings, so the graphs match apart from the record of the original endpoint, which only aliased runs carry. The M12 guide says so for teams that keep registrations in version control.
    - The check also backfills the first deployment, which received the same events live, and requires every event to be already received. That checks the null-dropping against Marquez itself.
    - [long_ledger.py](../tools/long_ledger.py) takes `--discovery N`, which adds N runs over unmapped datasets and a tenth as many refused runs in the last hour, and times the three discovery reads. A test runs it on an hour.
    - **Discovery reads on the 28-day ledger.** On 360,375 entries, with 100 unmapped datasets read by 2,000 runs and 20 refused jobs, the endpoint groups took 182 ms at p95, the scope suggestions 6 ms, an issued report's 100 drafts 77 ms, and one draft 16 ms, each well within the pilot's report budget of 2,000 ms. With the same discovery traffic on two hours, the endpoint groups took 11 ms, so they grow with the ledger, and the other reads don't. Why isn't known yet, and `--discovery` times them again on any ledger.

## Acceptance

| Criterion | What M12 closes |
| --- | --- |
| AC-29 · Discover and apply suggestions from only a source, and backfill the same period from Marquez | All of it |
| AC-30 · Draft agreements for a report's undeclared flows, and propose and activate one | All of it |
| AC-31 · Import usage agreements and a data product, again, and changed | All of it |

**Quality gates.** All existing tests pass, along with the new M12 tests. `check_m1` to `check_m4`, `check_m7` to `check_m10`, `check_m12` and `check_marquez` pass, and CI is green on the merge to main. Reports issued before the upgrade don't change.

## Design choices

These choices come from this plan, not from the Phase 3 plan. The product owner confirmed all thirteen on 20 December 2026.

1. **Discovery proposes aliases as well as a mapping.** A run keeps the mappings it started with, so a mapping alone would change only later runs, and the report would still show unregistered endpoints. One alias for each unregistered endpoint relinks the evidence already received, and replay reproduces it.
2. **Groups are one for each kind, environment and namespace by default, with the longest name prefix their names share.** A namespace is usually one database or one scheduler. `split` divides a group when it isn't, and the operator sees every name before accepting.
3. **Discovery suggests no party, and no boundary endpoints.** Evidence doesn't show who owns a system, or a boundary's direction and counterparty. The operator names the party when accepting.
4. **Scope suggestions come from refusals since the source's latest registration, and runs already refused stay refused.** Admitting them later would change what GLineage reported when it refused them. A producer's retry or a backfill sends them again.
5. **A draft covers one provider, one consumer and one dataset.** Cadence, volume and attributes are one dataset's evidence. Drafting several datasets into one agreement would give terms that fit none of them. A steward who wants one agreement can merge drafts before proposing.
6. **Only drafts from issued reports can be proposed, and the registry keeps its own draft in the proposal.** An issued report can't change, so the origin can always be checked. Keeping the registry's draft shows whether the person proposing changed the terms.
7. **Attributes come from column evidence as M8 counts it.** That means column lineage, and the input schemas of a source registered as showing only the columns read. Phase 3 decision 5 said "any column lineage". This choice reads it as M8's definition of column evidence, which the product owner confirmed on 30 November 2026.
8. **A backfill sends Marquez's events unchanged, through ordinary ingest, under the source's own token, and nothing marks them.** A second backfill then matches the first, event for event. The gap between an event's time and its receipt already shows that it arrived late. Reading by time slice avoids Marquez's offset paging, which can skip events that share an event time.
9. **An import takes its provider and datasets from the registered contract it cites, pinned to the newest registered version if the document gives none.** Neither format names a dataset. A contract registered by one provider says who provides it and what it covers. The origin records that GLineage chose the pin.
10. **A usage agreement whose consumer is a person is refused before it is stored.** The ledger keeps documents for good, and GLineage records endpoints, not people, as the [pilot profile](m6-pilot-readiness.md#record-the-decision) already does.
11. **The versions are Data Usage Agreement Specification 0.0.1, and Open Data Product Standard v1.0.0 and v1.1.0.** DUAS 0.0.1 is the only version, and its content hasn't changed since mid-2024. ODPS v1.1.0, of 8 September 2026, is current, and v1.0.0 documents are still in use. The schemas are vendored and pinned by SHA-256, as the ODCS adapter pins its schemas. The specification stays an import format beside GLineage's own commands. Whether it should become GLineage's file format stays an open question in the concept definition.
12. **A proposal shows on the report row it would cover, and changes no finding.** The flow stays *undeclared* until the provider's party activates. The row's `pendingProposals` shows that someone has asked.
13. **Reports keep rule version `phase2-draft-2`, and commands the CLI builds carry IDs derived from their content.** No rule changes, so a new rule version would only start new report series, as M11's design choice 2 warned. A content-derived ID makes a saved file replay to its original receipt, and building the same command twice is harmless.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| A prefix groups unrelated datasets under one endpoint | Flows are attributed to the wrong system, and aliases are hard to undo | Groups default to one namespace. Every name is listed before acceptance. `split` divides groups, and the saved command files show what was sent. |
| Drafts rubber-stamp undeclared flows | Flows become governed because they were seen | A person writes the purpose. Only the provider's party activates. Drafts come from issued reports, and the registry keeps the draft beside the agreed terms. |
| Permitted attributes drafted from what was read | A consumer's over-reading becomes what it is allowed | The draft names its basis as observed reads. The contract pin and the provider's review stand between the draft and activation. |
| A cadence drafted from a short window is wrong | The next report shows drift on normal behaviour | Five observations at least. The draft lists the gaps the tolerance wouldn't admit, before anything is proposed. |
| A backfill misses events | History looks thinner than it was | Time slices rather than offsets. The summary counts every event, and the compatibility job compares a backfill with live ingest. |
| Marquez changes events when it stores them | Conflicts with events received live, or lost fields | The backfill ends where live ingest began. `check_marquez` records which facets survive. |
| Marquez has no recent release | The pinned version ages | 0.50.0 is the latest GitHub release. The 0.51 images of March 2025 serve the same events API. The compatibility job pins its version. |
| ODPS v1.1.0 makes `contractId` optional | Many input ports can't be proposed | Each is listed with its reason, and a steward can draft from evidence instead. |
| Imported documents hold sensitive terms | They stay in the ledger for good | Documents are read only under `diagnostics:read`, as contract documents are. A consumer that is a person is refused before storage. |
| Discovery reads slow down on a large graph | Operators wait | The reads use the projection at a checkpoint. Step 1 times them on M11's 28-day ledger. |

## References

- [Data Usage Agreement Specification](https://github.com/datamesh-architecture/datausageagreement-specification), its [JSON schema](https://github.com/datamesh-architecture/datausageagreement-specification/blob/main/datausageagreement.schema.json) and [datausageagreement.com](https://datausageagreement.com)
- [Open Data Product Standard](https://bitol-io.github.io/open-data-product-standard/latest/), its [schemas](https://github.com/bitol-io/open-data-product-standard/tree/main/schema) and [changelog](https://github.com/bitol-io/open-data-product-standard/blob/main/CHANGELOG.md). It isn't the Linux Foundation's Open Data Product Specification, which shares its abbreviation.
- Marquez's [lineage events API](https://github.com/MarquezProject/marquez/blob/0.50.0/api/src/main/java/marquez/api/OpenLineageResource.java) and [OpenAPI specification](https://github.com/MarquezProject/marquez/blob/main/spec/openapi.yml)
- [Phase 3 plan](../GLineage%20Phase%203%20Plan.md), and AC-29 to AC-31 in its acceptance criteria
- [Concept definition · Agreements and contracts](../GLineage%20—%20Concept%20Definition.md#agreements-and-contracts), and its [open question](../GLineage%20—%20Concept%20Definition.md#risks-and-open-questions) on the agreement file format
- [M7 plan](m7-contract-registry-plan.md), [M8 plan](m8-schema-drift-attributes-plan.md) and [M9 plan](m9-classification-adoption-plan.md)
