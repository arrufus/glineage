# M8 contract checks · See schema drift and out-of-scope attributes in reports

From M8, a report compares what each flow carried with the terms its agreement sets. A schema check compares the schema an observation shows with the contract the agreement cites. An attribute check compares the attributes a run moved with the attributes the agreement permits. A missing or retyped attribute produces *Drift*. Moving an attribute outside the permitted list produces *Out-of-scope attributes*, which ranks above *Drift*. Where the evidence isn't there, a check says *unknown*. It never says the flow conforms.

The [M7 contracts guide](m7-contracts.md) covers registering contracts and mapping contract datasets to observed data. The [M8 plan](m8-schema-drift-attributes-plan.md) records the design and its decisions.

## Run the end-to-end check

Start the disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m8.py
```

Add `--pause` to wait for **Enter** before each scene when you show the check to someone. Each run uses a disposable schema and short-lived local credentials and removes them on exit. CI runs the check against a locally started service and against the quickstart image. Five scenes follow.

1. **A report issued before M8.** The check runs the service as M7 shipped it, in its own process, on a schema with migrations up to `0008`. It registers the [ODCS customer contract](../conformance/contracts/odcs/customer-contract.odcs.yaml), an agreement that cites it and a run, then issues a report under rule version `mvp-draft-4`. The upgraded service then applies migrations `0009` and `0010`.
2. **Schema drift (AC-17).** The run's schema drops `email`, gives `customer_id` another type and adds `loyalty_tier`. The report shows *Drift* against ODCS `crm-customer` 2.1.0, parsed by `odcs` 1.0.0. The added attribute is a warning in the check. A second run without a schema gives an unknown check.
3. **Out-of-scope attributes (AC-18).** A second consumer's agreement permits `customer_id` and `address`. Its run's column lineage reads `customer_id`, `address.city` and `email`. `address` permits `address.city`, so only `email` is outside the list. The row shows *Out-of-scope attributes* above the *Drift* that its retyped `customer_id` also causes. A run without column lineage gives an unknown check.
4. **A test-format contract (AC-22).** A contract in the `GLINEAGE-TEST` format produces a drift check that names `glineage-test` 1.0.0.
5. **Earlier reports and replay (AC-21).** The report from scene 1 and its finding histories are unchanged. Reissuing it starts a new series under `phase2-draft-1`. After raw reduction, a rebuild and a restart, both reports, their finding histories and the checks are unchanged.

## What a report shows

Both kinds of check run for each confirmed observation in a row's window, against the agreement revision that covered the observation at its event time. A check appears only where that revision has the term it tests: `contractRefs` for schema checks, and a non-empty `permittedAttributes` for attribute checks. Observations without a covering revision, and inferred observations, get no checks.

A row lists every check, including those that conform or are unknown, in `schemaChecks` and `attributeChecks`. A finding lists the checks that raised it. Unknown checks raise no finding, so a flow whose checks are unknown stays *Governed flow* and its checks say *unknown*.

### Schema checks

For each contract reference, GLineage first finds the contract dataset that describes the observed dataset.

- **Versions.** A `version` covers that version. A `versionRange` covers every registered version within its bounds. A version registered after the observation still counts, because a version always describes the same document.
- **Dataset.** A mapping in the reference's `datasets` comes first. Otherwise, the contract dataset whose OpenLineage identity the adapter derived must equal the observed dataset.
- **Digest.** If the reference declares a `digest`, it picks the covered version with that document.

It then compares the observation's `schema` facet with the contract dataset's properties.

| Result | When |
| --- | --- |
| Missing | A contract property has no observed field at its path. Only the outermost missing structure is listed. |
| Retyped | A contract `physicalType` differs from the observed `type` after normalization. Both values are shown. |
| Added | An observed field has no contract property at its path, where the contract describes the fields beside it. It is a warning. |
| Presence unchecked | The schema can't show whether the property is there, with a reason. |
| Type unchecked | The contract gives no `physicalType`, or the schema no `type`. A `logicalType` alone isn't compared. |
| Case hints | A missing and an added name differ only in case. |

Paths use physical names, with `[]` for an array's items. The schema facet's `_element` child, the OpenLineage name for array items, matches `[]`.

Types compare after lower-casing and collapsing whitespace. When only one side gives parameters, as in `varchar(255)` against `varchar`, only the base names are compared. These spellings are the same type: `int`, `integer` and `int4`; `bigint` and `int8`; `varchar` and `character varying`; `bool` and `boolean`; `decimal` and `numeric`; `timestamp` and `timestamp without time zone`; and `timestamptz` and `timestamp with time zone`. The list changes only with the report rule version.

The status is `drift` when anything is missing or retyped, and `conforms` otherwise. Under a range, the observation conforms if it matches any covered version, and the check names the highest that it matches. Otherwise it reports drift against the highest covered version. Each check names the contract version, its digest, its registration receipt, the adapter that parsed it, the contract dataset and how it joined. It also names the receipt of the event whose schema it compared.

A check is `unknown` with one of these reasons:

| Reason | When |
| --- | --- |
| `contract_not_registered` | No version the reference covers is registered. Register it, and the next report checks it. |
| `dataset_not_joined` | No mapping or derived identity names the observed dataset. Add a mapping to the agreement. |
| `join_ambiguous` | Two contract datasets in a covered version derive the observed identity. Add a mapping. |
| `contract_digest_mismatch` | The declared digest matches no covered version. The check shows the declared digest and each version's. |
| `no_schema_evidence` | The observation has no `schema` facet for the dataset. |

### Attribute checks

An attribute check uses the observation's column lineage for the dataset. These are the attributes it records:

- **For a consumer's run reading the dataset:** every `columnLineage` input field that names the dataset, in any output of the run.
- **For a provider's run writing to the consumer:** the output fields its lineage lists.
- **For a transit path:** the fields traced back through each leg.

Without column lineage for the dataset, it uses the input schema from a source registered as showing only the columns read, as [the next section](#register-a-source-whose-input-schemas-show-the-columns-read) describes. Each check names its `basis`, `columnLineage` or `inputSchema`, and lists every attribute with its transformation types and receipts.

Names compare as written. A permitted name also permits the names beneath it, so `address` permits `address.city` but not `addressee`. The status is `out_of_scope` when any attribute isn't permitted, and `permitted` otherwise. An attribute outside the list is out of scope even where the lineage may be incomplete, because the evidence shows it moved. A check is `unknown` with one of these reasons:

| Reason | When |
| --- | --- |
| `no_column_evidence` | The run reports no column lineage, and no flagged input schema applies. |
| `lineage_omits_dataset` | The run reports column lineage, but none of it names the dataset. |
| `lineage_incomplete` | A transit leg has no field-level lineage for a field it delivered, and every attribute shown is permitted. |

### Findings

*Out-of-scope attributes* is fourth in precedence, after *Undeclared flow* and before *Drift*. It lists the observations and checks outside the list, and cites the receipts that show those attributes. *Drift* now also comes from a schema check. A finding from cadence or volume alone reads as before. A schema drift adds `schemaChecks` and cites the schema's event and the contract's registration.

### In the CLI

`report preview` and `report show` print a line under a row for each schema or attribute check that isn't clean:

```text
store://crm → app://billing  postgres://crm-db:5432 / crm.public.customer  drift
  An observed schema drops or retypes a contract attribute
  Schema drift at 2026-11-23T11:05:00Z against ODCS crm-customer 2.1.0: missing email; customer_id bigint → VARCHAR; added loyalty_tier
  Schema unknown at 2026-11-23T11:35:00Z for ODCS crm-customer 2.1.0: no schema evidence
