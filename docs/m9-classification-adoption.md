# M9 classification and adoption · Rank flows by classification and see who pins which contract version

From M9, every dataset in a report has a classification, and reports list the most sensitive flows first. A dataset's classification comes from its provider's contract, unless governance overrides it in the registry. A classification that an event carries is a claim. GLineage checks it, and it never changes the classification. For any contract, the adoption view shows which consumers pin which version, at a time and over a period. It agrees with the *Version lag* finding.

The [M9 plan](m9-classification-adoption-plan.md) records the design and its decisions. The [M7 contracts guide](m7-contracts.md) covers registering contracts.

## Run the end-to-end check

Start the disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m9.py
```

Add `--pause` to wait for **Enter** before each scene when you show the check to someone. Each run uses a disposable schema and short-lived local credentials and removes them on exit. CI runs the check against a locally started service and against the quickstart image. Four scenes follow.

1. **A report issued before M9.** The check runs the service as M8 shipped it, in its own process, on a schema with migrations up to `0010`. It observes a run that claims a classification, then issues a report under rule version `phase2-draft-1`. The upgraded service applies migration `0011` without rebuilding the projection.
2. **Classification and ranking (AC-19).** The check registers the [ODCS customer contract](../conformance/contracts/odcs/customer-contract.odcs.yaml) and sets a classification list. It overrides two datasets, then observes a run that reads four datasets and claims one is `public`. The report ranks the undeclared flows: an override's `restricted`, an override's `confidential`, the contract's `internal`, then an unclassified dataset. The claim shows as differing, and the classification stays `confidential`. The run from before the upgrade claimed too, but M8 didn't keep its tags, so it has no claim to check.
3. **Contract adoption (AC-20).** Three consumers pin version 2.1.0. One moves to 2.2.0, then the provider supersedes 2.1.0. The adoption view lists the two consumers left on 2.1.0 and the one that moved, and shows when each change happened. The report gives the same two *Version lag*.
4. **Earlier reports and replay (AC-21).** The report from scene 1 and its finding histories are unchanged. Reissuing it starts a new series under `phase2-draft-2`. After raw reduction, a rebuild and a restart, the reports, classifications, claims and adoption view are unchanged.

## Set the classification list

Labels rank by a list that governance sets, lowest first. Contracts carry free text, so GLineage can't tell on its own that `restricted` is more sensitive than `internal`. Setting the list needs the `classification:write` grant, which isn't tied to a party. The quickstart and the [pilot auth template](../examples/pilot-auth.example.json) give it to the steward.

```json
{
  "version": 1, "commandId": "classification-list-1", "kind": "set_classification_scale",
  "data": {"labels": ["public", "internal", "confidential", "restricted"], "reason": "Governance policy GP-7"}
}
```

```sh
uv run --locked glineage --auth-file local-auth.json --principal steward classification scale set classification-list.json
```

A later list replaces this one. Labels compare case-insensitively after trimming, so `Restricted` in a contract matches `restricted` on the list. Each label may appear once.

A label that isn't on the list ranks above all of it, because an unknown label is safer treated as sensitive. A report lists such labels in `offListLabels`, so you can add them to the list. A dataset with no classification ranks below the whole list.

## How a dataset is classified

GLineage resolves each dataset's classification at a report's checkpoint, in this order:

1. **An override**, if governance set one for the dataset.
2. **The provider's contracts.** ODCS classifies properties, not datasets, so a contract dataset takes the highest-ranked classification among its properties. A table with one restricted column is restricted.
3. **Otherwise**, the dataset is unclassified.

A contract describes a dataset when the identity derived from its servers names the dataset, or when an agreement maps one of its datasets to it. A mapping counts once the provider's party has activated its agreement, and only for the versions its reference covers. Each contract counts at its newest version that describes the dataset. When several contracts describe it, the highest rank wins. Only the dataset's own provider's contracts count, following aliases, so another party can't classify your data by registering a contract that names it.

`classification show` prints a dataset's classification, every contract dataset that describes it, every override recorded for it and the list:

```sh
uv run --locked glineage --auth-file local-auth.json --principal reader \
  classification show --provider store://crm --namespace postgres://crm-db:5432 --name crm.public.customer
```

```text
Classification of postgres://crm-db:5432 / crm.public.customer from store://crm at checkpoint 25
  confidential, rank 3, from the override set by classifier: Emails are hashed
  Contract ODCS crm-customer 2.1.0 · customers (derived): restricted on email, address.postcode
  Override at 2026-11-23T12:00:00Z by classifier: confidential · Emails are hashed
  List, lowest first: public, internal, confidential, restricted
```

The API is `GET /api/v1/classifications` with `providerId`, `namespace` and `name`.

## Override a dataset's classification

An override replaces whatever the contracts say, and records who set it and why. It is keyed by namespace and name, so it can classify a flow from an endpoint nobody has registered.

```json
{
  "version": 1, "commandId": "classify-customer-1", "kind": "set_dataset_classification",
  "data": {"namespace": "postgres://crm-db:5432", "name": "crm.public.customer", "classification": "confidential",
           "reason": "Emails are hashed"}
}
```

```sh
uv run --locked glineage --auth-file local-auth.json --principal steward classification set classify-customer.json
```

A later override for the same dataset replaces it. To clear it, send `"classification": null` with a reason. The contracts then classify the dataset again. Clearing a dataset that has no override is refused with `classification_override_not_found`.

## Claims on events

A producer can tag a dataset with its classification through the standard OpenLineage [`tags` facet](https://openlineage.io/docs/spec/facets/dataset-facets/tag-facet). A tag whose key is `classification`, in any case, and that names no `field`, is a claim about the whole dataset:

```json
"facets": {"tags": {"_producer": "https://example.com/producer",
                    "_schemaURL": "https://openlineage.io/spec/facets/1-0-0/TagsDatasetFacet.json",
                    "tags": [{"key": "classification", "value": "public", "source": "INTEGRATION"}]}}
