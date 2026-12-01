# M8 · Schema drift and out-of-scope attributes · Plan

**Status** Complete. All seven steps are done · 1 December 2026

M8 makes reconciliation contract-aware. A report compares the schema an observation carries with the contract its agreement cites, and the attributes a consumer read with the attributes the agreement permits. A missing or retyped attribute produces *Drift*. Reading an attribute outside the permitted list produces a new finding, *Out-of-scope attributes*. Where the evidence isn't there, the check says *unknown*, never compliant. The [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#m8--schema-drift-and-out-of-scope-attributes) defines the milestone, and its exit is:

> A report shows schema drift and out-of-scope attributes with their evidence. Missing column evidence shows as unknown, never as compliant.

M8 builds on [M7](m7-contract-registry-plan.md), which registers contract documents, parses them into datasets and properties, and maps contract datasets to OpenLineage datasets on agreements. Code links point at the lines as they stand at commit `a552537`.

## Decisions

The product owner made the four M8 decisions on 30 November 2026.

| Decision | Choice | Why |
| --- | --- | --- |
| Precedence of the new finding | *Out-of-scope attributes* is fourth, after *Undeclared flow* and before *Drift*. | The concept definition orders it so. Reading data the agreement doesn't permit matters more than a shape change. |
| Evidence of the attributes a consumer read | Column lineage first. A run's input `schema` facet counts only from a source whose registration says its input schemas show the columns read. Otherwise the check is unknown. | The OpenLineage spec doesn't say whether an input's `schema` facet lists the whole dataset or only the columns read, and integrations differ. Treating a full schema as read would flag every column outside the permitted list. |
| Schema evidence for drift | The `schema` facet the observation already carries for the shared dataset. A schema from a source flagged as showing only columns read can't show a missing attribute. Retyped and added attributes are still checked. | It needs no provider instrumentation beyond what produced the observation. A dataset facet describes the dataset, except where the source says otherwise. |
| Contract version under a range | The observation conforms if it matches any registered version in the agreement's range. When none matches, the check reports against the highest registered version in the range. | A newer minor version often adds attributes. Data still in an older permitted shape would otherwise show as drift. The Phase 2 plan's "highest permitted version" would report it. |

The product owner also confirmed the plan's six [design choices](#design-choices) on the same day.

## Scope

**In M8**

- Column evidence on each observation, from column lineage on direct reads, pushed deliveries and transit paths
- A source registration flag that lets a source's input schemas count as the columns read
- Joining an observation to a contract dataset through the agreement's mapping or a derived identity, and choosing the contract version
- Schema checks, and *Drift* raised by a missing or retyped attribute
- Attribute checks against `permittedAttributes`, and the *Out-of-scope attributes* finding
- A new report rule version, so that reissuing starts a new series
- Migration `0009`, which rebuilds the projection with column evidence, and `0010`, an index for reading source registrations
- OpenAPI, CLI and conformance updates, and an end-to-end check, `tools/check_m8.py`

**Not in M8**

