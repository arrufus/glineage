# M7 · Contract registry and ODCS adapter · Plan

**Status** Complete. All seven steps are done · 30 November 2026

M7 lets a provider register a data contract document with GLineage. GLineage keeps the document in its ledger with a digest, parses it into datasets and properties through an adapter, and keeps the parsed result through raw reduction and replay. M7 adds no findings. M8 uses the parsed contracts for schema drift and out-of-scope attributes, and M9 uses them for classification and adoption. The [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#m7--contract-registry-and-odcs-adapter) defines the milestone, and its exit is:

> An ODCS contract registered with its digest is parsed into schema, properties and classification. A test adapter for a second format passes the same interface tests. Replay reproduces the parsed contract after raw reduction.

Code links point at the lines as they stand at commit `3db2ec5`.

## Decisions

The product owner accepted both M7 decisions on 29 November 2026.

| Decision | Choice | Why |
| --- | --- | --- |
| How contract documents reach GLineage | Providers register each document through the registry. GLineage stores the document in the ledger and never fetches a contract's `location`. | Replay then depends only on the ledger, and the server cannot be made to send requests to an address a caller chooses. |
| Supported ODCS version | ODCS major version 3. The current release is [v3.2.0](https://github.com/bitol-io/open-data-contract-standard/releases/tag/v3.2.0), published on 8 September 2026. Documents with `apiVersion` v3.0.0 to v3.2.0 are accepted. | The Phase 2 plan expected v3.1.0, which v3.2.0 replaced. Bitol describes v3.2.0 as having no breaking changes. |

The product owner also confirmed the plan's four [design choices](#design-choices) on the same day.

## Scope

**In M7**

- A `register_contract` registry command, with digest verification, retries, conflicts and provider authority
- An adapter interface, with interface tests that every adapter must pass
- The ODCS adapter for `apiVersion` v3.0.0 to v3.2.0
- A minimal test adapter for a format that exists only in the conformance suite
- An explicit mapping from contract datasets to OpenLineage datasets, set on an agreement's contract reference
- Migrations `0007` and `0008`, which add the contract registry table and the parsed-contract projection
- Read routes, CLI commands, OpenAPI entries and an end-to-end check, `tools/check_m7.py`

**Not in M7**

- Drift and out-of-scope attribute checks. These are M8.
- Classification ranking, registry overrides and the adoption view. These are M9.
- Fetching documents from `location`, which the first decision rules out
- Parsing a registered document again with a newer adapter version. Each parsed record keeps the adapter version that produced it, and parsing again would be a later command.
- Checking an agreement reference's declared `digest` against the registered document. M8 decides whether a mismatch is a finding.
- ODCS v2 documents, and the ODCS sections that describe quality rules, service levels, pricing, teams, roles and support
- A production custom contract format

## How registration works

A registration is a version 1 registry command, posted to `POST /api/v1/registry/commands` like every other registry command.

```json
{
  "version": 1,
  "commandId": "crm-customer-contract-2.1.0",
  "kind": "register_contract",
  "data": {
    "providerId": "crm",
    "type": "ODCS",
    "id": "crm-customer",
    "version": "2.1.0",
    "mediaType": "application/yaml",
    "document": "apiVersion: v3.2.0\nkind: DataContract\nid: crm-customer\nversion: 2.1.0\n...",
    "digest": "sha256:9f2c…"
  }
}
```

`providerId`, `type` and `id` identify the contract, as they already do for references and supersession ([AR-4](../GLineage%20Product%20Specification.md)). `type` uses the same strings as agreement references, so ODCS is `ODCS`. `digest` is optional. It is `sha256:` followed by 64 lowercase hexadecimal digits, computed over the UTF-8 bytes of `document`.

The service applies these rules in order:

1. **Permission.** The caller needs the `contract:write` permission. Otherwise the service returns 403.
2. **Adapter.** `type` must name an enabled adapter. If it doesn't, the service returns 422 `unsupported_contract_type`.
3. **Digest.** The service computes the digest. If the command declares a different one, it returns 422 `digest_mismatch`, with both values.
4. **Parse.** The adapter parses the document. The document's own ID and version must equal `id` and `version`. A failure returns 422 with the adapter's code, message and JSON pointer. The service stores nothing.
5. **Party.** The caller must act for the provider's party, as for `supersede_contract_version` ([agreements.py:200](../src/glineage/agreements.py#L200)). Otherwise the service returns 403 `agreement_party_forbidden`.
6. **Retry.** If the same `commandId` was used with the same payload, the service returns 200 with the original receipt. If it was used with a different payload, the service returns 409 `command_conflict`, as now.
7. **Version.** If the provider has already registered this type, ID and version with the same digest, the service returns 200 with that registration's receipt. With a different digest, it returns 409 `contract_version_conflict` and the registered digest. To change a contract, the provider registers a new version.
8. **Record.** The service appends a `register_contract` ledger entry and records the registration in the registry table. It returns 201 with a receipt whose `resourceId` is the contract ID and whose `revisionId` is the version.

Rules 1 to 4 run before the service takes the ledger lock ([storage.py:36](../src/glineage/storage.py#L36)), and rules 5 to 8 run under it, as registry commands do now. Parsing depends only on the document, so it adds nothing to the locked section that the [M6 latency report](m6-ingest-latency.md) measured. The whole command stays within `GLINEAGE_MAX_EVENT_BYTES`, 2 MiB by default, as every registry command does.

The ledger entry holds the command with its document, the computed digest, and the parsed record with its adapter name and version. Run events already store their admission result in the same way. Projection and replay read the stored parse and never run an adapter again. A rebuild is therefore identical even after an adapter changes or is disabled.

### Error codes

| Code | Status | When |
| --- | --- | --- |
| `unsupported_contract_type` | 422 | No enabled adapter handles `type` |
| `digest_mismatch` | 422 | The declared digest differs from the computed one |
| `contract_unreadable` | 422 | The document is not valid YAML or JSON under the rules below |
| `unsupported_contract_version` | 422 | The document's format version is outside what the adapter supports, such as ODCS v2 |
| `contract_invalid` | 422 | The document fails its format's schema or an adapter rule. The error has a JSON pointer. |
| `contract_identity_mismatch` | 422 | The document's ID or version differs from the command |
| `contract_version_conflict` | 409 | The version is already registered with a different digest |

## The adapter interface

An adapter is a Python object with a contract type, a name, a version and one method.

```python
class ContractAdapter(Protocol):
    contract_type: str   # "ODCS"
    name: str            # "odcs"
    version: str         # "1.0.0". Changes whenever its output for any document could change.

    def parse(self, document: str, media_type: str) -> ParsedContract | AdapterFailure: ...
```

`parse` is a pure function of its arguments. It reads no network, files, clock or environment variables. A failure carries a code from the table above, a message and a JSON pointer into the document.

A parsed record looks like this:

```json
{
  "adapter": {"name": "odcs", "version": "1.0.0"},
  "format": {"type": "ODCS", "version": "v3.2.0"},
  "contract": {"id": "crm-customer", "version": "2.1.0"},
  "datasets": [{
    "name": "customers",
    "physicalName": "customers",
    "identities": [{"server": "production", "namespace": "postgres://crm-db:5432", "name": "crm.public.customers"}],
    "unjoined": [{"server": "lake", "reason": "server_type_unmapped"}],
    "properties": [
      {"path": ["customer_id"], "name": "customerId", "logicalType": "integer", "physicalType": "bigint",
       "required": true, "classification": "internal"},
      {"path": ["address", "city"], "name": "city", "logicalType": "string", "required": false}
    ]
  }]
}
```

- **`path`** uses each level's physical name, or its logical name where it has none. Items in an array add the segment `[]`.
- **Types.** `logicalType` and `physicalType` appear only when the document gives them. `required` is always present.
- **`classification`** is the document's text, unchanged. M9 decides how classifications rank.
- **What the record leaves out.** Descriptions, examples, quality rules, service levels, pricing, team, roles and custom properties. Readers see the parsed record, so leaving free text out limits what a document can expose to them.

Adapters are enabled by a new setting, `GLINEAGE_CONTRACT_ADAPTERS`. It's a comma-separated list of contract types and defaults to `ODCS`. The service refuses to start if the list names an unknown type.

### Interface tests

One test suite runs against every adapter, with that adapter's fixtures in `conformance/contracts/`. For each adapter it checks:

- Each valid fixture parses to its expected record, field for field.
- Parsing the same document twice gives identical records.
- Parsing succeeds with networking blocked and the environment empty.
- Each invalid fixture fails with its expected code and pointer.
- A document whose ID or version differs from the command fails with `contract_identity_mismatch`.
- Two properties with the same path fail with `contract_invalid`.
- A document nested more deeply than the event limit (`MAX_JSON_DEPTH`, 64) fails with `contract_invalid`.
- Every record names the adapter and its version, and its shape matches the parsed-record model.

## The ODCS adapter

**Versions.** The adapter vendors the official JSON Schema for each accepted `apiVersion` and validates each document against the schema for its own version. It can't use one schema for every version. v3.1.0 made breaking changes to the JSON Schema, so a valid v3.0 document can fail a later schema. The v3.2.0 schema also lists v2.2.x among its `apiVersion` values, so the adapter checks the version itself and refuses v2 documents as `unsupported_contract_version`. Bitol republishes schema files under an unchanged version: v3.1.0 has twelve dated revisions. The adapter therefore pins a dated revision of each file and records its SHA-256 checksum. The pins are the 17 November 2026 revisions of v3.1.0 and v3.2.0, and the only files for v3.0.0 to v3.2.0, all from commit `7c7597e` on Bitol's default branch, `dev`. Bitol's `main` branch still ends at the 29 October revision, which differs only in restricting relationship types to `foreignKey`. GLineage doesn't read relationships. The schemas use JSON Schema draft 2019-09, which the pinned `jsonschema` 4.25.1 supports. They are Apache 2.0 licensed, so they're vendored with a notice, as the OpenLineage schema already is. Changing any pinned revision changes the adapter version.

**YAML.** ODCS documents are usually YAML, so the adapter reads YAML under the YAML 1.2 core schema:

- Only `true` and `false` are booleans, and dates and times stay strings.
- Anchors, aliases, merge keys, tags and duplicate keys are refused as `contract_unreadable`.

An unquoted `version: 1.10` reads as a number, so schema validation fails at `/version` with `contract_invalid`. GLineage doesn't silently turn it into `1.1`. JSON documents are read as the event parser reads them.

**Mapping.**

| ODCS | Parsed record |
| --- | --- |
| `apiVersion` | `format.version` |
| `id`, `version` | `contract.id`, `contract.version`, which must equal the command's |
| Each `schema[]` object | One dataset. `name` and `physicalName` are copied. |
| `properties[]`, including nested `properties` and array `items` | `properties`, with paths as above |
| `logicalType`, `physicalType`, `required`, `classification` | The same fields |
| `servers[]` | `identities` or `unjoined` for every dataset, one entry for each server |

**Dataset identities.** RFC 0011, which proposes the link from ODCS datasets to OpenLineage datasets, has no recorded decision from the steering committee. Its `lineage.outputDatasets` field is not in v3.2.0. The adapter therefore derives identities from server fields, following the [OpenLineage naming conventions](https://openlineage.io/docs/spec/naming), for the server types where ODCS requires every field the name needs.

| ODCS server `type` | Namespace | Name |
| --- | --- | --- |
| `postgres`, `postgresql` | `postgres://{host}:{port}` | `{database}.{schema}.{table}` |
| `mysql` | `mysql://{host}:{port}` | `{database}.{table}` |
| `bigquery` | `bigquery` | `{project}.{dataset}.{table}` |
| `trino` | `trino://{host}:{port}` | `{catalog}.{schema}.{table}` |
| `kafka`, when `host` is a single `host:port` | `kafka://{host}` | `{table}`, the topic |

`{table}` is the schema object's `physicalName`, or its `name` where it has none. Values are copied without case folding or default ports.

A server that can't produce an identity is listed in `unjoined` with a reason:

- `server_type_unmapped`: any other type. Snowflake and Redshift are among these, because their OpenLineage namespaces need values that ODCS records in other forms.
- `server_uses_variables`: a field the name needs contains a v3.2.0 variable such as `${DB_HOST}`. GLineage doesn't substitute variables, because their values would come from an environment that replay doesn't have.
- `kafka_multiple_hosts`: a Kafka server whose `host` lists several brokers.
- `kafka_host_without_port`: a Kafka server whose `host` has no port. The OpenLineage namespace needs one.
- `server_fields_incomplete`: a field the name needs is missing, empty or not text or a number. The v3 schemas require these fields, so this guards documents the schema would otherwise accept.

Optional text that is empty, such as `classification: ""`, counts as absent. A name that is empty, longer than 512 characters or contains a null character fails as `contract_invalid` at its location. An OpenLineage name may run to 2,048 characters.

### The test adapter

The test format exists to show that the interface doesn't depend on ODCS. It's JSON with a fixed shape: a format marker, an ID, a version and a list of datasets. Each dataset gives its namespace, name and properties directly. Its contract type is `GLINEAGE-TEST`, and its adapter is `glineage-test` 1.0.0. It is packaged so the service can run it, but it's enabled only when `GLINEAGE_CONTRACT_ADAPTERS` names it. The conformance suite and `check_m7` enable it, and the quickstart and the pilot do not.

## Explicit dataset mappings on agreements

When a contract dataset has no identity, or its derived identity differs from what producers actually emit, the steward maps it on the agreement's contract reference.

```json
"contractRefs": [{
  "type": "ODCS", "id": "crm-customer", "version": "2.1.0",
  "datasets": [{"contractDataset": "customers", "namespace": "postgres://crm-primary:5432", "name": "crm.public.customers"}]
}]
```

The proposal is refused in these cases:

- A mapping names a dataset that none of the revision's selectors covers. The error is 422 `contract_mapping_outside_selectors`, at the mapping.
- A `contractDataset` appears twice in one reference, or `datasets` is empty. The error is 422 `invalid_request`.

The contract doesn't have to be registered when the agreement is proposed, so the dataset name is checked only once a version the reference covers is registered:

- **A literal version.** That version must define the dataset.
- **A version range.** At least one registered version in the range must define it, because a dataset can be absent from some versions.

If no covered version defines it, the error is 422 `unknown_contract_dataset`, at `contractDataset`. The check reads the parsed records in the ledger under the ledger lock, so it doesn't depend on how far projection has run.

In M8, a mapping takes precedence over a derived identity. Where neither exists, the check is *unknown*, never compliant. The field is optional, so existing agreement commands stay valid.

## Storage, projection and replay

Migration `0007` adds `contract_document`, and migration `0008` adds the two projection tables. Applied migrations are checksummed, and the service refuses to start if one changes, so the projection can't be added to `0007` once it is on main.

| Table | Holds | Written by |
| --- | --- | --- |
| `contract_document` | One row for each provider, type, ID and version, with its digest and ledger position | The registration transaction. It enforces rule 7. |
| `projection_contract` | One row for each registered version: identity, digest, receipt, adapter, format version and the parsed record | The projector |
| `projection_contract_dataset` | One row for each derived dataset identity, keyed by namespace and name. M8 joins observations to contracts through it and through agreement mappings. | The projector |

Two changes connect `register_contract` entries to the projection:

- **[projection.py](../src/glineage/projection.py).** The projection gains the new entry kind and both projection tables, in `_KINDS`, `_TABLES`, `_ENTRIES` and `_store_entries`. Rebuilds then stage, compare and publish parsed contracts like the rest of the graph ([projection.py:339](../src/glineage/projection.py#L339)). The projector currently stops at an unknown entry kind, so these changes have to ship with the command.
- **Raw reduction.** Raw reduction deletes only `raw_submission` rows ([storage.py:631](../src/glineage/storage.py#L631)), and registry commands never write one. Registered documents are therefore registry records kept like agreements, not raw bodies, and part 9 of the pilot runbook doesn't remove them.

A 0.1.x service can't project a ledger that contains `register_contract` entries. Rolling back after a contract is registered means restoring the backup taken before the upgrade, as the [M5 backup check](m5-release.md#verify-a-backup-and-restore) describes.

## Reads

| Route | Permission | Returns |
| --- | --- | --- |
| `GET /api/v1/contracts` | `graph:read` | Registered versions with their parsed records. It can filter by `providerId`, `type`, `id` and `version`, and accepts `minCheckpoint` like other reads. |
| `GET /api/v1/operator/contract-documents` | `diagnostics:read` | One version's document as registered, with its media type and digest |

The evidence route doesn't return `register_contract` entries ([query.py:175](../src/glineage/query.py#L175)), so readers can't reach a document through it. This follows the Phase 2 plan's risk entry for contract documents: readers see only the parsed record.

CLI:

- `glineage contract register FILE --document PATH` reads a command file without `document` and `mediaType`. It adds both from `PATH`, takes the media type from the `.yaml`, `.yml` or `.json` extension, and posts the result. The same files always produce the same bytes, so a CI job can run it on every build.
- `glineage contract show` reads `GET /api/v1/contracts`.
- `glineage operator contract-document` reads the document route.

## Work plan

Each step ends with its tests passing against PostgreSQL 16.14.

| Step | Work | Tests | Done when |
| --- | --- | --- | --- |
| 1 · Interface and test adapter | Adapter protocol, parsed-record model, failure codes, adapter settings and the `GLINEAGE-TEST` adapter. Fixtures go in `conformance/contracts/`. | The shared interface suite. Startup refuses an unknown adapter name. | The test adapter passes the suite. |
| 2 · Registration | The `register_contract` model and route handling, the digest, the `contract:write` permission, rules 1 to 8, and `contract_document` in migration `0007` | AC-16, which covers a retry, changed content and a digest mismatch. Also a repeat under a new command ID, the wrong party, an unknown type, a document containing a null character, the size limit, and an evidence lookup that refuses the receipt. | AC-16 passes with the test adapter. |
| 3 · Projection and reads | Projection tables in migration `0008`, the projector changes, both read routes and `minCheckpoint` | Register, remove raw bodies past the registration, then rebuild. The rebuild reports `matchesActive` as true, and `GET /api/v1/contracts` is unchanged. Incremental projection and a rebuild agree. Migrations `0007` and `0008` apply to a database that holds M6 data. A report issued before and after a registration has the same findings. | Parsed contracts survive raw reduction and a rebuild unchanged. |
| 4 · ODCS adapter | Vendored schemas and notice, the YAML reader, version dispatch, the mapping and identity derivation | The interface suite, plus: each v3 `apiVersion`; v2 refused; the YAML hazards above; each server type in the identity table; variables; several servers; nested objects and arrays; and Bitol's published full example. | The ODCS adapter passes the same suite as the test adapter. |
| 5 · Agreement mappings | `contractRefs[].datasets`, checked against selectors and, where the version is registered, against its datasets | A valid mapping, a mapping outside the selectors, a duplicate dataset, an unknown dataset in a registered version, and unchanged behaviour for existing proposals | Agreements can map any contract dataset. |
| 6 · CLI, OpenAPI and compatibility | The three CLI commands, [contracts/openapi.yaml](../contracts/openapi.yaml), and contract formats in the compatibility matrix that release qualification records: adapter names and versions, ODCS `apiVersion`s and schema checksums | CLI tests, including identical bytes on a repeat. The OpenAPI validation test. | The interfaces are documented and tested. |
| 7 · End-to-end check and guide | `tools/check_m7.py`, a `docs/m7-contracts.md` guide, the README link and Phase 2 plan progress | `check_m7` runs AC-16, the contract part of AC-21 and AC-22 through the installed CLI and HTTP API. | `check_m7` and `check_m1` to `check_m4` pass, and CI is green. |

Step 1 comes first so that registration can be built and tested before the ODCS adapter exists. Steps 4 and 5 can then run in parallel.

**Progress, 29 November 2026.**

- **Step 1 is done.** The interface, the parsed-record model and the `GLINEAGE-TEST` adapter are in [src/glineage/contract_adapters/](../src/glineage/contract_adapters/). The adapter's 13 interface cases are in [conformance/contracts/glineage-test/](../conformance/contracts/glineage-test/cases.json).
- **Tests.** The shared interface suite and the setting checks are in [test_m7_adapters.py](../tests/test_m7_adapters.py), with 46 tests. All 292 tests pass against PostgreSQL 16.14, and so do `check_m1` to `check_m4`.
- **The default was empty until step 4.** Steps 1 to 3 enabled no adapter by default, because the ODCS adapter didn't exist yet. Step 4 makes `ODCS` the default.
- **Step 2 is done.**
  - **Code.** Registration is in [contract_registry.py](../src/glineage/contract_registry.py) and `Store.register`, and migration `0007` adds `contract_document`.
  - **Grants.** `contract:write` is granted to the steward in the pilot auth template and the quickstart.
  - **Interface.** The command's schema is in [contracts/openapi.yaml](../contracts/openapi.yaml) and the [M0 command table](m0-contracts.md#http-and-cli-contract). Step 6 adds the read routes and CLI.
  - **Projection.** The projector passes over `register_contract` entries until step 3 projects them.
- **Step 2 tests.** [test_m7_registration.py](../tests/test_m7_registration.py) holds 24 tests, including AC-16. All 316 tests pass, and so do `check_m1` to `check_m4`.
- **Step 3 is done.**
  - **Projection.** Migration `0008` adds `projection_contract` and `projection_contract_dataset`. The projector fills them from the parsed record in each ledger entry, and rebuilds stage and compare them with the rest of the projection.
  - **Reads.** `GET /api/v1/contracts` pages through results with a cursor bound to its filters, as graph lists do. `GET /api/v1/operator/contract-documents` returns the document as registered.
  - **Interface.** Both routes and their schemas are in [contracts/openapi.yaml](../contracts/openapi.yaml), so step 6 adds only the CLI and the compatibility matrix.
- **Step 3 tests.** [test_m7_projection.py](../tests/test_m7_projection.py) holds 7 tests. They cover the contract part of AC-21, and they show that:
  - parsed records and documents are unchanged after raw reduction and a rebuild
  - incremental projection and a rebuild agree
  - a report's findings are unchanged by a registration
  - a database written before M7, with its projection, upgrades in place
  
  All 323 tests pass, and so do `check_m1` to `check_m4`.
- **Step 4 is done.**
  - **Code.** The adapter is in [odcs.py](../src/glineage/contract_adapters/odcs.py), and the YAML 1.2 reader is in [yaml_document.py](../src/glineage/contract_adapters/yaml_document.py).
  - **Pinned schemas.** The five schemas are vendored with their checksums and a notice.
  - **Dependency.** PyYAML 6.0.4 is now a server dependency.
  - **Default.** `ODCS` is the default for `GLINEAGE_CONTRACT_ADAPTERS`.
  - **Cases.** The adapter's 29 interface cases are in [conformance/contracts/odcs/](../conformance/contracts/odcs/cases.json). They include one document for each accepted `apiVersion`, every server type in the identity table, and Bitol's full example. Each valid document's expected record was written by hand, not taken from the adapter's output.
- **Step 4 tests.** [test_m7_odcs.py](../tests/test_m7_odcs.py) holds 52 tests: the pins, the YAML 1.2 rules and refusals, and AC-16 with an ODCS contract through the service. With the ODCS cases in the shared suite, step 4 adds 130 tests.
  - **A bug they found.** The shared suite showed that PyYAML checks for unprintable characters when its loader is created. A lone surrogate or a control character therefore escaped the reader's error handling. That is fixed and covered.
  - **Results.** All 453 tests pass, and so do `check_m1` to `check_m4`.
- **Step 5 is done.**
  - **Code.** `contractRefs[].datasets` is in [agreements.py](../src/glineage/agreements.py), checked when an agreement is proposed, and described in [contracts/openapi.yaml](../contracts/openapi.yaml).
  - **Existing references.** A reference without mappings is stored exactly as before.
- **Step 5 tests.** [test_m7_mappings.py](../tests/test_m7_mappings.py) holds 11 tests. They cover:
  - a valid mapping, both before and after its contract is registered
  - a mapping outside the selectors, and one inside a prefix selector
  - a duplicate mapping and an empty mapping list
  - an unknown dataset under a literal version and under a range
  - another provider's contract
  - references without mappings
  
  All 464 tests pass, and so do `check_m1` to `check_m4`.
- **Step 6 is done.**
  - **CLI.** [cli.py](../src/glineage/cli.py) adds `contract register`, `contract show` and `operator contract-document`. `contract show` prints one line for each version, and `operator contract-document` prints the document exactly as registered, so it can be redirected to a file.
  - **Release qualification.** [check_m5.py](../tools/check_m5.py) registers the ODCS conformance contract through the packaged CLI and service. It checks the parsed record, the document and the restore. The compatibility results now add a `contracts` section.
  - **Packaging.** [package_m5.py](../tools/package_m5.py) records the contract formats in the release manifest and pins the vendored ODCS schemas. It refuses results without a parsed ODCS contract.
  - **Interface.** The OpenAPI entries were finished in steps 2, 3 and 5.
- **Step 6 tests.** [test_m7_cli.py](../tests/test_m7_cli.py) holds 25 tests:
  - The commands. A repeat sends identical bytes, and Windows line endings and non-ASCII text reach the service unchanged.
  - What the CLI refuses, and how it displays results.
  - The contract formats, and the packaging check.
  
  `check_m5`'s contract step passed locally against a freshly built quickstart image, and the document came back byte for byte. All 489 tests pass, and so do `check_m1` to `check_m4`.
- **Step 7 is done.**
  - **Check.** [check_m7.py](../tools/check_m7.py) runs four scenes through the installed CLI and HTTP API, like `check_m4`, and takes `--pause` for a demonstration.
    - AC-16 with the ODCS customer contract: a retry, a rebuilt CI command, changed content, a stale digest, the wrong party and a corrected new version
    - The join between derived and observed dataset names, with an agreement mapping and a refused unknown dataset
    - AC-22: the test format through the same command, then every interface case of both adapters through the service
    - The contract part of AC-21, through raw reduction, a rebuild and a restart
  - **Images.** The container helper in `check_m1` now passes `GLINEAGE_CONTRACT_ADAPTERS` into the image, so CI's compatibility job can enable the test format.
  - **CI.** Both jobs run `check_m7` after `check_m4`.
  - **Guide.** The [M7 contracts guide](m7-contracts.md) covers registration and its refusals, reads, ODCS identities, agreement mappings, adapter settings, and upgrade and rollback. The README links to it, and [examples/contract-register.json](../examples/contract-register.json) is its example command.
- **Step 7 tests.** A new test in [test_m7_cli.py](../tests/test_m7_cli.py) registers the example command with the ODCS conformance contract, so the example can't go stale.
  - **Interface cases.** Through the service, 10 valid cases parse to their expected records. 32 invalid cases are refused with their expected code and pointer, and each adapter refuses a version that differs from its document.
  - **Mutation check.** One wrong pointer in a case file made the check fail and name the case.
  - **Results.** All 490 tests pass. `check_m1` to `check_m4` and `check_m7` pass, and `check_m7` also passes against the quickstart image.

## Acceptance

| Criterion | What M7 closes | What remains |
| --- | --- | --- |
| AC-16 · Register, retry, change, digest mismatch | All of it | Nothing |
| AC-21 · Rebuild after raw reduction | Parsed contracts rebuild identically after raw reduction. Registering contracts changes no earlier report. | Contract findings and the new rule version, with their reissue series, arrive in M8, which closes AC-21. |
| AC-22 · Test adapter passes the same interface tests | The test adapter passes the ODCS suite, and every parsed record names its adapter and version. | Findings that name the adapter arrive in M8. |

**Quality gates.** All 246 existing tests and the new M7 tests pass. `check_m1` to `check_m4` and `check_m7` pass, and CI is green on the merge to main. No existing finding, report or API response changes.

## Design choices

These choices come from this plan, not from the Phase 2 plan. The product owner confirmed all four on 29 November 2026.

1. **Registration refuses a document its adapter can't parse.** The alternative is to store it with a failed parse. Refusing gives a CI pipeline an immediate error. It also means every registered contract can support a check.
2. **A new `contract:write` permission, still bound to the provider's party.** A provider's publishing pipeline can then register contracts without being able to propose or activate agreements. The pilot auth template, the quickstart and the token issuer's steward role gain the grant.
3. **Derived identities cover five server types.** Every other type needs an explicit mapping on the agreement. More types can be added later in new adapter versions.
4. **PyYAML 6.0.x moves from the development group to the server dependencies**, with a restricted loader. It is already pinned in `uv.lock`. `ruamel.yaml` implements YAML 1.2 natively, but it's a larger dependency. A loader restricted to the YAML 1.2 core rules covers what ODCS documents use.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Bitol revises a schema file under an unchanged version | The same document validates differently between builds | Pin a dated revision and its checksum, and change the adapter version whenever a pin changes |
| A derived identity doesn't match what producers emit, for example a host alias | M8 checks miss the dataset | Mappings on the agreement override derived identities. The guide shows how to compare derived identities with the dataset names in observed events. M8 reports a missing join as *unknown*. |
| RFC 0011 is decided in a form that differs from this plan | Rework of identity derivation | Derivation sits in the ODCS adapter, behind its version. Agreement mappings don't depend on it. |
| Contract documents contain sensitive terms | Wider exposure through reader access | Documents are readable only through the operator route, and the parsed record leaves out free text |
| A rollback to 0.1.x after registration | The older projector stops | Take a backup before the upgrade and restore it to roll back. The guide states this. |
| ODCS changes during Phase 2 | Adapter rework | M7 supports major version 3 only. A new minor version is a new adapter version with its own vendored schema. |

## References

- [ODCS releases](https://github.com/bitol-io/open-data-contract-standard/releases) and [published JSON schemas](https://github.com/bitol-io/open-data-contract-standard/tree/main/schema)
- [Bitol RFC 0011 · Lineage](https://github.com/bitol-io/tsc/blob/main/rfcs/0011-lineage.md)
- [OpenLineage naming conventions](https://openlineage.io/docs/spec/naming)
- [Phase 2 plan · M7](../GLineage%20Phase%202%20Plan.md#m7--contract-registry-and-odcs-adapter)