```

The observation records the claim with its receipt and source. A report checks each claim on a row's observations, and lists the checks in the row's `classificationClaims`. A check is `matches`, `differs`, or `unverifiable` when the dataset is unclassified. A claim never changes the classification. Tags with other keys, such as `pii`, and tags for a single field aren't read.

## What reports show

- **Classification.** Each row and each inferred candidate shows its dataset's `classification`, with its label, rank, source and the contracts that give it.
- **Ranking.** Rows rank highest first, then by edge. Filtering by `undeclared_flow` or `expired_but_flowing` gives the most sensitive flows first.
- **Attribute classifications.** Where M8's attribute checks name attributes, the row's `attributeClassifications` gives the classification a contract property gives each one. An out-of-scope finding then shows when the attribute outside the list is the sensitive one.
- **The list.** A report names the list it used in `classificationScale`, and any labels off it in `offListLabels`.
- **Findings.** Classification sits on the row, not in findings. A classification change re-ranks the rows of the next report in the same series, and the findings keep their histories.

`report preview` and `report show` print each row's classification after its primary finding. They also print a line for each claim that differs or can't be checked:

```text
store://crm → app://billing  postgres://crm-db:5432 / crm.public.orders  undeclared_flow · restricted
store://crm → app://billing  postgres://crm-db:5432 / crm.public.customer  undeclared_flow · confidential
  Classification claim at 2026-11-23T11:05:00Z: public, but the dataset is classified confidential
store://crm → app://billing  postgres://crm-db:5432 / crm.public.notes  undeclared_flow · unclassified
```

Reports use rule version `phase2-draft-2`. Reports issued under `phase2-draft-1` stay as issued, and reissuing one starts a new series.

## See who pins which contract version

```sh
uv run --locked glineage --auth-file local-auth.json --principal reader contract adoption \
  --provider store://crm --type ODCS --id crm-customer --at 2026-11-23T12:00:00Z --since 2026-11-23T09:00:00Z
```

```text
Adoption of ODCS crm-customer from store://crm at 2026-11-23T12:00:00Z (checkpoint 25)
Registered 2.2.0, 2.1.0 · superseded 2.1.0 from 2026-11-23T11:00:00Z
  app://billing  crm-billing v1  pins 2.1.0  superseded · version lag · 2 observations, latest 2026-11-23T11:05:00Z
  app://finance  crm-finance v1  pins 2.1.0  superseded · version lag · 0 observations
  app://marketing  crm-marketing v2  pins 2.2.0  current · 0 observations
Changes since 2026-11-23T09:00:00Z
  2026-11-23T10:00:00Z  app://billing started pinning 2.1.0 (crm-billing v1)
  2026-11-23T10:00:00Z  app://finance started pinning 2.1.0 (crm-finance v1)
  2026-11-23T10:00:00Z  app://marketing started pinning 2.1.0 (crm-marketing v1)
  2026-11-23T10:30:00Z  app://marketing moved from 2.1.0 to 2.2.0 (crm-marketing v2)
  2026-11-23T11:00:00Z  2.1.0 superseded
```

**At the time `--at`**, the view lists each agreement active then that cites the contract. For each, it gives:
- the version or range it pins, and the registered versions that covers
- a status: `current`, `superseded`, `unregistered`, or `range` for a version range
- `versionLag`, which is true exactly when a report ending at the same time gives that agreement *Version lag*. A range never lags, but it names the superseded versions it covers.
- its movement: the confirmed observations it covered in the period, and the contract versions their emitters claimed

**Over the period**, the view lists each change after `--since` and up to `--at`. A consumer starts, moves to another pin, or ends, or a version is superseded. An amendment that keeps the pin isn't a change.

`--at` defaults to now and `--since` to seven days before it. The view is read at a checkpoint, not issued or kept, because the *Version lag* finding is the issued record. The API is `GET /api/v1/contracts/adoption`.

## Upgrade, back up and roll back

The service applies migration `0011` on startup. It adds an index for reading classification commands, and it doesn't rebuild the projection. Events received before the upgrade claim no classification, because their normalized evidence didn't keep the `tags` facet, so projecting them again gives the same observations.

Take a backup before you upgrade, as the [M5 backup check](m5-release.md#verify-a-backup-and-restore) describes. An M8 service refuses to start on a database with migrations it doesn't know, so rolling back means restoring that backup, and everything recorded since the backup is lost.

## What later milestones add

- **The browser.** M10's second increment shows classification and the adoption view in the browser.
- **Policy checks.** Phase 4 can use classification for checks such as "no restricted data through an outbound boundary".
- **Not in M9.** Overrides for single attributes, classification from a catalogue, and a finding for a claim that differs. A later milestone can add the finding if the pilot shows stewards need it.
