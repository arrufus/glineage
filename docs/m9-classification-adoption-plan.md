# M9 · Classification and contract adoption · Plan

**Status** Complete. All seven steps are done · 1 December 2026

M9 gives every dataset in a report a classification that GLineage can rank by, and shows which consumers have adopted which contract version. The classification comes from the contract, through its adapter, unless the registry overrides it. A classification on an event is a claim that GLineage records and checks. It never changes the classification. Reports list the most sensitive flows first, so the first list a steward reads is short. The [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#m9--classification-and-contract-adoption) defines the milestone, and its exit is:

> Reports rank undeclared flows by classification. An adoption view lists which consumers pin which contract versions, at a time and over a period.

M9 builds on [M7](m7-contract-registry-plan.md), which parses each contract property's classification, and on [M8](m8-schema-drift-attributes-plan.md), which joins observations to contracts. Code links point at the lines as they stand at commit `f38f56b`.

## Decisions

The product owner confirmed the four M9 decisions on 1 December 2026. The first is the decision the [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#decisions-made) listed for M9. It answers an open question in the [concept definition](../GLineage%20—%20Concept%20Definition.md#risks-and-open-questions), and the other three follow from it.

| Decision | Choice | Why |
| --- | --- | --- |
| Source of classification | The contract, through its adapter. A registry override replaces it, and records who set it and why. A classification on an event is a claim to check. | The provider's party owns the contract, and each version is fixed. An override covers a dataset whose contract says nothing, or says it wrongly. An emitter has no authority over classification. |
| How labels rank | An ordered list of labels, lowest first, set by a registry command under its own grant and kept in the ledger. For example: `public`, `internal`, `confidential`, `restricted`. | Contracts carry free text: ODCS says a classification "can be anything". Ranking needs an order, and choosing it is a governance decision. The ledger records who set it, and replay reproduces it. |
| Labels outside the list, and datasets with no label | A label that isn't on the list ranks above all of it, and the report lists it so the list can be completed. A dataset with no classification ranks below all of it. | Treating an unknown label as sensitive is the safe default, and listing it shows the gap. Most datasets start with no label. Ranking them first would make the first list long, which ranking is meant to prevent. |
| A claim that differs from the classification | It is recorded, and its check shows on the observation. It raises no finding. | AC-19 asks for the claim to be recorded and checked. A finding would need a place in the precedence, and the concept definition gives it none. A later milestone can add one if the pilot shows stewards need it. |

The product owner also confirmed the plan's ten [design choices](#design-choices) on the same day.

## Scope

**In M9**

- A classification list, ordered lowest to highest, and dataset overrides, as registry commands with a `classification:write` grant
- Each dataset's classification, resolved from contracts and overrides at the report's checkpoint, with its sources
- Classification claims from the OpenLineage `tags` facet, recorded on observations and checked in reports
- Report rows that show their dataset's classification and are ranked highest first, and attribute checks that show each attribute's classification
- A classification read, and a contract adoption view at a time and over a period
- Rule version `phase2-draft-2`
- Migration `0011`, an index for reading classification commands
- OpenAPI, CLI and conformance updates, and an end-to-end check, `tools/check_m9.py`

**Not in M9**

- Overrides for single attributes. An attribute's classification comes only from its contract.
- Classification from a catalogue. Phase 4's catalogue work can add it as another source.
- Policy checks, such as "no restricted data through an outbound boundary". These are Phase 4.
- Classification and adoption in the browser. M10's second increment adds them.
- A finding for a claim that differs. See [decisions](#decisions).
- Claims on events received before the upgrade. Normalized evidence didn't keep the `tags` facet, and raw payloads may already be reduced.

## How it works

### Where a dataset's classification comes from

GLineage resolves a classification for each dataset a report shows, at the report's checkpoint. An override comes first, then the contracts. Otherwise the dataset is unclassified.

- **Override.** `set_dataset_classification` names a dataset by namespace and name, gives a label and a reason, and replaces any earlier override for that dataset. A `null` label clears it. Overrides are keyed by dataset, not by provider, so governance can classify a flow from an endpoint nobody has registered.
- **Contracts.** ODCS v3 classifies properties, not datasets: the [ODCS 3.2.0 schema](../src/glineage/schemas/vendor/odcs-json-schema-v3.2.0-20261117.json) has `classification` only on a property, and the parsed record keeps it there ([base.py:64](../src/glineage/contract_adapters/base.py#L64)). A contract dataset's classification is therefore the highest-ranked classification among its properties ([design choice 1](#design-choices)).
- **Which contracts.** A contract describes a dataset when its derived identity equals the dataset, or when an agreement for that provider maps one of its datasets to it. Each contract contributes its highest registered version. When several contracts describe the dataset, the highest rank wins, and the classification lists every source ([design choice 2](#design-choices)).

A classification is read at the report's checkpoint, like contracts and source registrations. It isn't effective-dated, so a report issued after an override shows the override, and reports already issued keep what they showed.

```json
{
  "label": "restricted", "rank": 4, "source": "override",
  "override": {"receiptId": "…", "subject": "governance-lead", "reason": "Holds postcodes", "receivedAt": "…"},
  "contracts": [{"type": "ODCS", "id": "crm-customer", "version": "2.1.0", "dataset": "customers",
                 "label": "confidential", "properties": [["email"]]}]
}
```

`rank` is the label's position on the list, counting from 1. A label off the list has the list's length plus one and `"onList": false`. An unclassified dataset has rank 0 and no label. Labels compare case-insensitively after trimming.

### The classification list

`set_classification_scale` sets the whole list, lowest first, with a reason. A later command replaces it. Until one is set, every label is off the list, so every classified dataset ranks above every unclassified one. A report names the list it used and the receipt that set it, and lists the labels it found off the list.

Both commands need `classification:write`. The grant isn't scoped to a party, because a governance team classifies across providers ([design choice 9](#design-choices)).

### Claims on events

OpenLineage defines a standard [`tags` dataset facet](https://openlineage.io/docs/spec/facets/dataset-facets/tag-facet). Each tag has a `key` and a `value`, and optionally a `source` and the `field` it applies to ([TagsDatasetFacet 1-0-0](https://openlineage.io/spec/facets/1-0-0/TagsDatasetFacet.json)). A tag whose key is `classification`, in any case, and that names no field is a claim about the dataset's classification. No new GLineage facet version is needed.

- **Evidence.** Normalized evidence keeps the `tags` facet from M9 ([evidence.py:10](../src/glineage/evidence.py#L10)). Deduplication digests the whole event, not the normalized one, so a producer's retry across the upgrade still matches its first send.
- **Projection.** Each origin dataset's provenance gains `classificationClaims`, with each claimed label and the receipt that carried it, beside the agreement claim it already keeps ([deliveries.py:106](../src/glineage/deliveries.py#L106)).
- **Check.** In a report, each assessed observation with a claim gains `classificationClaim`. Its status is `matches` when the claimed label equals the classification, `differs` when it doesn't, and `unverifiable` when the dataset is unclassified. The claim never changes the classification.

### Ranking and display in reports

- **Rows.** Each row gains `classification`. Rows sort by rank, highest first, then by edge, as they sort now ([reconciliation.py:439](../src/glineage/reconciliation.py#L439)). Filtering by `undeclared_flow` or `expired_but_flowing` gives the steward's list most sensitive first. Inferred candidates sort the same way.
- **Attribute checks.** Each attribute that an M8 check lists gains the classification of the contract property it names, where one describes it ([design choice 10](#design-choices)). An out-of-scope finding then shows when the attribute outside the list is the sensitive one.
- **Findings.** Classification sits on the row, not in the finding details. A classification change re-ranks the rows without revising finding histories ([design choice 4](#design-choices)).
- **Report.** The report names the classification list and lists the labels it found off the list.

Reports move from `phase2-draft-1` to `phase2-draft-2` ([reconciliation.py:21](../src/glineage/reconciliation.py#L21)), so reissuing starts a new series, and earlier reports stay as issued.

### Contract adoption view

For one contract, the adoption view lists each consumer whose agreement cites it. A contract is identified by provider, type and ID, and the provider follows aliases as in M8.

- **At a time `T`.** The view lists each agreement revision active at `T` that cites the contract. For each it gives:
  - the consumer and the agreement reference
  - the version or range the revision pins, and the registered versions it covers
  - the pin's status: `current`, `superseded` (a literal pin whose version is superseded by `T`), `range` (with any superseded versions it covers) or `unregistered`
  - `versionLag`, true exactly when a report at `T` gives that revision *Version lag*
- **Observed movement.** For each revision, the view gives the confirmed observations it covers in the period: their count, the latest event time, and the contract versions the emitters claimed.
- **Over a period.** Between `since` and `T`, the view lists each change in time order, with its receipt. A change is a revision citing the contract starting or lapsing, an amendment that changed the version or range, or a supersession taking effect. Together they show when each consumer moved.

`T` defaults to now, and `since` to `T` less the default report lookback. The view is read at a checkpoint, like the contract list. It isn't issued or kept, because a report's *Version lag* finding is the issued record ([design choice 8](#design-choices)). It uses the same supersessions and the same current-revision rule as version lag ([reconciliation.py:249](../src/glineage/reconciliation.py#L249)), so the two can't disagree.

## Storage, projection and replay

M9 adds no tables. The two commands go in the ledger like other registry commands. Migration `0011` adds an index on them, as `0010` does for source registrations, so a report reads them at its checkpoint without scanning the ledger.

M9 needs no projection rebuild. Observations gain `classificationClaims` only from events whose normalized evidence keeps a `tags` facet, and only events received after the upgrade have one. Projecting an older event gives the same document as before, so an upgraded projection already matches a rebuild. This matters because M8's upgrade rebuild took 99 s on a ledger the size of the proposed pilot profile.

Raw reduction leaves the `tags` facet in normalized evidence, so claims rebuild identically. Resolution and ranking happen at report time from the ledger, the contract projection and the agreements at the checkpoint, as M8's checks do.

## Interfaces

- **Registry.** `set_classification_scale` and `set_dataset_classification`, with the `classification:write` grant. The quickstart and the [pilot auth template](../examples/pilot-auth.example.json) grant it to the steward.
- **Reads.** A classification read for one dataset gives the resolved classification and the overrides recorded for it. `/api/v1/contracts/adoption` gives the adoption view. Both read at a checkpoint and take `minCheckpoint`.
- **OpenAPI.** New components are `Classification`, `ClassificationClaim` and `ContractAdoption`. Report rows, inferred candidates, observation assessments and attribute checks gain their new fields, and the report gains its list and its off-list labels. Every addition is optional.
- **CLI.**
  - `classification scale set`, `classification set` and `classification show`
  - `contract adoption --provider --type --id --at --since`
  - `report preview` and `report show` print each row's classification after its primary finding.
- **Conformance.**
  - `classification.case.json` covers AC-19. Case format 1 checks the order of report rows, so it can expect undeclared flows ranked by classification.
  - `contract-adoption.case.json` covers AC-20 through version lag. The runner checks the adoption view, which the case format can't express, as M8's runner checks M8's checks.

## Work plan

Each step ends with its tests passing against PostgreSQL 16.14.

| Step | Work | Tests | Done when |
| --- | --- | --- | --- |
| 1 · List and overrides | The two commands, the grant, migration `0011`, and their OpenAPI | Validation and authority. A replaced list and a replaced or cleared override. Provenance. A command after a report's checkpoint doesn't reach that report. | Both commands are recorded with their provenance and read at a checkpoint. |
| 2 · Resolution | Classification from contracts and overrides, and the classification read | The highest property. Derived and mapped joins. The highest version. Several contracts. Override first, and cleared. Labels off the list, and labels in another case. Aliases. Identical after raw reduction and a rebuild. | Every dataset in a report resolves to a classification, or to none, with its sources. |
| 3 · Claims | Keep the `tags` facet, project claims, and check them in reports | A dataset tag and a field tag. The key in another case. Claims on reads, pushes and transit paths. Each status. A retry across the upgrade still deduplicates. An M8 database upgrades without a rebuild, and incremental projection matches a rebuild. | Claims are recorded and checked, and never change a classification. |
| 4 · Ranking and rule version | Row classification and order, attribute classifications, the report's list and off-list labels, `phase2-draft-2` | AC-19's ranking. Order is stable. A classification change leaves finding histories unchanged. Earlier reports are unchanged, and reissuing starts a new series. | Reports rank undeclared flows by classification. |
| 5 · Adoption view | The view at `T` and over a period, through the API and the CLI | AC-20. Ranges, unregistered versions and aliases. Movement and claimed versions. The view and version lag agree at every `T` in a sequence of changes. | The view lists who pins what, at `T` and over a period. |
| 6 · Interfaces | OpenAPI, CLI display and the two conformance cases | The OpenAPI test and documents validated against it, CLI output tests, and both cases in the conformance runner | The interfaces are documented and tested. |
| 7 · End-to-end check and guide | `tools/check_m9.py`, a `docs/m9-classification-adoption.md` guide, the README link, CI and Phase 2 plan progress | `check_m9` runs AC-19, AC-20 and the classification part of AC-21 through the installed CLI and HTTP API, locally and against the quickstart image | `check_m9`, `check_m8`, `check_m7` and `check_m1` to `check_m4` pass, and CI is green. |

Step 1 comes first, and step 2 follows it. Step 5 depends on nothing in steps 1 to 4, so it can run beside them.

**Progress, 1 December 2026.**

- **Step 1 is done.** [classification.py](../src/glineage/classification.py) defines `set_classification_scale` and `set_dataset_classification`, which need the new `classification:write` grant. It also reads the list and the overrides as they stand at a checkpoint, each with its receipt, checkpoint, time, principal and reason. Migration `0011` adds the index that read uses. OpenAPI documents both commands, and the quickstart and the pilot auth template grant `classification:write` to the steward.
- **Choices made in the build of step 1.**
    - Clearing an override for a dataset that has none is refused with `classification_override_not_found`, so a mistyped dataset name can't record a clearing.
    - Commands are stored without null fields, so a stored clearing has no `classification`. The reader treats a missing classification as a clearing.
    - The reader keeps every override and clearing for each dataset in order, for step 2's classification read.
    - A dataset override's receipt names the dataset as its `resourceId`. A list's receipt names none.
    - A label is 1 to 512 characters and must contain a character other than whitespace. A reason is 1 to 4,096 characters.
    - `check_m8` checked that `0009` and `0010` were the last migrations applied. It now checks that they were applied, so later migrations don't break it.
- **A fix to step 1.** The projector refuses ledger kinds it doesn't know, and step 1 didn't add the two new ones, so the first classification command stopped projection. Step 1's tests never advanced projection, so they missed it. The projector now passes over both commands, which change no projected record, and a test advances projection and rebuilds after them.
- **Step 2 is done.** [classification.py](../src/glineage/classification.py) resolves a dataset's classification at a checkpoint: its override, or else the highest-ranked label among its provider's contracts. `/api/v1/classifications` reads one dataset's classification with its sources, every override recorded for it, and the list. OpenAPI documents the read. Reports don't show classification yet. Step 4 adds it.
- **Choices made in the build of step 2.**
    - Contracts count only from the dataset's provider, following aliases. Any party can register a contract for its own endpoint, so another party's contract that derives the same identity doesn't classify the dataset.
    - A mapping counts once its revision is activated. Either party may propose an agreement, but only the provider's party activates it. A mapping applies only to the versions its reference covers, as in M8's join.
    - Each contract counts at its newest version that describes the dataset. A newer version that drops the dataset doesn't take away the classification an older one gives.
    - Versions order by Semantic Versioning precedence when every registered version of the contract is one, and otherwise by registration.
    - Where labels tie on rank, the first source wins, ordered by contract type, ID and dataset name, so the result doesn't depend on registration order. Within a contract dataset, the first property with the highest rank gives the label.
    - The read needs `providerId`, because contracts belong to a provider. Overrides are keyed by dataset alone.
    - A classification lists every contract dataset that describes the dataset, including those with no classified property.
    - The read's OpenAPI arrives with the read rather than in step 6, so tests validate its documents now.
- **Step 3 is done.** Normalized evidence keeps the `tags` facet. Each dataset's provenance on an observation gains `classificationClaims`: each claimed label, the receipt that carried it, and the tag's `source` where it gives one. Reports check each claim on a row's observations against the dataset's classification, and list the checks in the row's `classificationClaims`. Each check has the observation's event time and run, the claim, its status, and the classification it was checked against.
- **Choices made in the build of step 3.**
    - **Claim checks sit on the row, not on the assessed observations.** The plan put them on the assessed observations, but findings keep those. A classification change would then have revised finding histories, which [design choice 4](#design-choices) rules out. The row lists them beside `schemaChecks` and `attributeChecks`. A test reissues a report after an override changes a claim's status, and the findings keep their IDs.
    - A dataset can carry several claims, and each is checked. A tag repeated with the same label and source counts once, and a blank value claims nothing.
    - Within a run, a later `tags` facet for a dataset replaces an earlier one, as OpenLineage defines for facets.
    - Datasets delivered along a transit path keep their own claims. The check uses only the claims on the dataset the edge shares.
    - Reports now resolve classification for every report. Step 4 uses it for each row.
- **Step 4 is done.** Each report row and inferred candidate shows its dataset's `classification`. Both are ranked highest first, so undeclared flows sort by classification. A report names the classification list it used in `classificationScale`, and the labels it found off the list in `offListLabels`. Reports use rule version `phase2-draft-2`.
- **Choices made in the build of step 4.**
    - **Attribute classifications sit on the row too**, in `attributeClassifications`, one for each attribute the row's checks name that a contract property classifies. The plan put them inside the attribute checks, but *Out-of-scope attributes* findings keep those checks, so a new contract version would have revised them. A test registers a version that reclassifies an attribute, and the finding keeps its ID.
    - The sort is stable, so rows of equal rank keep edge order, and a finding filter keeps the ranking.
    - The list and the off-list labels sit beside the report's settings, not in them. A report series is keyed by its settings, so a new list doesn't start a new series. It re-ranks the next report in the same series.
    - `offListLabels` holds each off-list label once, as first written, in label order. It covers rows and inferred candidates.
    - M8's rule-version tests and `check_m8` now compare with the current rule version rather than `phase2-draft-1`. `check_m7` and the [M7 guide](m7-contracts.md) treat classification as something a registration informs, beside schema checks, since a registered contract now classifies the rows its agreement maps.
- **Step 5 is done.** [adoption.py](../src/glineage/adoption.py) gives the adoption view through `/api/v1/contracts/adoption` and `glineage contract adoption`. For one contract, it lists each consumer whose agreement revision is active at `at`, with the pin, the registered versions it covers, its status, whether it lags and the movement it covered. It also lists the changes since `since`. OpenAPI documents the view.
- **Choices made in the build of step 5.**
    - The view lists one entry for each contract reference on a revision active at `at`.
    - A literal pin is `superseded` when its version's supersession is effective by `at`, whether or not the version is registered, because version lag works by reference. Otherwise it is `unregistered` or `current`. A range is `range`. It never lags, but it names the superseded versions it covers.
    - Movement counts the confirmed observations that the revision itself covered in the period, from `since` up to `at`. Its claimed versions come from the emitters' `glineage_agreement` claims for this contract.
    - The changes run from just after `since` up to and including `at`:
        - `started`: a revision citing the contract begins.
        - `amended`: a successor changes the pin. An amendment that keeps the pin isn't a change.
        - `ended`: a revision lapses with no successor citing the contract. It carries the lapse reason.
        - `superseded`: a version's supersession takes effect.

      Changes at the same instant list in that order: ended, superseded, amended, started. A revision closed before its validity began never took effect, so it shows no change.
    - `at` defaults to now and `since` to seven days before it, the default report lookback. A `since` that isn't before `at` is refused with `invalid_adoption_period`.
    - The view covers every consumer of the contract, whatever its environment.
    - As with the classification read, the view's OpenAPI arrives with it, so tests validate its documents now. The CLI prints the consumers and the changes, and `--json` prints the document.
- **Step 6 is done.**
    - **OpenAPI.** Report rows gain `classification`, `attributeClassifications` and `classificationClaims`, and inferred candidates gain `classification`. The report gains `classificationScale` and `offListLabels`. New components are `ClassificationClaim` and `ClassificationScaleRecord`, which the classification read now shares. A test checks that OpenAPI declares every field of real reports, rows and candidates.
    - **CLI.** `classification set` and `classification scale set` send their command files, and `classification show` prints a dataset's classification, its sources, its overrides and the list. `report preview` and `report show` print each row's classification after its primary finding. They also print a line for each claim that differs or can't be checked.
    - **Conformance.** [classification.case.json](../conformance/classification.case.json) and [contract-adoption.case.json](../conformance/contract-adoption.case.json) register the ODCS customer contract and run through HTTP in [test_m9_conformance.py](../tests/test_m9_conformance.py).
- **Choices made in the build of step 6.**
    - The CLI shows a classification as its label, `unclassified`, or a label marked `(off the list)`. A claim that matches prints nothing. Reports issued before M9 have no classification, and they print as before.
    - `classification set` refuses a file for the list, and `classification scale set` refuses a file for a dataset, as other command files are checked against their kind.
    - The AC-19 case expects its four undeclared rows in rank order, which case format 1 can state. The runner checks the classifications, the override's provenance and the claim.
    - The AC-20 case expects *Version lag* as the primary finding for the two consumers left on 2.1.0. It expects *Unverified agreement* for the one that moved, because no monitoring scope covers its edge. The runner checks the adoption view and its agreement with the report.
    - The AC-20 case also registers version 2.2.0, as the conformance contract under a new version. M8's runner now checks that a case's document is the conformance contract under the command's version.
    - The [M0 guide](m0-contracts.md) lists the two commands and the two cases. It also adds `register_source`'s `inputSchemaShowsColumnsRead`, which M8 left out of that table.
- **Step 7 is done.**
    - **Check.** [check_m9.py](../tools/check_m9.py) runs four scenes through the installed CLI and HTTP API, and takes `--pause` for a demonstration. It covers a report issued before M9, then AC-19 and AC-20, and then the classification part of AC-21 through a reissue, raw reduction, a rebuild and a restart.
    - **The report before M9.** The check issues it with the service as M8 shipped it, running in the check's own process on a schema with migrations up to `0010`. Normalized evidence drops the `tags` facet, and the rule version is `phase2-draft-1`. The stand-in uses the current reconciliation, so its rows already show classification. The scene doesn't depend on that. It shows that the issued report stays as issued, and that migration `0011` applies without a rebuild: the projection's generation is the same before and after the upgrade.
    - **CI.** Both jobs run `check_m9` after `check_m8`.
    - **Guide.** The [M9 classification and adoption guide](m9-classification-adoption.md) covers:
        - the end-to-end check
        - setting the classification list
        - how a dataset is classified
        - overrides and claims
        - what reports show
        - the adoption view
        - upgrade and rollback

      The README links to it.
    - **Results.** `check_m9` passed against a local service and against a quickstart image built from this tree. So did `check_m1` to `check_m4`, `check_m7` and `check_m8`.
- **Tests.** [test_m9_classification_registry.py](../tests/test_m9_classification_registry.py) has 16 tests, [test_m9_classification_resolution.py](../tests/test_m9_classification_resolution.py) has 9, [test_m9_classification_claims.py](../tests/test_m9_classification_claims.py) has 6, [test_m9_classification_reports.py](../tests/test_m9_classification_reports.py) has 5, [test_m9_contract_adoption.py](../tests/test_m9_contract_adoption.py) has 8 and [test_m9_conformance.py](../tests/test_m9_conformance.py) has 2. One of them checks that the view and a report agree on version lag at six times, across supersessions, an amendment and a termination. Step 6 also added 5 CLI tests, and the static case test checks both new cases. All 612 tests pass against PostgreSQL 16.14, 53 of them new in M9.

## Acceptance

| Criterion | What M9 closes |
| --- | --- |
| AC-19 · Classify through the contract, override, and claim a different classification | All of it |
| AC-20 · Supersede a version that two consumers pin and one has moved past | All of it |
| AC-21 · Rebuild after raw reduction, and reissue | The classification part: resolved classifications and claims rebuild identically, and reissuing an M8 report starts a series under `phase2-draft-2` |

**Quality gates.** All existing tests pass, along with the new M9 tests. `check_m1` to `check_m4`, `check_m7`, `check_m8` and `check_m9` pass, and CI is green on the merge to main. Reports issued before the upgrade don't change.

## Design choices

These choices come from this plan, not from the Phase 2 plan. The product owner confirmed all ten on 1 December 2026.

1. **A contract dataset's classification is the highest-ranked classification among its properties.** ODCS v3 classifies only properties. A table with one restricted column is a restricted dataset. That over-classifies wide tables, but it never under-classifies them, and attribute checks show which attributes actually moved.
2. **A dataset's contracts are those that derive its identity or that an agreement maps to it, each at its highest registered version.** Classification describes the dataset now, not the version one consumer pins. Versions compare by Semantic Versioning precedence. A version that isn't one ranks by registration order. When contracts disagree, the highest rank wins, and every source is listed.
3. **Classification is read at the report's checkpoint, not effective-dated.** This matches contracts and source registrations. An override corrects what a dataset is, not what it became at some time.
4. **Classification sits on report rows, not in finding details.** A finding's history then changes only when its result or evidence changes, as now. Classification is context for ranking.
5. **Rows rank highest first across the whole report, then by edge.** A finding filter then gives each list in rank order. The alternative, ranking only undeclared and expired rows, would give a report two orders.
6. **Labels compare case-insensitively after trimming.** Contracts write `Restricted` and `restricted` for the same thing. Reports show each label as its source wrote it.
7. **A claim is a dataset-level tag with the key `classification`.** Field-level tags aren't read in M9. Claims count only from events received after the upgrade.
8. **The adoption view is a read at a checkpoint, not an issued report.** Its changes come from revision intervals and supersessions in the ledger. A report's *Version lag* finding stays the issued record.
9. **`classification:write` isn't scoped to a party.** Classification is a governance role across providers, unlike contract registration, which belongs to the provider's party.
10. **An attribute's classification comes from the property whose path, joined with `.`, equals the attribute's name.** M8 compares attribute names the same way ([design choice 6](m8-schema-drift-attributes-plan.md#design-choices)). An attribute that matches no property shows no classification.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Contracts classify few properties | Most datasets are unclassified, and ranking helps little | Overrides. Reports count unclassified rows. The pilot asks the provider for classified contracts. |
| Contracts use labels the list doesn't hold | Off-list labels rank highest and crowd the first list | Reports list off-list labels, so governance can extend the list. |
| Highest-of-properties over-classifies | A wide table ranks by its most sensitive column | Conservative by design. Attribute checks show the attributes that moved. |
| Integrations tag classification under other keys, such as `pii` | Their claims aren't read | The guide names the key. A configurable key can follow if the pilot needs one. |
| Adoption over a long period with many revisions | Slow reads | The view reads only revisions that cite one contract. M11 measures it on the pilot workload. |
| Projection slows as the ledger grows, as M6 and M8 measured | Any future rebuild takes longer | M9 needs no rebuild. The slowdown itself needs investigating before the pilot, separately from M9. |

## References

- [OpenLineage tags dataset facet](https://openlineage.io/docs/spec/facets/dataset-facets/tag-facet), [TagsDatasetFacet 1-0-0](https://openlineage.io/spec/facets/1-0-0/TagsDatasetFacet.json)
- [ODCS v3.2.0 JSON schema](../src/glineage/schemas/vendor/odcs-json-schema-v3.2.0-20261117.json), as vendored
- [Concept definition · Contract formats](../GLineage%20—%20Concept%20Definition.md#contract-formats), and its risks and open questions
- [Product specification · AR-4](../GLineage%20Product%20Specification.md#ar--agreement-registry), contract identity, supersession and version lag
- [M7 plan](m7-contract-registry-plan.md) and [M8 plan](m8-schema-drift-attributes-plan.md)
