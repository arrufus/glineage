# M0 build contracts and verification

The M0 build freezes a local MVP contract and provides a reproducible test environment. [The product specification](../GLineage%20Product%20Specification.md) governs behaviour. [The OpenAPI draft](../contracts/openapi.yaml) records the selected HTTP shapes and [the implementation plan](../GLineage%20Implementation%20Plan.md) sequences the runtime work.

## Choices made for the build

- Use one Python 3.12.12 project, with the HTTP server and PostgreSQL driver in the `server` extra. `uv.lock` pins the project environment. Airflow runs in a separate environment with Python 3.12 and its own `tools/airflow-lock.txt`.
- The first PostgreSQL migration creates the ledger and its single head row. The M1 writer locks the head row, appends normalized evidence and advances the head in the same transaction. A commit becomes the unit of durability for both the receipt and its checkpoint position. One projector will advance its checkpoint in the transaction that updates the read model.
- The schema catalogue vendors the [OpenLineage 2-0-2 schema](https://openlineage.io/spec/2-0-2/OpenLineage.json), with its bytes checked in tests. GLineage accepts that core schema URL and its `RunEvent` pointer on the ingest route. It validates its own custom facet keys offline and preserves unrelated custom facets as opaque metadata. A scope can confirm a cross-run transit delivery using `glineage_share.deliveryId` on both sides.
- The six local facet definitions use `schemas.glineage.example` for their draft schema URLs. Select an owned host and issue the public schema version there for distribution. A released URL permanently identifies one schema definition. M6 issued version `0-2-0` under `arrufus.github.io/glineage`, as the [M6 guide](m6-pilot-readiness.md#facet-schema-identity) describes.

## HTTP and CLI contract

Submit a single OpenLineage payload to `POST /api/v1/lineage` with a scoped bearer token. A committed result returns `201` with `receiptId`, `checkpoint` and `receivedAt`. An identical replay returns `200` with the original receipt. The checkpoint in a receipt is a ledger position. The checkpoint in a read response is the position the projector has reached.

| Result | Response |
| --- | --- |
| Invalid JSON or invalid run envelope | `400` with a quarantine receipt when an authorized submission can be recorded. |
| Invalid token or insufficient authority | `401` for invalid credentials, `403` for an authenticated caller outside the permitted scope. Include a diagnostic receipt when the event was recorded. |
| Conflicting event, command or effective interval | `409` with a stable error code. Include a receipt where recorded. |
| Unsupported schema or facet | `422` with a stable error code and validation path where applicable. |
| Projection below a requested minimum | `202` with `checkpoint`, `minCheckpoint` and `Retry-After`. |

Registry writes use a versioned JSON file with `version`, `commandId`, `kind` and `data`. The CLI sends the same command to the API. Check authorization before recognizing a replay. An authorized retry with the same ID and command returns its original receipt. A changed command under that ID returns a conflict.

| Registry kind | `data` fields | Authority |
| --- | --- | --- |
| `register_endpoint` | `endpointId`, `endpointType`, `environment`, `partyId`. Boundary endpoints also carry `direction` and `counterparty`. A transit designation is optional. | Operator |
| `register_mapping` | `entityKind`, `namespace`, `name`, `endpointId`. `name` may be exact or a prefix with a terminal `*`. | Operator |
| `register_source` | `sourceId`, `environment`, `jobScopes`, and optional `jobEndpointIds`, `delegatedEndpointIds` and `inputSchemaShowsColumnsRead`. The deployment auth configuration binds principals to source IDs. A monitor-only source can have an empty job scope list. | Operator |
| `register_scope` | `scopeId`, `sourceId`, `endpointId`, `direction`, `dataset`, explicit `counterpartyEndpointIds` or an explicit all-counterparties flag, `effectiveFrom`, and optional `effectiveTo` and heartbeat override. | Operator |
| `set_alias` | `fromEndpointId`, `toEndpointId`. | Operator |
| `propose_agreement` | `agreementId`, `revisionId`, `providerId`, `consumerId`, `purpose`, `selectors`, `validFrom`, and optional validity end, cadence, volume limits, permitted attributes and contract references. | Authorized provider or consumer party |
| `activate_agreement`, `amend_agreement`, `suspend_agreement`, `terminate_agreement` | `agreementId`, `revisionId`, optional `effectiveAt` and `expectedPredecessorRevisionId` for amendment. `effectiveAt` defaults to receipt time. | Authorized provider party |
| `supersede_contract_version` | `providerId`, contract type, ID, version and effective time. | Authorized provider party |
| `register_contract` | `providerId`, contract type, ID, version, `mediaType`, `document` and an optional `digest`. See the [M7 plan](m7-contract-registry-plan.md#how-registration-works). | `contract:write` and the authorized provider party |
| `set_classification_scale` | `labels`, lowest first, and `reason`. See the [M9 plan](m9-classification-adoption-plan.md#the-classification-list). | `classification:write` |
| `set_dataset_classification` | `namespace`, `name`, `classification` and `reason`. A null `classification` clears the override. | `classification:write` |
| `register_policy` | `policyId`, `policyVersion`, `title`, `unknown` and `rules`, and optional `description` and `environments`. Each version must be newer than the last. See the [M15 plan](m15-policy-checks-plan.md#policies). | `policy:write` |
| `register_schedule`, `close_schedule` | A schedule's `scheduleId`, `revision`, `environment`, `startsAt` and `intervalSeconds`, and optional `lookbackSeconds`, `settleSeconds`, `policies` and `notify`. A closure's `scheduleId`, and optional `effectiveAt` and `reason`. `effectiveAt` defaults to receipt time. See the [M15 plan](m15-policy-checks-plan.md#schedules). | `report:issue` |

The [M2 guide](m2-agreements-reports.md) documents the implemented CLI commands. The server checks party and endpoint authority. Producer and monitor credentials carry only their scoped write grants. Graph queries, normalized evidence and issued reports require an explicit reader grant. Operators inspect raw diagnostics. Explicit issuance can be granted to authorized stewards and returns the report ID and checkpoint. The reader grant controls access to report contents.

## Conformance fixtures

Each case names its schema versions, rule settings and an ordered sequence of acts by named test actors. `at` sets the simulated receipt or request clock. An ingest step supplies an inline payload or a reference to a captured event. Report expectations pin the exclusive event-window end `T`, materialized ledger checkpoint `K`, expected observations, findings and denominators. `pytest` validates these fixtures against the M0 contract. Later runtime milestones execute the expected graph and report outcomes.

- [Plain Airflow case](../conformance/plain-airflow.case.json) uses two authentic provider events. The input appears on `START` and the same run completes without repeating the dataset.
- [Checkpoint completeness case](../conformance/checkpoint-completeness.case.json) holds the report end at 12:00 UTC. A complete interval through 11:00 produces dormancy. A known gap at a later ledger checkpoint changes the expected result to unverified even with a fresh heartbeat.
- [Schema drift case](../conformance/schema-drift.case.json) (AC-17, from M8) registers the [ODCS customer contract](../conformance/contracts/odcs/customer-contract.odcs.yaml) and an agreement that cites it. A run whose schema drops `email`, retypes `customer_id` and adds `loyalty_tier` produces drift. The same read without a schema stays governed, and its schema check is unknown.
- [Out-of-scope attributes case](../conformance/out-of-scope-attributes.case.json) (AC-18, from M8) permits `customer_id` and `address`. A run whose column lineage reads `customer_id`, `address.city` and `email` produces out-of-scope attributes, ranked above the drift its retyped `customer_id` also causes. The same read without column lineage stays governed, and its attribute check is unknown.
- [Classification case](../conformance/classification.case.json) (AC-19, from M9) registers the ODCS customer contract, sets a classification list and overrides two datasets. A run reads four datasets and claims one is `public`. The report ranks the undeclared flows by classification: an override's `restricted`, an override's `confidential` despite the claim, the contract's `internal`, then the unclassified dataset.
- [Contract adoption case](../conformance/contract-adoption.case.json) (AC-20, from M9) has three consumers pin version 2.1.0 of the ODCS customer contract. One moves to 2.2.0, then the provider supersedes 2.1.0. The report gives the two remaining consumers *Version lag*, and the runner checks that the adoption view agrees.
- [Agreement import case](../conformance/agreement-import.case.json) (AC-31, from M12) registers the ODCS customer contract and receives one run that reads the customer table. The consumer imports a usage agreement that cites the contract, and a data product with two input ports, one of which cites it. Each import proposes what it can and appends its proposals after its own receipt, so the next checkpoint the case states is past the import's. Both imports again return their original receipts, and a changed usage agreement under the same identity is refused. The report's flow stays undeclared, and the runner checks that both proposals await its provider.
- [Boundary transfers case](../conformance/boundary-transfers.case.json) (AC-35, from M14) registers three boundary endpoints: an SFTP gateway to a bank, a partner's API and a vendor's landing zone. The gateway takes the customer table, classified `confidential`, with no agreement. The partner takes orders under an agreement that cites a data sharing agreement by reference, and billing reads the vendor's feed. The report finds the gateway's flow and the vendor's feed undeclared, and the partner's flow governed. The runner issues the report, then checks that the transfer register lists the two outbound transfers first, the classified one ahead, with each one's authority and finding.
- [Facet examples](../conformance/facet-examples.json) exercise valid and invalid forms at each of the six supported facet definitions.

## Reproduce the live checks

Run the [local development tests](../README.md#development-setup) against the disposable Compose database. To install the packaged migrations in the development database, set `GLINEAGE_DSN` and run `uv run --locked --extra server python -m glineage.db`. The migration runner checks prior script contents, serializes startup and rolls back the transaction on failure.

```sh
uv venv --python 3.12.12 .venv-airflow
uv pip sync --python .venv-airflow/bin/python tools/airflow-lock.txt
.venv-airflow/bin/python tools/capture_airflow.py /tmp/glineage-m0-airflow-run.json
docker compose --profile compatibility up -d --wait marquez
uv run --locked python tools/check_marquez.py /tmp/glineage-m0-airflow-run.json \
  --expect conformance/marquez-0.50.0.expected.json
docker compose --profile compatibility down
```

The receiver verifies the Airflow transport path and bearer header over local HTTP. The sample operator uses the provider's operator lineage interface to place the input on `START`. It emits plain OpenLineage payloads through the real provider. The Marquez test validates the payloads with the GLineage schema validator and checks HTTP responses and event history separately. Docker needs amd64 support for the pinned Marquez image.

| Tested combination | Observed result |
| --- | --- |
| Airflow 2.11.2, provider 2.21.0, OpenLineage client and integration-common 1.55.0 | The local HTTP receiver accepted task `START` and `COMPLETE` with the expected bearer header and a shared run ID. The input was present on `START`. |
| Marquez 0.50.0, PostgreSQL 16.14 | Both plain and both enriched run updates returned `201`. Marquez's event-history endpoint returned all six custom facet variants with their content intact. [Recorded baseline](../conformance/marquez-0.50.0.expected.json) |

On 23 November 2026, all 45 pytest cases passed from a clean wheel installation against the disposable PostgreSQL instance. The locked Airflow capture and the Marquez compatibility baseline also passed. The CI workflow and Compose configuration passed local validation. The hosted CI workflow is configured to run both jobs from a clean checkout. Repeat the matrix against the implemented GLineage HTTP service for the MVP release.
