# M7 data contracts · Register a contract and see what GLineage reads from it

A provider registers each version of a data contract with GLineage. GLineage keeps the document in its ledger with a SHA-256 digest and parses it with an adapter for its format. It keeps the parsed datasets and properties through raw reduction and replay. An agreement can then cite the contract version it relies on and say which observed dataset each contract dataset describes.

M7 adds no findings, so a registration changes no finding in a report. [M8](../GLineage%20Phase%202%20Plan.md#m8--schema-drift-and-out-of-scope-attributes) compares observed schemas and attributes with the parsed contract, and [M9](../GLineage%20Phase%202%20Plan.md#m9--classification-and-contract-adoption) uses its classifications. The [M7 plan](m7-contract-registry-plan.md) records the design and its decisions.

## Run the end-to-end check

Start the disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m7.py
```

Add `--pause` to wait for **Enter** before each scene when you show the check to someone. The check starts a local service with both contract adapters enabled. It registers the conformance fixture's endpoints, an agreement that cites the contract, and the fixture's Airflow run, then issues a report. Four scenes follow.

1. **Register, retry and change (AC-16).** The provider registers the [ODCS customer contract](../conformance/contracts/odcs/customer-contract.odcs.yaml) as `crm-customer` 2.1.0 through the CLI.
    - Sending the same files again returns the original receipt. So does the same document under a new command ID.
    - Edited content under 2.1.0 is refused with `contract_version_conflict`.
    - Version 2.2.0 is refused twice: once for a declared digest that doesn't match, and once because another party's steward sent it. The provider's corrected command then registers it.
    - The report preview's findings are unchanged. From M8, its schema check moves from `contract_not_registered` to `no_schema_evidence`, because the fixture's run reports no schema. From M9, the row also takes its classification from the contract.
2. **Join the contract to observed data.** The contract derives `postgres://crm-db:5432` / `crm.public.customer`, but the Airflow run reports `postgresql://warehouse` / `crm.public.customer`. The agreement therefore maps the contract's `customers` dataset to the observed name. A mapping to a dataset that the registered version doesn't define is refused.
3. **A second format (AC-22).** A document in the `GLINEAGE-TEST` format registers through the same command. Then every case in both adapters' [interface suites](../conformance/contracts/) goes through the service. Valid documents parse to their expected records, and invalid ones are refused with the expected code and JSON pointer. Every parsed record names its adapter and version.
4. **Replay (the contract part of AC-21).** Raw reduction removes the run's two request bodies. A rebuild matches the active projection, and the service restarts. The contract list, every registered document, the report preview and the report issued before any registration are all unchanged.

Each run uses a disposable schema and short-lived local credentials and removes them on exit. CI runs the check against a locally started service and against the quickstart image.

## Register a contract

Give the provider's steward `contract:write` and the provider endpoint's party in `partyIds`. `contract:write` doesn't allow proposing or activating agreements, so a contract publishing pipeline can hold it on its own. The [pilot auth template](../examples/pilot-auth.example.json) and the quickstart already grant it to the steward. The commands below assume a principal like this in your development auth file:

```json
"crm-steward": {"permissions": ["contract:write"], "partyIds": ["crm-team"]}
```

A registration is a version 1 registry command. The CLI reads the command and the document from separate files, so the document can stay where your repository keeps it. Save the command as `contract-register.json`, as in [examples/contract-register.json](../examples/contract-register.json).

```json
{
  "version": 1,
  "commandId": "crm-customer-contract-2.1.0",
  "kind": "register_contract",
  "data": {"providerId": "store://crm", "type": "ODCS", "id": "crm-customer", "version": "2.1.0"}
}
```

```sh
uv run --locked glineage --auth-file local-auth.json --principal crm-steward \
  contract register contract-register.json --document crm-customer.odcs.yaml
```

The CLI adds the document and its media type to the command. It takes the media type from the `.yaml`, `.yml` or `.json` extension. It reads the document as exact bytes, so Windows line endings and non-ASCII text reach the service unchanged. The same two files always produce the same request, so a CI job can run the command on every build.

To make GLineage confirm that it received the document you reviewed, add `digest` to `data`. Its value is `sha256:` followed by the lowercase hexadecimal SHA-256 of the document's bytes.

```sh
printf 'sha256:%s\n' "$(shasum -a 256 crm-customer.odcs.yaml | cut -d ' ' -f 1)"
```

The service checks a registration in the order below. A refused registration stores nothing, so you can fix the cause and send the same command again.

| Situation | Result |
| --- | --- |
| The caller lacks `contract:write` | 403 `forbidden` |
| No enabled adapter handles `type` | 422 `unsupported_contract_type` |
| The declared digest differs from the document's | 422 `digest_mismatch`, with `declaredDigest` and `computedDigest` |
| The adapter can't parse the document | 422 with the adapter's code, listed below |
| The document's own `id` or `version` differs from the command's | 422 `contract_identity_mismatch`, with `documentValue` and `commandValue` |
| The caller doesn't act for the provider's party | 403 `agreement_party_forbidden` |
| The command ID was used before with the same content | 200 with the original receipt |
| The command ID was used before with different content | 409 `command_conflict` |
| This version is already registered with the same document, under any command ID | 200 with the original receipt |
| This version is already registered with a different document | 409 `contract_version_conflict`, with `registeredDigest` |
| None of the above | 201. The receipt's `resourceId` is the contract ID, and its `revisionId` is the version. |

The adapter codes are:

- `contract_unreadable`: the document isn't valid YAML or JSON under the rules in [ODCS documents](#odcs-documents)
- `unsupported_contract_version`: the format version is one the adapter doesn't accept, such as ODCS v2
- `contract_invalid`: the document fails its format's schema or an adapter rule

Where the problem has a location, `documentPath` gives it as a JSON pointer into the document.

A version keeps its first document. To change a contract, register a new version. The whole command must fit within `GLINEAGE_MAX_EVENT_BYTES`, 2 MiB by default. A larger command is refused with 413 `payload_too_large`. A document containing a null character is refused with 422 `invalid_request`.

## Read registered contracts

| Action | CLI | Grant |
| --- | --- | --- |
| List registered versions with their parsed records | `glineage contract show`, optionally with `--provider`, `--type`, `--id` and `--version` | `graph:read` |
| Print one version's document as registered | `glineage operator contract-document --provider P --type T --id I --version V` | `diagnostics:read` |

`contract show` prints one line for each version. Each line gives the provider, type, ID and version, the adapter and format version, the number of datasets, and the digest. Add the global `--json` flag to see the parsed records. Pass a registration's checkpoint as `--min-checkpoint` to wait until projection includes it. `operator contract-document` prints the document exactly as registered, so you can redirect it to a file and compare it with your copy.

Readers see only the parsed record. For each dataset, it holds:

- the name and physical name
- the OpenLineage identities, and the servers that couldn't produce one
- the properties, each with its path, logical and physical types, `required` flag and classification

A property's path uses each level's physical name, or its name where there is no physical name. An array's items add the segment `[]`. Descriptions, examples, quality rules, service levels, pricing, team, roles and custom properties are left out. The document itself is readable only with `diagnostics:read`. Each record names the adapter and adapter version that produced it.

## ODCS documents

The ODCS adapter accepts ODCS major version 3, which means documents whose `apiVersion` is v3.0.0, v3.0.1, v3.0.2, v3.1.0 or v3.2.0. It validates each document against the official JSON Schema for its own version, pinned with a checksum. It refuses v2 documents as `unsupported_contract_version`.

The adapter reads YAML under the YAML 1.2 core rules:

- Only `true` and `false` are booleans. Dates and times stay text, and so does `tenant: NO`.
- Anchors, aliases, merge keys, tags, duplicate keys and files holding several documents are refused as `contract_unreadable`. Replay could not rely on them.
- An unquoted `version: 1.10` is a number, so it fails at `/version` as `contract_invalid`. Quote a version that looks like a number.

Each `schema` object becomes one dataset. For each server, the adapter derives the dataset's OpenLineage namespace and name where the server type supplies every value the name needs, following the [OpenLineage naming conventions](https://openlineage.io/docs/spec/naming).

| ODCS server `type` | Namespace | Name |
| --- | --- | --- |
| `postgres`, `postgresql` | `postgres://{host}:{port}` | `{database}.{schema}.{table}` |
| `mysql` | `mysql://{host}:{port}` | `{database}.{table}` |
| `bigquery` | `bigquery` | `{project}.{dataset}.{table}` |
| `trino` | `trino://{host}:{port}` | `{catalog}.{schema}.{table}` |
| `kafka`, when `host` is a single `host:port` | `kafka://{host}` | `{table}`, the topic |

`{table}` is the schema object's `physicalName`, or its `name` where there is no physical name. Values are copied as written, without case folding or default ports. A server that can't produce an identity is listed in the dataset's `unjoined` list with one of these reasons:

- `server_type_unmapped`: any other server type, including Snowflake and Redshift
- `server_uses_variables`: a value the name needs contains a variable such as `${DB_HOST}`. GLineage doesn't substitute variables, because replay has no environment to read them from.
- `kafka_multiple_hosts` or `kafka_host_without_port`: a Kafka `host` that isn't a single `host:port`
- `server_fields_incomplete`: a value the name needs is missing or empty

## Map contract datasets to observed data

A derived identity helps only if producers emit the same name. Compare the two before you rely on one:

```sh
uv run --locked glineage --auth-file local-auth.json --principal reader --json \
  contract show --provider store://crm --id crm-customer --version 2.1.0
uv run --locked glineage --auth-file local-auth.json --principal reader --json graph observations
```

Compare each dataset's `identities` in the first output with `edge.dataset` in the second. In the end-to-end check, the contract derives `postgres://crm-db:5432` but Airflow reports `postgresql://warehouse`, so the two don't match. Where they differ, or where a dataset has no identity, map the dataset on the agreement's contract reference:

```json
"contractRefs": [{
  "type": "ODCS", "id": "crm-customer", "version": "2.1.0",
  "datasets": [{"contractDataset": "customers", "namespace": "postgresql://warehouse", "name": "crm.public.customer"}]
}]
```

A proposal with mappings is refused in these cases:

- **422 `contract_mapping_outside_selectors`.** A mapping names an OpenLineage dataset that none of the revision's selectors covers.
- **422 `invalid_request`.** A `contractDataset` appears twice in one reference, or `datasets` is empty.
- **422 `unknown_contract_dataset`.** No registered version that the reference covers defines the dataset. A literal version must define it. For a version range, at least one registered version in the range must define it.

The contract doesn't have to be registered when you propose the agreement. Until a version the reference covers is registered, the dataset name isn't checked. The field is optional, and references without it keep their stored shape. In M8, a mapping takes precedence over a derived identity. A contract dataset with neither will be reported as *unknown*, never as compliant.

## Enable adapters

`GLINEAGE_CONTRACT_ADAPTERS` lists the contract types the service accepts, separated by commas. It defaults to `ODCS`, and the service refuses to start if the list names a type it has no adapter for. The `GLINEAGE-TEST` format exists for the conformance suite and the end-to-end check. Don't enable it in a deployment.

Projection and replay read the parsed record stored with each registration and never run an adapter again. Disabling an adapter, or upgrading one, therefore changes only new registrations. Registered contracts keep the record and the adapter version that produced it.

## Upgrade, back up and roll back

The service applies two migrations on startup. Migration `0007` adds the contract registry table, and `0008` adds the parsed-contract projection. Both apply to a database that already holds M6 data.

Take a backup before you upgrade, as the [M5 backup check](m5-release.md#verify-a-backup-and-restore) describes. A 0.1.x service can't project a ledger that contains a contract registration. Once a contract is registered, rolling back means restoring that backup, and everything recorded since the backup is lost.

Raw reduction removes the request bodies kept for submitted events. Registry commands keep none, so registered documents are kept like agreements. [Part 9 of the pilot runbook](m6-pilot-readiness.md#part-9--remove-expired-raw-submissions) never removes them.

## What later milestones add

- **Findings.** M8 adds schema drift and out-of-scope attributes. It also decides whether a digest declared on an agreement's contract reference that differs from the registered document is a finding.
- **Classification and adoption.** M9 ranks flows by classification, adds registry overrides and shows which consumers pin which contract versions.
- **Not planned.** GLineage never fetches a contract from its `location`, so replay depends only on the ledger. A registered document isn't parsed again when its adapter changes. Doing that would need a new command.