```

A conforming schema check prints a line only when the schema adds attributes. A permitted attribute check prints nothing. `--finding out_of_scope_attributes` filters a report as for other codes. `--json` prints every check.

## Give a check its evidence

An agreement gets schema checks by citing a contract, and attribute checks by permitting attributes:

```json
{
  "agreementId": "crm-marketing", "revisionId": "v1", "providerId": "store://crm", "consumerId": "app://marketing",
  "purpose": "segmentation", "selectors": [{"namespace": "postgres://crm-db:5432", "name": "crm.public.customer"}],
  "validFrom": "2026-11-23T10:00:00Z",
  "permittedAttributes": ["customer_id", "address"],
  "contractRefs": [{"type": "ODCS", "id": "crm-customer", "versionRange": {"min": "2.0.0", "max": "2.9.0"}}]
}
```

An empty or absent `permittedAttributes` permits every attribute and gives no attribute check.

Producers provide the evidence through standard OpenLineage facets:

- **A `schema` facet on the shared dataset.** For a read, it goes on the job's input. For a provider writing to the consumer, it goes on the output.
- **A `columnLineage` facet on each output.** Its input fields name the dataset that was read.

## Register a source whose input schemas show the columns read

The OpenLineage spec doesn't say whether an input's `schema` facet lists the whole dataset or only the columns a job read, and integrations differ. GLineage therefore reads an input schema as the whole dataset unless the source's registration says otherwise. Set `inputSchemaShowsColumnsRead` only for a source whose integration lists just the columns read:

```json
{
  "version": 1, "commandId": "source-spark-etl-2", "kind": "register_source",
  "data": {"sourceId": "spark-etl", "environment": "production",
           "jobScopes": [{"namespace": "spark", "name": "*"}], "inputSchemaShowsColumnsRead": true}
}
```

Confirm the behaviour first. Run a job that reads two columns of a wide table, and look at the input's `schema` facet in its evidence. If it lists only those two, the flag applies.

For such a source, where a run has no column lineage for the dataset, the input schema's top-level names count as the attributes read, with basis `inputSchema`. Its schema can't show a missing attribute, so schema checks list missing properties in `presenceUnchecked` with reason `schema_shows_columns_read`. Retyped and added attributes are still checked. The flag applies only to input schemas. A provider's output schema always describes the dataset it wrote.

Registering the source again replaces its registration. A report reads the registration as of its checkpoint, so a change applies to later reports, and reports already issued keep what they showed.

## Rule version and earlier reports

Reports now use rule version `phase2-draft-1`. A report series is keyed by its rule version, so reports issued under `mvp-draft-4` and their finding histories stay as they were issued. Reissuing one starts a new series, whose findings have histories of their own.

For agreements without contract references or permitted attributes, rows are the same under both versions. Two parts of a report embed whole observation documents, though: a row's `inferredObservations` and the report's `inferredCandidates`. From M8 those documents also carry `columnEvidence` and each dataset's `schemaReceiptId` where the evidence has them.

## Upgrade, back up and roll back

The service applies two migrations on startup:

- **`0009`** has the projector rebuild every observation with its column evidence. The rebuild runs in one transaction when the upgraded service first projects. Until it finishes, a read that asks for a later `minCheckpoint` returns pending.
- **`0010`** adds an index, so a report reads source registrations without scanning the ledger.

On an Apple silicon laptop with PostgreSQL 16.14 in Docker, the rebuild took:

- **3.8 seconds** for the local reference workload, with 592 ledger entries and 288 observations
- **99 seconds** for a ledger the size of the proposed pilot profile, with 5,296 entries and 2,640 observations

Neither workload carries column lineage, and the rebuild took the same time with column evidence turned off. Rebuild time grows faster than the ledger, as the [M6 runbook](m6-pilot-readiness.md#part-2--rehearse-the-pilot-workload) found for projection. Upgrade at a quiet time, and expect longer on a larger ledger.

Take a backup before you upgrade, as the [M5 backup check](m5-release.md#verify-a-backup-and-restore) describes. An M7 service refuses to start on a database with migrations it doesn't know, so rolling back means restoring that backup, and everything recorded since the backup is lost.

## What later milestones add

- **Classification and adoption.** M9 uses each contract property's classification to rank flows, and shows which consumers pin which contract versions.
- **The browser.** M10's second increment shows schema and attribute checks in the browser.
- **Not in M8.** Quality rules, service levels and ODCS `required` aren't checked. Names compare as written, so a producer that changes a name's case shows a case hint, not a match.