- Classification, registry overrides, classification ranking and the adoption view. These are M9.
- Showing checks in the browser. M10's second increment adds it.
- Quality rules, service levels and nullability from a contract. ODCS `required` describes values, not whether an attribute exists, so M8 doesn't check it.
- Assessing inferred observations. As in the MVP, only confirmed movement raises findings ([RC-2](../GLineage%20Product%20Specification.md#reconciliation-and-coverage)).
- A dataset schema history built from the provider's own runs. The [decision](#decisions) uses the schema on each observation instead.
- Case-insensitive name matching or type checks from `logicalType` alone. See [design choice 4](#design-choices).

## How the checks work

Both checks run for each confirmed observation in a row's movement window, against the agreement revision that covers the observation at its event time, as [AR-3](../GLineage%20Product%20Specification.md#ar--agreement-registry) matches it. A check appears only when the covering revision has the term it tests. Schema checks need `contractRefs`, and attribute checks need a non-empty `permittedAttributes`. Cadence and volume checks work the same way ([reconciliation.py:308](../src/glineage/reconciliation.py#L308)). Observations that are lapsed, undeclared or inferred get neither check.

### Column evidence on observations

Projection records the evidence. Reconciliation decides what it proves. Normalized evidence already keeps the `schema` and `columnLineage` facets through raw reduction ([evidence.py:10](../src/glineage/evidence.py#L10)), and the run's outputs are still in hand when observations are built ([transit.py:244](../src/glineage/transit.py#L244)). Each observation gains a `columnEvidence` object for its origin dataset, which is the provider's dataset on the edge.

| How the data moved | Attributes recorded | Source of the evidence |
| --- | --- | --- |
| A consumer's job reads the provider's dataset | Every `inputFields` entry, field-level or dataset-level, that names the provider's dataset in the `columnLineage` facet of any output of the same delivery | The consumer's run |
| A provider's job writes a dataset on the consumer's endpoint | The keys of that output's `columnLineage` `fields`, which are the attributes written | The provider's run |
| A transit path | The origin's fields, traced back from the delivered form through each leg's field-level lineage | Each leg's run |

Each attribute keeps its transformation types, such as `DIRECT` or `INDIRECT`, and the receipts that carried them. When a run reports column lineage but none of it names the dataset, the evidence records `lineageOmitsDataset`. When a transit leg has no field-level lineage, it records `lineageIncomplete`. Neither counts as reading nothing.

Each origin dataset's provenance also gains `schemaReceiptId`, the receipt whose `schema` facet the observation keeps ([deliveries.py:107](../src/glineage/deliveries.py#L107)). A check can then cite the event that showed the schema.

The projection never decides whether an input schema counts as columns read. That depends on the source's registration as of the report's checkpoint, so it happens at report time ([design choice 1](#design-choices)).

### The source flag

`register_source` gains an optional boolean, `inputSchemaShowsColumnsRead`, which defaults to false ([models.py:245](../src/glineage/models.py#L245)). An operator sets it for a source whose integration reports only the columns a job read in an input's `schema` facet. It has two effects for observations whose schema came from that source:

- **Attribute checks.** Where an observation has no column lineage for the dataset, its input schema's top-level field names count as the attributes read, with basis `inputSchema`.
- **Schema checks.** The schema can't show a missing attribute, so missing attributes are reported as unchecked rather than as a breach.

The flag is read from the latest `register_source` ledger entry for the source at or before the report's checkpoint. Changing it affects later reports only.

### Joining an observation to a contract

For each contract reference on the covering revision, reconciliation finds the contract dataset that describes the edge's dataset:

1. **Mapping.** A `contractRefs[].datasets` mapping whose namespace and name equal the edge's dataset. Mappings take precedence.
2. **Derived identity.** Otherwise, a row in `projection_contract_dataset` for a registered version the reference covers, with the same namespace and name.

The registered versions come from `projection_contract` at the report's checkpoint. A literal `version` covers that version. A `versionRange` covers every registered version within its bounds, using Semantic Versioning precedence as `permits_contract` does today. A contract version describes the same document whenever it was registered, so a version registered after the observation still applies.

A reference that can't be joined gives an unknown schema check with one of these reasons:

| Reason | When |
| --- | --- |
| `contract_not_registered` | No version the reference covers is registered |
| `dataset_not_joined` | No mapping and no derived identity names the edge's dataset |
| `join_ambiguous` | Two different contract datasets join the edge's dataset by derived identity |
| `contract_digest_mismatch` | The reference declares a `digest` that differs from the registered document's ([design choice 5](#design-choices)) |

### Schema checks

A schema check compares the observation's `schema` facet for the origin dataset with the joined contract dataset's properties.

- **Paths.** The contract's property paths use physical names, with `[]` for array items. The observed schema's nested `fields` give the same paths. Its `_element` child, the OpenLineage convention for array items, matches `[]`.
- **Missing.** A contract property with no observed field at its path is missing. Nested properties are checked only where the observed field lists its own `fields`. A field the projection truncated, marked `fieldsTruncated`, leaves its children unchecked.
- **Retyped.** A contract property's `physicalType` that differs from the observed field's `type` after normalization is retyped ([design choice 4](#design-choices)). A property with only a `logicalType`, or an observed field with no type, is listed as type-unchecked.
- **Added.** An observed field with no contract property at its path is added. It is a warning shown in the check, and it doesn't raise a finding.

The check's status is `drift` when anything is missing or retyped, and `conforms` otherwise. Under a range, the check tries every registered version the reference covers. It conforms against the highest version that has no missing or retyped attribute. Otherwise it reports drift against the highest registered version. An observation with no `schema` facet for the dataset gives `unknown` with `no_schema_evidence`.

```json
{
  "status": "drift",
  "agreement": {"agreementId": "crm-billing", "revisionId": "v1", "activationReceiptId": "…"},
  "eventTime": "2026-11-23T11:11:30.283426Z",
  "contract": {"type": "ODCS", "id": "crm-customer", "version": "2.1.0", "digest": "sha256:…",
               "adapter": {"name": "odcs", "version": "1.0.0"}, "dataset": "customers", "join": "mapping"},
  "missing": [["email"]],
  "retyped": [{"path": ["customer_id"], "expected": "bigint", "observed": "text"}],
  "added": [["loyalty_tier"]],
  "typeUnchecked": [["address", "city"]],
  "schemaReceiptId": "…"
}
```

Each check names the contract version and the adapter that parsed it, which closes the part of AC-22 that M7 left to findings.

### Attribute checks

An attribute check compares the attributes the observation shows were read with the covering revision's `permittedAttributes` ([agreements.py:83](../src/glineage/agreements.py#L83)).

- **Basis.** It uses column lineage when there is any for the dataset. Otherwise it uses the input schema from a flagged source. Otherwise it is `unknown` with `no_column_evidence`, `lineage_omits_dataset` or `lineage_incomplete`.
- **Comparison.** Names compare as written. A permitted name also permits the names beneath it, so `address` permits `address.city` ([design choice 6](#design-choices)).
- **Status.** The status is `out_of_scope` when any attribute read isn't permitted, and `permitted` otherwise. The check lists every attribute read, with its transformation types, and the ones outside the list.

An empty `permittedAttributes` list means the agreement doesn't restrict attributes. Every existing agreement has one, so no existing agreement gains an attribute check.

### Findings and precedence

`FINDING_ORDER` gains `out_of_scope_attributes` after `undeclared_flow` ([reconciliation.py:15](../src/glineage/reconciliation.py#L15)).

| Order | Finding | Raised by |
| --- | --- | --- |
| 4 | Out-of-scope attributes | Any observation in the window with an `out_of_scope` attribute check. The finding lists those observations and checks. |
| 5 | Drift | A cadence or volume check in drift, as now, or any observation with a schema check in drift. The finding keeps cadence and volume checks in `checks` and adds `schemaChecks`. Its reason names what drifted. |

A row lists every check in `schemaChecks` and `attributeChecks`, including those that conform or are unknown, beside `cadenceChecks` and `volumeChecks`. A governed flow whose checks are unknown stays governed, and its checks show *unknown*. The report never says that attributes or schema conform without evidence.

### Rule version and report series

Reports move from rule version `mvp-draft-4` to `phase2-draft-1` ([reconciliation.py:30](../src/glineage/reconciliation.py#L30)). The report series key already includes the rule version ([report_history.py:64](../src/glineage/report_history.py#L64)). Reissuing a report end under the new rules therefore starts a new series, and earlier reports and finding histories stay as issued. A report on agreements with no contract references and no permitted attributes has the same rows under both versions.

## Storage, projection and replay

M8 adds no tables. Migration `0010` adds an index, so a report reads each source's registration at its checkpoint without scanning the ledger. Migration `0009` sets the projection generation to zero, as migrations `0005` and `0006` do ([0006_review_fixes.sql:57](../src/glineage/migrations/0006_review_fixes.sql#L57)). The projector then rebuilds every observation with column evidence on startup ([projection.py:392](../src/glineage/projection.py#L392)). The evidence comes only from normalized events, so a rebuild after raw reduction produces the same evidence. The schema and attribute checks are evaluated at report time from the projection and the registry at the report's checkpoint, as the existing checks are.

The rebuild runs in one transaction when the upgraded service first projects. Step 7 measures how long it takes on the reference workload. The guide will state that time, and it will say to take the usual backup first.

## Interfaces

- **OpenAPI.** `FindingCode` gains `out_of_scope_attributes`. New components are `SchemaCheck`, `AttributeCheck` and `ColumnEvidence`. `Observation`, report rows, the drift finding and `register_source` gain their new fields. Every addition is optional, so existing clients keep working.
- **CLI.** `report preview` and `report show` print one line for each schema or attribute check that isn't clean, such as `Schema drift against ODCS crm-customer 2.1.0: missing email; customer_id bigint → text`. `--finding out_of_scope_attributes` works as for other codes.
- **Conformance.** Two new cases, `schema-drift.case.json` for AC-17 and `out-of-scope-attributes.case.json` for AC-18, use the case format in [case-v1.schema.json](../conformance/case-v1.schema.json) and the ODCS conformance contract.

## Work plan

Each step ends with its tests passing against PostgreSQL 16.14.

| Step | Work | Tests | Done when |
| --- | --- | --- | --- |
| 1 · Column evidence | `columnEvidence` for direct reads, pushes and transit paths, `schemaReceiptId`, migration `0009` | A read through one output and through several. A push. One-leg and two-leg transit. Lineage that omits the dataset, and a leg without field-level lineage. `DIRECT` and `INDIRECT` entries. Incremental projection and a rebuild agree. A raw reduction and rebuild leave the evidence unchanged. An M7 database upgrades and rebuilds. | Observations carry column evidence that survives raw reduction and rebuild. |
| 2 · Contract join | Version selection for literal pins and ranges, the digest check, mapping and derived joins, and the unknown reasons | Each reason in the join table. Mapping over derived identity. A range with several registered versions. A version registered after the observation. | Every observation under an agreement that cites a contract resolves to a contract dataset or an unknown reason. |
| 3 · Schema checks | The comparison rules, type normalization, `schemaChecks` and *Drift* from schema | AC-17. Nested, array and truncated fields. Each type rule. A range where an older version conforms. A flagged source's schema. A test-format contract, whose checks name `glineage-test` 1.0.0. | Schema drift shows in reports with its contract version, adapter and evidence. |
| 4 · Attribute checks | `inputSchemaShowsColumnsRead`, `attributeChecks`, the new finding and its precedence | AC-18. Each basis and unknown reason. The prefix rule. An empty permitted list. Flag changes that apply only to reports at later checkpoints. A row with both new findings shows *Out-of-scope attributes* as primary. | The new finding shows in reports above *Drift*. |
| 5 · Rule version | `phase2-draft-1` | The rest of AC-21. Contract findings rebuild identically after raw reduction. A report issued under `mvp-draft-4` on an M7 database is unchanged after the upgrade, and reissuing it starts a new series. A report without contract terms has identical rows. | Earlier reports are untouched, and new ones use the new rules. |
| 6 · Interfaces | OpenAPI, CLI display, the two conformance cases | The OpenAPI validation test, report and observation documents validated against it, CLI output tests, and both cases in the conformance runner | The interfaces are documented and tested. |
| 7 · End-to-end check and guide | `tools/check_m8.py`, a `docs/m8-contract-checks.md` guide, the README link, CI and Phase 2 plan progress | `check_m8` runs AC-17, AC-18, the rest of AC-21 and the findings part of AC-22 through the installed CLI and HTTP API, locally and against the quickstart image. | `check_m8`, `check_m7` and `check_m1` to `check_m4` pass, and CI is green. |

Step 1 comes first. Steps 3 and 4 can run in parallel once steps 1 and 2 are done.

**Progress, 1 December 2026.**

- **Step 1 is done.** [columns.py](../src/glineage/columns.py) works out each observation's `columnEvidence`, and each dataset's provenance gains `schemaReceiptId`. Migration `0009` resets the projection generation, so observations projected before M8 gain the evidence when the upgraded service first projects.
- **The evidence.** `columnEvidence` lists `attributes`, each with its `name`, `transformations` and `receipts`. It adds `lineageOmitsDataset` or `lineageIncomplete` where they apply. It is absent when the run reports no column lineage, which step 4 reads as `no_column_evidence`.
- **Choices made in the build.**
    - A transit trace follows field-level lineage only, as [column evidence](#column-evidence-on-observations) describes. A dataset-level entry on a transit leg selects rows but delivers no field.
    - A traced attribute gathers the transformation types and receipts of every entry it passed through.
    - A push whose lineage lists no output field records `lineageOmitsDataset`.
    - An observation that groups several transit paths combines them. It lists every attribute any path traced, and sets a flag when any path does. A path with no lineage leaves the evidence incomplete.
    - Transit pairing and column evidence read the same parse of the `columnLineage` facet, so they can't disagree about what it says.
- **Step 2 is done.** [contract_join.py](../src/glineage/contract_join.py) joins an observation's dataset for each contract reference on its covering revision. It reads registered versions from the projection at the report's checkpoint. It returns the versions to check, highest first, each with its contract dataset and how it joined, or one of the four [unknown reasons](#joining-an-observation-to-a-contract). Reports don't show joins yet. Step 3's schema checks carry them.
- **Choices made in the build of step 2.**
    - Under a range, a declared digest selects the covered version with that document. When no covered version has it, the result is `contract_digest_mismatch`, which lists each covered version's digest.
    - A range's candidates are the covered versions that define the joined dataset. A mapped dataset that no covered version defines gives `dataset_not_joined`, which names it.
    - An ambiguous derived join in any covered version makes the reference `join_ambiguous`, because the data might match that version. A mapping resolves the ambiguity.
    - Contracts follow their provider through an alias. If an alias merges two providers that registered the same version, the first registration keeps it, as registration does.
- **Step 3 is done.** [schema_checks.py](../src/glineage/schema_checks.py) compares each confirmed observation's schema with the contract dataset it joins. A report row lists every check in `schemaChecks`, and a check that drifts raises *Drift*. Reports keep rule version `mvp-draft-4` until step 5.
- **Choices made in the build of step 3.**
    - `inputSchemaShowsColumnsRead` arrived in step 3, not step 4, because step 3's tests need a flagged source. It applies only to an input schema. A provider's output schema describes the dataset it wrote.
    - Only the outermost missing or added structure is listed. An observed field counts as added only where the contract lists the attributes beside it, so a structure the contract leaves undescribed adds nothing.
    - A property whose presence can't be checked is listed in `presenceUnchecked` with its reason: `fields_not_listed`, `fields_truncated` or `schema_shows_columns_read`.
    - A missing and an added path that differ only in case are paired in `caseHints`.
    - A type with nested parentheses or angle brackets, such as `struct<id:int>`, compares as written after lower-casing and collapsing whitespace. Array brackets keep the element's alias, so `int4[]` matches `integer[]`.
    - Every check carries `contractRef`, the reference as the agreement declares it without its mappings, so an unknown check names the reference it couldn't join. The join's detail, such as both digests, sits beside `reasonCode`.
    - A schema drift adds the schema's receipt and the contract's registration receipt to the finding's evidence. The finding's reason names schema drift, movement drift or both. A finding from movement alone reads as before.
    - The index is a new migration, `0010`, because the migration runner refuses a changed migration that a database has already applied.
- **Registering a contract now changes a report's schema checks.** The M7 report test and `check_m7` now compare findings, which a registration still doesn't change, and `check_m7` asserts the schema check it then shows. The [M7 guide](m7-contracts.md) says so.
- **Step 4 is done.** [attribute_checks.py](../src/glineage/attribute_checks.py) compares the attributes each confirmed observation shows moved with its covering revision's `permittedAttributes`. A row lists every check in `attributeChecks`. An `out_of_scope` check raises *Out-of-scope attributes*, which ranks fourth, above *Drift*. The API's finding filter accepts the new code, and OpenAPI's `FindingCode` follows in step 6.
- **Choices made in the build of step 4.**
    - Lineage that doesn't name the dataset gives way to a flagged source's input schema. Without one, the check is unknown with `lineage_omits_dataset`.
    - An attribute outside the list is out of scope even where the lineage may be incomplete, because the evidence shows it moved. Where every attribute shown is permitted, incomplete lineage leaves the check unknown with `lineage_incomplete`. A check on lineage carries the evidence's `lineageIncomplete` or `lineageOmitsDataset` flag.
    - An observation that combines several transit paths, one of whose lineage omits the dataset, is unknown with `lineage_omits_dataset` unless it shows an attribute outside the list.
    - For a push, the basis is the output's lineage, which lists the attributes written. A provider's output schema never counts as the columns read.
    - A transit trace whose field-level lineage takes every delivered field from other inputs shows no attribute of the origin, so its check is permitted with no attributes.
    - The finding's evidence adds the receipts that show each attribute outside the list: its lineage receipts, or the schema receipt.
- **Step 5 is done.** Reports use rule version `phase2-draft-1`, set by `RULE_VERSION` in [reconciliation.py](../src/glineage/reconciliation.py). A report issued under `mvp-draft-4` on an M7 database reads the same after the upgrade, its finding histories are unchanged, and reissuing it starts a new series at the same checkpoint. Issued contract findings and their histories survive raw reduction and a rebuild.
- **Found in the build of step 5.** Rows for agreements without contract terms are identical under both versions. Two parts of a report embed whole observation documents, though: a row's `inferredObservations` and the report's `inferredCandidates`. From M8 those documents also carry `columnEvidence` and `schemaReceiptId` where the evidence has them. That comes from step 1's projection, not from the rules, and reports issued before the upgrade keep their documents as issued.
- **Step 6 is done.**
    - **OpenAPI.** [openapi.yaml](../contracts/openapi.yaml) adds `out_of_scope_attributes` to `FindingCode`, and new components `ColumnEvidence`, `SchemaCheck`, `AttributeCheck`, `ContractVersion`, `AttributePath` and `SourceRegistration`. Observations gain `columnEvidence`, report rows gain `schemaChecks` and `attributeChecks`, and finding details name their checks. Every addition is optional.
    - **CLI.** `report preview` and `report show` print a line under a row for each schema or attribute check that isn't clean, and `--finding out_of_scope_attributes` filters as for other codes.
    - **Conformance.** [schema-drift.case.json](../conformance/schema-drift.case.json) and [out-of-scope-attributes.case.json](../conformance/out-of-scope-attributes.case.json) register the ODCS customer contract and run through HTTP in [test_m8_conformance.py](../tests/test_m8_conformance.py).
- **Choices made in the build of step 6.**
    - The cases keep case format 1, because the M6 publication policy pins that schema's digest and a published identity never changes. Format 1 can state a row's primary finding but not its checks, so the runner asserts the checks as well. A second preview in each case uses a one-hour lookback to show the read without evidence on its own: the flow stays governed, and the runner asserts its check is unknown.
    - The cases carry the contract document inline in the registration command, as the API receives it. The runner asserts it equals the conformance contract file.
    - `register_source` had no OpenAPI schema for its data. `SourceRegistration` now documents every field, and a test keeps it equal to the command model.
    - The CLI line for a conforming schema check appears only when the schema adds attributes. Attributes without a type to compare don't make a line.
    - Tests validate real check, report and observation documents against the components, and check that each component declares every field the code writes. Another test keeps `FindingCode`'s order equal to the precedence reports use.
- **Step 7 is done.**
    - **Check.** [check_m8.py](../tools/check_m8.py) runs five scenes through the installed CLI and HTTP API, and takes `--pause` for a demonstration. It covers a report issued before M8, then AC-17, AC-18 and AC-22's findings, and then the rest of AC-21 through a reissue, raw reduction, a rebuild and a restart.
    - **The report before M8.** The check issues it with the service as M7 shipped it, running in the check's own process on a schema with migrations up to `0008`. It uses the same stand-in for M7 as [test_m8_rule_version.py](../tests/test_m8_rule_version.py): no column evidence, no schema or attribute checks, and rule version `mvp-draft-4`. The upgraded service, local or the quickstart image, then applies `0009` and `0010` to that schema.
    - **CI.** Both jobs run `check_m8` after `check_m7`.
    - **Guide.** The [M8 contract checks guide](m8-contract-checks.md) covers the end-to-end check, reading schema and attribute checks, giving them evidence, the source setting, rule versions, and upgrade and rollback. The README links to it.
    - **Upgrade rebuild.** On an Apple silicon laptop with PostgreSQL 16.14 in Docker, the rebuild that `0009` starts was timed on two ledgers. The local reference workload has 592 ledger entries and 288 observations, and its rebuild took 3.8 s. A ledger the size of the proposed pilot profile has 5,296 entries and 2,640 observations, and its rebuild took 99 s. Neither workload carries column lineage, and turning column evidence off didn't change either time. Rebuild time grows faster than the ledger, which matches M6's finding that projection slows as the ledger grows. That finding needs investigating before the pilot, as M6 said. Loading the pilot-sized ledger also missed the transit catch-up budget with one service process, as M6 recorded.
- **Tests.** [test_m8_column_evidence.py](../tests/test_m8_column_evidence.py) has 9 tests, [test_m8_contract_join.py](../tests/test_m8_contract_join.py) has 10, [test_m8_schema_checks.py](../tests/test_m8_schema_checks.py) has 26, 16 of them type rules, [test_m8_attribute_checks.py](../tests/test_m8_attribute_checks.py) has 13, [test_m8_rule_version.py](../tests/test_m8_rule_version.py) has 2 and [test_m8_conformance.py](../tests/test_m8_conformance.py) has 2. Step 6 also adds 3 CLI tests and 2 contract tests, and the static case test checks both new cases. All 559 tests pass against PostgreSQL 16.14, and so do `check_m1` to `check_m4` and `check_m7`.

## Acceptance

| Criterion | What M8 closes |
| --- | --- |
| AC-17 · Dropped, retyped and added attributes, then no schema evidence | All of it |
| AC-18 · A permitted and an unpermitted attribute, then no column lineage | All of it |
| AC-21 · Rebuild after raw reduction, and reissue a pre-Phase 2 report | The rest of it: contract findings rebuild identically, earlier reports are unchanged, and the reissue starts a series under `phase2-draft-1` |
| AC-22 · Test adapter | The rest of it: findings from a test-format contract name `glineage-test` and its version |

**Quality gates.** All existing tests pass, along with the new M8 tests. `check_m1` to `check_m4`, `check_m7` and `check_m8` pass, and CI is green on the merge to main. AC-01 to AC-16 keep passing. Reports issued before the upgrade don't change.

## Design choices

These choices come from this plan, not from the Phase 2 plan. The product owner confirmed all six on 30 November 2026.

1. **The basis for an attribute check is chosen at report time.** Projection records column lineage and keeps the input schema. Reconciliation decides whether a flagged source's schema counts, using the registration at the report's checkpoint. If projection decided, an incremental projection and a rebuild could disagree after the flag changed.
2. **Column lineage counts every reference to the dataset.** That includes `DIRECT` and `INDIRECT` entries at field and dataset level, and the check shows each attribute's transformation types. A filter or join on a column reads it. The alternative, counting only `DIRECT` entries, would miss columns used to select which rows to take.
3. **The new report rule version is `phase2-draft-1`.** The `mvp-draft` series stays with the MVP rules.
4. **Types compare `physicalType` with the observed type, after normalization.** Both are lower-cased and their whitespace is collapsed. When only one side gives parameters, such as `varchar(255)` against `varchar`, only the base names are compared. A short alias table covers common SQL spellings: `int`, `integer` and `int4`; `bigint` and `int8`; `varchar` and `character varying`; `bool` and `boolean`; `decimal` and `numeric`; and the `timestamp` forms. The table changes only with the rule version. A contract `logicalType` alone isn't compared, because it maps to many physical types. Names compare exactly, and a pair of names that differ only in case is shown as a hint.
5. **A digest mismatch makes the schema check unknown instead of raising a finding.** If an agreement's reference declares a `digest` that differs from the registered document's, GLineage can't tell which document the parties agreed. Its schema checks report `contract_digest_mismatch` with both digests. M7 left this decision to M8.
6. **A permitted attribute also permits the names beneath it.** OpenLineage doesn't define how nested fields are named in column lineage. A read name compares as written, and it's permitted when it equals a permitted name or starts with that name followed by `.`.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| A source's input schemas are full schemas but it is flagged as showing columns read | False out-of-scope findings | The flag defaults to false, and the guide says how to confirm an integration's behaviour first. Each check names its basis. |
| Integrations spell types differently from contracts | False retyped attributes | Normalization and the alias table, `physicalType` only, and checks that list both values. Add aliases with a rule version. |
| Names differ in case, as Snowflake reports them | False missing and added attributes | Case-only pairs are shown as a hint. The guide advises writing `physicalName` as producers emit it. |
| The pilot source emits no column lineage | AC-18 can't be shown on pilot evidence in M11 | The pilot decision already asks for a source with column lineage, and the workload's pilot profile requires it. Checks show *unknown* rather than *permitted*. |
| Large schemas or wide lineage slow report evaluation | Report latency over the pilot targets | Compare each distinct pair of schema and contract version once per report. M11 measures it on the pilot workload. |
| The upgrade's projection rebuild takes long on a large ledger | Reads wait for projection after the upgrade | Reads already wait on `minCheckpoint`. Step 7 measures the rebuild on the reference workload, and the guide states the time. |
| OpenLineage defines nested names in column lineage differently later | Prefix matching misreads nested attributes | Names are kept as written, and the comparison is versioned with the rule version. |

## References

- [OpenLineage schema dataset facet](https://openlineage.io/docs/spec/facets/dataset-facets/schema), [SchemaDatasetFacet 1-1-1](https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json)
- [OpenLineage column lineage facet](https://openlineage.io/docs/spec/facets/dataset-facets/column_lineage_facet), [ColumnLineageDatasetFacet 1-2-0](https://openlineage.io/spec/facets/1-2-0/ColumnLineageDatasetFacet.json)
- [Concept definition · Drift rules](../GLineage%20—%20Concept%20Definition.md#drift-rules)
- [M7 contracts guide](m7-contracts.md)
