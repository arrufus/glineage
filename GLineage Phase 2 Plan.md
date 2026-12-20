# GLineage Phase 2 Plan

**Status** Complete. M6 to M10 are complete. M11 published `0.2.0` on 3 December 2026, before the pilot, as the product owner decided, and `0.2.1`, which installs on Python 3.12 and later, on 4 December 2026. Facet schema `0-2-0` is published under the canonical host. The pilot owner, Aegis Solutions Ltd, agreed the pilot profile on 5 December 2026. On 20 December 2026 the product owner closed Phase 2 before the pilot had started. The pilot and AC-23 moved into the [Phase 3 plan](GLineage%20Phase%203%20Plan.md#the-pilot-in-phase-3) · 20 December 2026

Phase 2 validates the MVP with a pilot source, makes reconciliation contract-aware, and puts GLineage in a browser. It closes the release gates the MVP left open, then adds the ODCS adapter, schema drift, out-of-scope attribute findings, an authoritative classification source and consumer contract adoption over time. A browser interface lets stewards and reviewers read reports, follow a finding to its evidence and see the graph without the command line. The contract work is the first item in the [product specification's post-MVP sequence](GLineage%20Product%20Specification.md#after-the-mvp). The interface brings forward the foundation of the views the specification places later, because a browser makes GLineage far easier to demonstrate and adopt than the CLI.

The phase ends with release `0.2.0`: a validated pilot, a published facet specification, a browser interface, and a reconciliation report that checks observed schema and attributes against the contract each agreement cites.

## Where the MVP leaves us

The [implementation plan](GLineage%20Implementation%20Plan.md) records M0–M5 as delivered and a release candidate qualified locally. The follow-up to the [M5 code review](docs/m5-code-review.md) fixed every critical, high and medium finding.

| Area | State at the start of Phase 2 |
| --- | --- |
| Reconciliation | All findings that rest on the agreement alone, with coverage. Reports use rule version `mvp-draft-4`. |
| Contract support | By reference only. Agreements store contract type, ID, version or range, location and digest. Version lag is checked, but no contract document is read. |
| Data model ready for Phase 2 | Agreements already store `permittedAttributes`. Normalized evidence keeps the `schema` and `columnLineage` facets through raw reduction. |
| Evidence gaps | Observations keep projected schema fields but not the attributes a consumer read. Classification has no source. |
| Release gates | Pilot validation and public distribution are open. The facet schema identity still uses the placeholder host `schemas.glineage.example`. |
| Carried work | Low-severity review findings L1–L9, and a path-enumeration risk for transit deliveries without delivery IDs. |
| Interface | CLI and JSON API only. The [stakeholder demonstration](docs/mvp-stakeholder-demo.md) ran in a terminal. Reports and agreements can be read only by ID, with no listing. |

## Goal and scope

**Goal.** In a browser, a steward can see where observed movement departs from the contract terms an agreement cites, on a real pilot source. Every finding can be traced to its retained evidence.

| In scope | Out of scope for Phase 2 |
| --- | --- |
| Pilot validation against the targets the pilot owner sets | Harvesters for transfer gateways and warehouses (Phase 3) |
| Facet schema publication, package names and the `0.2.0` release | Impact analysis and consumer register views, policy checks and catalogue export (Phase 4) |
| Contract document registration and the ODCS adapter | Fine-grained read controls, read auditing and as-known-at queries (Phase 5) |
| An adapter interface, proven by ODCS and one test format | Production custom adapters and agreement import connectors (Phase 6) |
| Schema drift and out-of-scope attribute findings | Registry writes in the browser. They stay in the CLI and API, where CI files keep them repeatable. |
| Authoritative dataset classification and classification-ranked reports | Catalogue features in the interface, such as search, glossary or asset documentation, which stay non-goals |
| Consumer contract adoption at a report time and over a period | Contract authoring, contract testing and data quality checks, which stay non-goals |
| A browser interface for reports, graph, finding evidence and history, agreements, adoption and operations, with sign-in | Enforcement of any finding |
| Review findings L1–L9 and the transit path bound | |

## Phase 2 at a glance

```mermaid
flowchart LR
  M6["M6 · Pilot readiness<br/>and release gates"] --> M11["M11 · Pilot validation<br/>and release 0.2.0"]
  M7["M7 · Contract registry<br/>and ODCS adapter"] --> M8["M8 · Schema drift and<br/>out-of-scope attributes"]
  M7 --> M9["M9 · Classification and<br/>contract adoption"]
  M8 --> M11
  M9 --> M11
  M10["M10 · Browser interface"] --> M11
  M8 -. "contract views" .-> M10
  M9 -. "classification and adoption views" .-> M10
```

M6, M7 and M10 can start together. M10's first increment works on the MVP's findings. Its second adds the contract views as M8 and M9 land. M6 depends on decisions from the pilot owner, M7 on the contract ingestion decision, and M10 on the interface technology and sign-in decisions.

## Milestones

| Milestone | Depends on | Demonstrable exit |
| --- | --- | --- |
| M6 · Pilot readiness and release gates | MVP, pilot owner decisions | The pilot source sends events to a deployed GLineage with enterprise tokens. Agreed targets, retention and the facet schema host are recorded. L1–L9 and the transit path bound are closed. |
| M7 · Contract registry and ODCS adapter | MVP, contract ingestion decision | An ODCS contract registered with its digest is parsed into schema, properties and classification. A test adapter for a second format passes the same interface tests. Replay reproduces the parsed contract after raw reduction. |
| M8 · Schema drift and out-of-scope attributes | M7 | A report shows schema drift and out-of-scope attributes with their evidence. Missing column evidence shows as unknown, never as compliant. |
| M9 · Classification and contract adoption | M7 | Reports rank undeclared flows by classification. An adoption view lists which consumers pin which contract versions, at a time and over a period. |
| M10 · Browser interface | MVP API for the first increment. M8 and M9 for the contract views. | A stakeholder signs in, opens a report, moves from a finding to its evidence and history, and sees the graph coloured by finding. The stakeholder demonstration runs in the browser. |
| M11 · Pilot validation and release 0.2.0 | M6, M8, M9, M10 | The pilot meets its agreed targets. Operators explain a contract finding from retained evidence in the browser. `0.2.0` is published under the canonical schema host. |

### M6 · Pilot readiness and release gates

1. Record the pilot owner's decisions: the representative source and monitor, the workload, raw and normalized retention, payload limits, and latency and lag targets. Extend `conformance/reference-workload.json` with a pilot profile that encodes the agreed targets.
2. Deploy GLineage with the enterprise token issuer. Register the pilot's endpoints, mapping rules, sources and monitoring scopes, then connect the pilot's existing OpenLineage transport. Confirm that the monitor attests completeness only after durable receipts.
3. Publish the facet schemas at the canonical host as version `0-2-0`. Accept the `0-1-0` draft identity during a stated transition period, because events already in pilot ledgers carry it. Reserve package names and the repository organisation.
4. Close the low-severity review findings. These cover future-dated activation, future report ends, ingest lock scope, dead code, error responses, permission names, CLI `localhost`, CI pinning and repository hygiene. Bound the number of transit paths enumerated from deliveries without delivery IDs, and report when the bound applies.
5. Decide the OpenLineage community review timing and the sustainability route, both of which the concept definition leaves open.

**Progress, 25 November 2026.** Low-severity findings L1 to L9 are closed. Activation can no longer take effect after its receipt, and scheduled revisions show as `scheduled`. A report end in the future can be previewed, marked provisional, but not issued. Receipt times follow ledger order. Unexpected errors stay in the error contract, and startup validates settings and permission names. Transit derivation now bounds inferred path steps for each delivery and reports when the bound applies, and confirmed paths are never truncated. The product owner chose `https://arrufus.github.io/glineage/` as the canonical schema host. Facet schema `0-2-0` is current there, and ingest accepts the `0-1-0` draft identity throughout 0.2.x. Operator status counts the checkpoint contradictions behind each monitoring scope. A read-only readiness check and an issuer configuration template prepare the pilot deployment. The workload file holds a `pilot` profile with proposed targets, which cannot qualify the pilot until agreed.

**Decision, 26 November 2026.** No enterprise token issuer is available while GLineage is experimental, so the pilot runs its own issuer, `tools/token_issuer.py`, in place of step 2's enterprise issuer. The service verifies its RS256 tokens as it would an enterprise issuer's, so moving to one later changes only the auth file.

**Verified.** All 246 tests passed against PostgreSQL 16.14, 32 of them new, and `check_m1` to `check_m4` passed. The runbook's local deployment rehearsal ran as written. [M6 pilot readiness runbook](docs/m6-pilot-readiness.md)

**Open.** The pilot owner has not yet confirmed the source, workload, retention and targets, so the pilot deployment has not started. Publishing the schema site needs GitHub Pages enabled for the private repository. Package names, the OpenLineage community review timing and the sustainability route remain open.

**Since then, as of 5 December 2026.** Most of these have closed:
- **Pilot decisions.** The pilot owner agreed the source, workload, retention and targets on 5 December 2026. The host, the page-load and rebuild targets, and the names of the producer and monitor are still open.
- **Facet schemas.** Pages has served them since 3 December 2026.
- **Package names.** M11 claimed `glineage` on PyPI and `ghcr.io/arrufus/glineage`.
- **Community review.** The product owner decided on 5 December 2026 that the facets stay GLineage's own for now.
- **Sustainability.** `0.2.x` has six months of fixes under a named maintainer. How maintenance is funded is still an open question in the concept definition.

The deployment with the pilot's own token issuer is M11's step 5, which moved into Phase 3 on 20 December 2026.

### M7 · Contract registry and ODCS adapter

1. Add contract document registration as a versioned registry command. Store the document in the ledger, keyed by provider, type, ID and version, with a computed digest. Refuse a changed document under an existing version, and verify a declared digest. This keeps replay independent of any external location.
2. Define the adapter interface. An adapter takes a registered document and returns the contract's datasets with their properties, types, required flags and classification, or a reasoned failure. Record the adapter name and version with each result, so a report can name the parser that produced it.
3. Implement the ODCS adapter for the current ODCS major version (v3.1.0 at the time of writing; confirm at kickoff). Map ODCS server and dataset identifiers to OpenLineage namespace and name, following the join that Bitol RFC 0011 proposes. Where the join cannot be made, require an explicit mapping on the agreement.
4. Ship a minimal second adapter for a test format in the conformance suite. It proves format neutrality without committing to a production custom format.
5. Add migration `0007`, which projects parsed contracts so replay rebuilds them from ledger records.

**Decision, 29 November 2026.** Contract documents reach GLineage only through registry registration, and GLineage never fetches from `location`. The adapter supports ODCS major version 3. At kickoff the current release was v3.2.0, published on 8 September 2026, not v3.1.0. Bitol RFC 0011 has no recorded decision, and its fields are not in v3.2.0. The ODCS adapter therefore derives OpenLineage identities from server fields where ODCS gives every value the name needs. Elsewhere the agreement's contract reference must map the dataset. The [M7 plan](docs/m7-contract-registry-plan.md) sets out the design and the work steps. It also records four design choices, which the product owner confirmed the same day.

**Progress, 30 November 2026.** M7 is complete. Providers register contract documents through the `register_contract` command or `glineage contract register`. GLineage verifies each document's digest, refuses changed content under a registered version, and keeps the document in its ledger. The ODCS adapter parses `apiVersion` v3.0.0 to v3.2.0 against pinned schemas and derives OpenLineage identities for five server types. A `GLINEAGE-TEST` adapter passes the same interface suite. Agreements can map contract datasets to observed OpenLineage datasets. Migrations `0007` and `0008` add the registry table and the parsed-contract projection, and the compatibility matrix records the contract formats. The [M7 contracts guide](docs/m7-contracts.md) covers registration, reads, ODCS identities, mappings and upgrades.

**Verified.** All 490 tests passed against PostgreSQL 16.14, 244 of them new in M7. `tools/check_m7.py` passed against a local service and against the quickstart image, through the installed CLI and HTTP API. It covers:

- AC-16
- the contract part of AC-21: parsed contracts and documents survive raw reduction, rebuild and restart, and registrations change no report
- AC-22's interface cases for both adapters

`check_m1` to `check_m4` also passed, and CI runs `check_m7` in both jobs. AC-21's contract findings and reissue series, and AC-22's findings that name the adapter, arrive with M8.

### M8 · Schema drift and out-of-scope attributes

1. Project column evidence onto observations. Record the attributes a consumer read from `columnLineage` input fields that reference the provider's dataset. Where the run lists a projected input `schema`, record that too. Say which basis each observation used.
2. Compare the observed schema with the schema of the contract version the agreement pins, or the highest permitted version in its range. A missing or retyped attribute is a breach and produces *Drift*. An added attribute is a warning shown in the check. No schema evidence is *unknown*.
3. Add the *Out-of-scope attributes* finding for attributes read outside the agreement's `permittedAttributes`. Place it fourth in precedence, before *Drift*, as the concept definition orders it. Without column evidence, the check is *unknown* and raises no finding.
4. Bump the report rule version. Issued `mvp-draft-4` reports stay unchanged, and reissuing under the new rules starts a new series.

**Decision, 30 November 2026.** *Out-of-scope attributes* is fourth, before *Drift*, as the concept definition orders it.

- **Attributes read.** Column lineage counts first. An input `schema` facet counts only from a source whose registration says its input schemas show the columns read, because the OpenLineage spec doesn't say whether an input schema is the whole dataset.
- **Schema drift.** It compares the schema each observation carries. A schema from such a source can't show a missing attribute.
- **Version ranges.** Under a version range, an observation conforms if it matches any registered version in the range, and otherwise reports against the highest. This replaces step 2's "highest permitted version", which would report an older permitted shape as drift.

The [M8 plan](docs/m8-schema-drift-attributes-plan.md) sets out the design and the work steps. It also records six design choices, which the product owner confirmed the same day.

**Progress, 1 December 2026.** M8 is complete.

- **Evidence.** Observations record column evidence from column lineage on reads, pushes and transit paths.
- **Schema checks.** Reports join each observation to the contract its agreement cites and compare the schema it carries. A missing or retyped attribute produces *Drift*, an added attribute is a warning, and no schema is *unknown*.
- **Attribute checks.** Reports compare the attributes a run moved with the agreement's permitted list. An attribute outside it produces *Out-of-scope attributes*, fourth in precedence. A source registration can say that its input schemas list only the columns read.
- **Rules and migrations.** Reports use rule version `phase2-draft-1`, and reports issued under `mvp-draft-4` stay as issued. Migration `0009` rebuilds the projection with column evidence, and `0010` adds an index for reading source registrations.
- **Interfaces.** OpenAPI, the CLI and two conformance cases cover the new checks.

The [M8 contract checks guide](docs/m8-contract-checks.md) covers reading the checks, giving them evidence, the source setting and the upgrade.

**Verified.** All 559 tests passed against PostgreSQL 16.14, 69 of them new in M8. `tools/check_m8.py` passed against a local service and against the quickstart image, through the installed CLI and HTTP API. It covers:

- AC-17
- AC-18
- the rest of AC-21: issued contract findings and their histories survive raw reduction, rebuild and restart, a report issued under M7's rules is unchanged after the upgrade, and reissuing it starts a series under `phase2-draft-1`
- AC-22's findings that name the adapter and version

`check_m1` to `check_m4` and `check_m7` also passed, and CI runs `check_m8` in both jobs.

### M9 · Classification and contract adoption

1. Make the contract's classification, read through the adapter, the authoritative source for dataset classification. Allow a registry override that records who set it and why. Treat a classification carried on an event as a claim to check, not a source.
2. Show classification on edges, findings and observations. Rank undeclared and expired flows by classification so the first list a steward reads is short, which is the mitigation the concept definition names for unregistered agreements.
3. Add a contract adoption view. For a contract, list each consumer, the version or range its agreement pins, the supersession status, and observed movement. Show this at a report time `T` and as changes over a period, from registry history.

**Decision, 1 December 2026.** A dataset's classification comes from its contract, through the adapter. A registry override replaces it and records who set it and why. A classification on an event is a claim that GLineage checks, and it never changes the classification.

- **Ranking.** Labels rank by an ordered list that governance sets through the registry. A label off the list ranks above it, and the report names it. A dataset with no label ranks below it.
- **Claims.** A claim that differs shows on the observation. It raises no finding.

The [M9 plan](docs/m9-classification-adoption-plan.md) sets out the design and the work steps. It also records ten design choices, which the product owner confirmed the same day.

**Progress, 1 December 2026.** M9 is complete.

- **Classification.** Governance sets an ordered list of labels and overrides single datasets through two registry commands under a new `classification:write` grant. A dataset's classification is its override, or else the highest-ranked label among its provider's contracts. `glineage classification show` and `/api/v1/classifications` read it with its sources.
- **Claims.** Classification tags on events, from the OpenLineage `tags` facet, are recorded on observations. Reports check them, and they never change a classification.
- **Ranking.** Report rows and inferred candidates show their classification and rank highest first, so undeclared flows sort by classification. Reports use rule version `phase2-draft-2`.
- **Adoption.** `glineage contract adoption` and `/api/v1/contracts/adoption` show which consumers pin which version of a contract, at a time and over a period, in agreement with *Version lag*.
- **Upgrade.** Migration `0011` adds an index and needs no projection rebuild.

The [M9 classification and adoption guide](docs/m9-classification-adoption.md) covers the list, overrides, claims, reports, the adoption view and the upgrade.

**Verified.** All 612 tests passed against PostgreSQL 16.14, 53 of them new in M9. `tools/check_m9.py` passed against a local service and against the quickstart image, through the installed CLI and HTTP API. It covers:

- AC-19
- AC-20
- the classification part of AC-21: classifications, claims and adoption survive raw reduction, rebuild and restart, a report issued under M8's rules is unchanged after the upgrade, and reissuing it starts a series under `phase2-draft-2`

`check_m1` to `check_m4`, `check_m7` and `check_m8` also passed, and CI runs `check_m9` in both jobs.

### M10 · Browser interface

1. Add the read APIs the interface needs: issued reports listed by environment and report end, agreements listed with their current status, endpoint and edge detail with neighbours, and finding counts by code. Each takes the same permissions and reads the same consistent checkpoint as the existing API. Update the OpenAPI contract. Every screen shows the same documents the CLI and API return, so the interface never computes its own findings.
2. Add browser sign-in through the token issuer the API already trusts, using the OpenID Connect authorization code flow with PKCE. Map an identity-provider group claim to grants, so stakeholders need no individual entries in the auth configuration. The quickstart offers a local role picker backed by its development credentials, and only when development tokens are enabled. Roles decide what appears: a producer or monitor sees no graph, raw quarantine payloads stay with operators, and only issuers see the issue action.
3. Build the first increment on the MVP's findings:
    - **Report overview:** endpoint and edge coverage, the low-coverage label, and findings by code. Filters by environment and finding leave the coverage counts unchanged.
    - **Graph:** the endpoints and edges of an environment, coloured by primary finding, with a neighbourhood view for large graphs. Inferred candidates are drawn apart and stay out of the counts.
    - **Edge and finding detail:** observations, the agreement revision, coverage through and pending, interruptions, cadence and volume checks, and evidence receipts linked to their normalized evidence.
    - **History:** issued reports for the same report end, and each finding's issued, superseded and withdrawn revisions.
    - **Agreements:** each agreement's revisions, with proposal, activation and closure provenance.
    - **Operations,** for operators: projection lag, projector health, ingest counts and monitor freshness.
    - **Preview and issue a report,** for issuers.
4. Add the second increment as M8 and M9 land: schema drift and out-of-scope attribute details, classification on edges and findings, and the contract adoption view.
5. Package the interface as static files built in CI with a pinned toolchain, bundled in the wheel and the image, and served by the existing container under `/ui`. Node is needed only to build, which keeps the specification's single application container. Serve it from the API's origin with a Content Security Policy, and keep tokens in memory rather than persistent browser storage.
6. Test in CI with browser end-to-end tests against the packaged image, contract tests against the OpenAPI document, and automated accessibility checks. Rewrite the [stakeholder demonstration](docs/mvp-stakeholder-demo.md) so its scenes are viewed in the browser, with events and registry commands still sent from scripts.

Keep the interface narrow, as the concept definition requires: it reads and explains reconciliation, and it is not a catalogue.

**Decision, 1 December 2026.** The interface is TypeScript and React, built into static files in CI and served by the existing container under `/ui`. People sign in through OpenID Connect with PKCE, and group claims map to grants.

- **The pilot.** GLineage trusts more than one issuer. The pilot keeps its token issuer for producers and monitors, and adds an OpenID Connect provider for people.
- **Scope.** The interface is read-first, plus report preview and issuance. Registry writes stay in the CLI and API.
- **Accessibility.** Core screens meet WCAG 2.2 AA with a keyboard alone, and a table lists the graph's edges.

The [M10 plan](docs/m10-browser-interface-plan.md) sets out the design and the work steps. It also records eight design choices, which the product owner confirmed the same day.

**Progress, 1 December 2026.** M10 is complete.

- **Reads.** The API lists issued reports, agreements and an endpoint's neighbourhood, and gives the signed-in session. Reports carry finding counts, computed when served. The CLI has a command for each read.
- **Sign-in.** The auth file can trust several issuers, each with its own principals, and grants can come from a token's groups. People sign in through OpenID Connect with PKCE, and tokens stay in memory. The quickstart offers a role picker, only with development tokens and on a loopback address.
- **The interface.** It is TypeScript and React, built in CI and in the image, and served under `/ui` with a strict Content Security Policy. Its screens:
    - reports and previews, and the report overview with its filters
    - edge and finding detail, and finding history
    - the graph with its table and neighbourhoods
    - agreements, contracts and adoption, and classification
    - issue, operations and diagnostics

  Each screen needs one grant.
- **Demonstration.** The [stakeholder demonstration](docs/stakeholder-demo.md) runs in the browser. On the local reference workload, the graph opens in under 80 ms at p95.

The [M10 browser interface guide](docs/m10-browser-interface.md) covers opening the interface, signing people in through an identity provider, each screen and its grant, security, development and upgrade.

**Verified.** All 639 tests passed against PostgreSQL 16.14, 27 of them new in M10.

`tools/check_m10.py` passed against a local service and against the quickstart image. It:
- runs 25 browser tests, by keyboard alone, with axe's WCAG 2.2 AA rules on every screen
- checks every API exchange the pages made against the OpenAPI contract
- covers AC-24 to AC-28, and shows the M8 and M9 conformance cases in the browser

`check_m1` to `check_m4` and `check_m7` to `check_m9` also passed, and CI runs `check_m10` in both jobs.

### M11 · Pilot validation and release 0.2.0

1. Run the pilot for the agreed period. Measure ingest and query latency, projection lag and lock contention against the targets, and test backup, restore, replay and raw retention on pilot data. Include interface page loads in the latency targets.
2. Register the pilot's contracts and agreements. Demonstrate schema drift, out-of-scope attributes and adoption on pilot evidence, or record why the pilot source cannot exercise them.
3. In the browser, have an operator explain an issued contract finding from its retained observation, agreement revision, contract version and coverage evidence. This is the pilot readiness test the implementation plan sets.
4. Gather stewards' and reviewers' feedback on the interface. Use it to scope Phase 4's views.
5. Publish `0.2.0`: the facet specification under the canonical host, the conformance set with the new cases, the CLI and helper packages, and the container image with the interface.

**Decision, 1 December 2026.** The product owner decided how `0.2.0` is published and supported:

- **Publication.** The repository becomes public at `0.2.0`. The package is `glineage` on PyPI and the image `ghcr.io/arrufus/glineage`, both published from CI.
- **Support.** `0.2.x` receives security and correctness fixes for six months, under a maintainer the README names.
- **Community review.** The facets go to the OpenLineage community after the pilot validates, no later than `0.2.0`.
- **People's sign-in for the pilot.** The enterprise provider, or else a self-hosted Keycloak.

The pilot owner's decisions on the source, workload and targets are still open. Their targets now include page loads and a rebuild of the pilot's ledger.

The [M11 plan](docs/m11-pilot-validation-release-plan.md) sets out the design and the work steps. Steps 1 to 4 can start now:
- projection on a long ledger
- expired sign-ins
- the pilot runbook for Phase 2
- the release candidate `0.2.0rc1`

The plan also records eleven design choices, which the product owner confirmed the same day.

**Pilot owner's decision, 5 December 2026.** Aegis Solutions Ltd, the pilot owner, agreed the [M6 proposals](docs/m6-pilot-readiness.md#pilot-decisions) unchanged. The `pilot` profile in [reference-workload.json](conformance/reference-workload.json) is now `agreed`. Its source, period, workload, payload limit, retention and latency budgets are the pilot's targets. Before step 5 can start, the pilot owner still has to agree the host, and the page-load and rebuild targets this plan added.

**Decision, 5 December 2026.** The product owner replaced the community review decision of 1 December, whose two conditions couldn't both hold once `0.2.0` came before the pilot. The facets stay GLineage's own for now.

- **Kept.** The facets stay published under the canonical host and versioned on their own, as custom facets. OpenLineage allows custom facets without approval, and GLineage works on plain OpenLineage events, so nothing depends on promotion.
- **Now.** Join the discussion of [OpenLineage issue 5176](https://github.com/OpenLineage/OpenLineage/issues/5176), which proposes an ODCS dataset facet. Ask on the OpenLineage Slack how to list GLineage's facets in the OpenLineage facet registry.
- **Later.** Propose the facets for promotion into the standard once the pilot and adopters show them in use. No release waits for it.

**Decision, 20 December 2026.** The product owner closed Phase 2 without the pilot. Steps 1 to 4 and the release are done. The pilot hadn't started, because its owner's decisions on the host, the page-load and rebuild targets, and the producer and monitor were still open. Steps 5 and 6 and AC-23 move into Phase 3. The pilot keeps its agreed profile and runs on the newest release when its owner settles those decisions, as the [Phase 3 plan](GLineage%20Phase%203%20Plan.md#the-pilot-in-phase-3) records. Until then, release notes say that no pilot has validated GLineage.

## Acceptance criteria

Phase 2 adds these criteria to [AC-01 to AC-15](GLineage%20Product%20Specification.md#acceptance-criteria), which must keep passing.

| ID | Scenario | Pass condition |
| --- | --- | --- |
| AC-16 | Register an ODCS contract version, retry it, then register changed content under the same version and a document whose digest does not match. | The retry returns the original receipt. Changed content returns a conflict. A digest mismatch is refused with a reason. |
| AC-17 | Observe a pinned dataset whose schema drops an attribute, retypes one and adds one. Observe it again with no schema evidence. | The missing and retyped attributes produce *Drift* with the contract version and evidence. The added attribute is a warning. Missing evidence is *unknown*. |
| AC-18 | A consumer's run reads a permitted attribute and one outside the agreement's permitted list. Repeat without column lineage. | The second attribute produces *Out-of-scope attributes* above *Drift* in precedence. Without column evidence, the check is *unknown* and the flow is not reported as compliant on attributes. |
| AC-19 | Classify a dataset through its contract, override it in the registry, and send an event claiming a different classification. | The override applies with its provenance. The event's claim is recorded and checked, and does not change the classification. Undeclared flows sort by classification. |
| AC-20 | Supersede a contract version that two consumers pin and one consumer has moved past. | The adoption view lists the two remaining consumers at `T`, shows when each changed over the period, and agrees with the version-lag findings. |
| AC-21 | Rebuild after raw reduction with registered contracts and issued contract findings. Reissue a pre-Phase 2 report. | Parsed contracts and findings rebuild identically. Earlier reports are unchanged, and the reissue starts a series under the new rule version. |
| AC-22 | Register a document in the test format through its adapter. | The test adapter passes the same interface tests as ODCS, and its findings name the adapter and version. |
| AC-23 | Run the pilot workload for the agreed period. | The agreed latency, lag and retention targets hold. An operator explains one contract finding from retained evidence alone. |
| AC-24 | Sign in through the issuer as a reader, an issuer, an operator and a producer, and through the quickstart's local sign-in. | Each sees only what its grants allow. The producer cannot open the graph, a reader cannot see raw quarantine payloads, and only the issuer can issue. Local sign-in is unavailable unless development tokens are enabled. |
| AC-25 | Open an issued report in the browser, then filter by environment and by finding. | Every count, finding and reason matches the API document for the same report ID. Filters change the rows shown and leave coverage counts unchanged. |
| AC-26 | From a finding, open its observations, evidence, agreement revision, coverage interruptions and history. Reissue the report after a withdrawal. | Each link reaches the record the finding cites. The history shows the withdrawal, and the original report is still shown as issued. |
| AC-27 | Open the reference workload's environment in the graph view. | Edges are coloured by primary finding, inferred candidates are distinct and uncounted, and the neighbourhood view keeps large environments readable. |
| AC-28 | Run the browser end-to-end and accessibility suites against the packaged image. | The stakeholder demonstration's scenes pass in the browser, and core screens meet WCAG 2.2 AA with keyboard-only navigation. |

## Decisions made

| Decision | Choice | Made |
| --- | --- | --- |
| Canonical schema host | `https://arrufus.github.io/glineage/`. Facet schema `0-2-0` is current there, and ingest accepts the `0-1-0` draft identity throughout 0.2.x. | [M6](#m6--pilot-readiness-and-release-gates), 25 November 2026 |
| Pilot token issuer | While no enterprise issuer is available, the pilot runs its own issuer, `tools/token_issuer.py`. Moving to an enterprise issuer later changes only the auth file. | [M6](#m6--pilot-readiness-and-release-gates), 26 November 2026 |
| How contract documents reach GLineage | Through registry registration only. GLineage never fetches from `location`, so replay doesn't depend on external systems. | [M7](#m7--contract-registry-and-odcs-adapter), 29 November 2026 |
| Supported ODCS version | Major version 3, `apiVersion` v3.0.0 to v3.2.0, recorded in the compatibility matrix | [M7](#m7--contract-registry-and-odcs-adapter), 29 November 2026 |
| Precedence of the new finding | *Out-of-scope attributes* is fourth, before *Drift*, as the concept definition orders it. | [M8](#m8--schema-drift-and-out-of-scope-attributes), 30 November 2026 |
| Which column evidence counts | Column lineage first. A run's input `schema` facet counts only from a source whose registration says its input schemas show the columns read. Otherwise the check is *unknown*. | [M8](#m8--schema-drift-and-out-of-scope-attributes), 30 November 2026 |
| Schema evidence for drift | The `schema` facet each observation carries. A schema from a source flagged as showing only columns read can't show a missing attribute. | [M8](#m8--schema-drift-and-out-of-scope-attributes), 30 November 2026 |
| Contract version under a range | An observation conforms if it matches any registered version in the range. Otherwise it reports against the highest. | [M8](#m8--schema-drift-and-out-of-scope-attributes), 30 November 2026 |
| Source of classification | The contract, through its adapter, with an audited registry override. A classification on an event is a claim to check. This answers an open question in the concept definition. | [M9](#m9--classification-and-contract-adoption), 1 December 2026 |
| How classification labels rank | An ordered list, lowest first, that governance sets through the registry under its own grant | [M9](#m9--classification-and-contract-adoption), 1 December 2026 |
| Labels off the list, and datasets with no label | A label off the list ranks above it, and the report names it. A dataset with no label ranks below it. | [M9](#m9--classification-and-contract-adoption), 1 December 2026 |
| A classification claim that differs | It shows on the observation and raises no finding. | [M9](#m9--classification-and-contract-adoption), 1 December 2026 |
| Interface technology and packaging | TypeScript and React, built by Vite into static files in CI and served by the existing container under `/ui`. Cytoscape.js draws the graph, oidc-client-ts signs people in, and API types come from the OpenAPI contract. Node is needed only to build. | [M10](#m10--browser-interface), 1 December 2026 |
| Browser sign-in and role mapping | The OpenID Connect authorization code flow with PKCE, with RS256 JWT access tokens for GLineage's audience. Group claims map to grants, and tokens stay in memory. | [M10](#m10--browser-interface), 1 December 2026 |
| Who signs people in to the pilot | GLineage trusts more than one issuer. The pilot keeps its token issuer for producers and monitors, and adds an OpenID Connect provider for people: the enterprise provider if one is available, or a self-hosted one. | [M10](#m10--browser-interface), 1 December 2026 |
| Interface scope | Read-first, plus report preview and issuance. Registry writes stay in the CLI and API. | [M10](#m10--browser-interface), 1 December 2026 |
| Accessibility standard | WCAG 2.2 AA for core screens, usable with a keyboard alone. A table lists the graph's edges. | [M10](#m10--browser-interface), 1 December 2026 |
| Self-hosted sign-in for the pilot | If the enterprise identity provider can't register a public client for GLineage in time, the pilot runs Keycloak, pinned by digest, beside the service. | [M11](#m11--pilot-validation-and-release-020), 1 December 2026 |
| Publication and repository visibility | The repository becomes public at `0.2.0`. The package is `glineage` on PyPI and the image `ghcr.io/arrufus/glineage`, both published from CI. M11 claims both names before the pilot. | [M11](#m11--pilot-validation-and-release-020), 1 December 2026 |
| Support after `0.2.0` | `0.2.x` receives security and correctness fixes for six months. The README names the maintainer before `0.2.0` is published. | [M11](#m11--pilot-validation-and-release-020), 1 December 2026 |
| OpenLineage community review | After the pilot validates, with its evidence of the facets in use, and no later than `0.2.0`. Replaced on 5 December 2026, as the last row records. | [M11](#m11--pilot-validation-and-release-020), 1 December 2026 |
| `0.2.0` before the pilot | The pilot owner's decisions haven't arrived, so `0.2.0` is published without pilot validation. The pilot gate is recorded as open: AC-23 and the pilot's targets are validated when the pilot runs, and the release notes say so. | [M11](#m11--pilot-validation-and-release-020), 3 December 2026 |
| The maintainer for `0.2.x` | Rotimi Ademola, named in the README. Security reports go through GitHub's private vulnerability reporting. | [M11](#m11--pilot-validation-and-release-020), 3 December 2026 |
| Pilot source, period, workload, retention and targets | Aegis Solutions Ltd, the pilot owner, agreed the M6 proposals unchanged: a source that emits column lineage, 28 days, 2,400 runs in the peak hour, a 2 MiB payload limit, 30-day raw and 395-day normalized retention, ingest within 1 s and reports within 2 s at p95, and catch-up within 60 s. | [M11](#m11--pilot-validation-and-release-020), 5 December 2026 |
| GLineage's facets and OpenLineage | The facets stay GLineage's own custom facets under the canonical host. GLineage joins the discussion of OpenLineage issue 5176 and asks about the OpenLineage facet registry now. It proposes the facets for promotion once the pilot and adopters show them in use, and no release waits for it. This replaces the community review decision of 1 December. | [M11](#m11--pilot-validation-and-release-020), 5 December 2026 |
| Closing Phase 2 without the pilot | Phase 2 closes on its engineering and its releases. The pilot, its interface feedback and AC-23 move into Phase 3, where the pilot runs on the newest release when its owner settles its open decisions. | [M11](#m11--pilot-validation-and-release-020), 20 December 2026 |

The product owner also confirmed the design choices in the [M7 plan](docs/m7-contract-registry-plan.md#design-choices), the [M8 plan](docs/m8-schema-drift-attributes-plan.md#design-choices), the [M9 plan](docs/m9-classification-adoption-plan.md#design-choices), the [M10 plan](docs/m10-browser-interface-plan.md#design-choices) and the [M11 plan](docs/m11-pilot-validation-release-plan.md#design-choices).

## Decisions needed

None. On 20 December 2026 the pilot owner's four open decisions moved into Phase 3 with the pilot: its host, its page-load and rebuild targets, the names of the producer and the monitor, and the interface feedback sessions. The [Phase 3 plan](GLineage%20Phase%203%20Plan.md#the-pilot-in-phase-3) lists them.

## Risks

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Pilot emitters rarely send column lineage | Attribute checks stay *unknown* on most edges | Choose the pilot source for column evidence. Report the share of edges where each check could be evaluated, as coverage is reported now. |
| ODCS changes during the phase | Adapter rework | Pin the supported version and record the adapter version on every result. |
| Contract documents contain sensitive terms | Wider exposure through reader access | Store documents under operator-only reads until fine-grained read controls arrive in Phase 5. Expose only parsed schema and classification to readers. |
| Contract checks drift toward contract testing | Scope creep into a non-goal | Compare only observed schema and attributes with the contract. Data quality and contract tests stay in other tools. |
| The interface grows into a catalogue | GLineage is seen as another catalogue, the risk the concept definition names | Hold the screen list above. Send search and asset documentation to catalogues through export in Phase 4. |
| The interface computes results differently from the API | Two answers to one question | Render only API documents. Contract tests compare the browser's figures with the API for the same report ID. |
| A second toolchain in a Python project | Slower builds and a wider maintenance surface | Pin the toolchain, build static files in CI, and generate API types from the OpenAPI contract. |
| Browser sign-in weakens security | Token theft through cross-site scripting or storage | PKCE, a single origin, a Content Security Policy, short-lived tokens held in memory, and no tokens in URLs. |
| Large graphs render slowly or unreadably | Poor first impression | Default to one environment, offer neighbourhood views and paging, and include graph load times in the pilot targets. |
| The pilot slips | Phase 2 cannot close | M7–M10 proceed on conformance fixtures and the reference workload. Release `0.2.0` waits for M11. |

## After Phase 2

**Replaced, 20 December 2026.** The product owner confirmed the [Phase 3 plan's](GLineage%20Phase%203%20Plan.md#after-phase-3) new order, so the order below no longer holds. Phase 3 brings forward the consumer register, impact analysis and policy checks from Phase 4, and file-based agreement import from Phase 6. The transfer-gateway harvester moves to Phase 4. The rest of this section is the order as Phase 2 left it.

The specification orders the remaining work. Phase 2 has brought forward the foundation for Phase 4's views and the browser part of Phase 5's sign-in. The pilot should confirm the order before each later phase starts, especially whether agreement import (Phase 6) should come sooner. The concept definition names unregistered agreements and uninstrumented pipelines as the main adoption risks.

```mermaid
flowchart LR
  P2["Phase 2<br/>Pilot, contract-aware<br/>reconciliation, browser interface"] --> P3["Phase 3<br/>Boundary and warehouse<br/>harvesters"]
  P3 --> P4["Phase 4<br/>Impact and consumer views,<br/>policy checks, catalogue export"]
  P4 --> P5["Phase 5<br/>Read controls, audit,<br/>history queries"]
  P5 --> P6["Phase 6<br/>Adapters, import<br/>connectors, scale-out"]
```

| Phase | Scope from the specification | Entry condition |
| --- | --- | --- |
| 3 · Boundary and warehouse harvesters | A transfer-gateway harvester and an external transfer register, then a warehouse harvester. The same ingest records on-demand and summarized application observations. The external transfer register appears in the browser interface. | Release `0.2.0`. A pilot boundary interface with a readable transfer log. |
| 4 · Impact and consumer views, policy checks and catalogue export | Impact analysis and the consumer register, built on the Phase 2 interface. Policy checks for CI and schedules, and catalogue export of runtime observations. An optional declared-lineage export, off by default. | Interface feedback from the pilot. Classification from Phase 2, which policy checks such as "no personal data through an outbound boundary" depend on. |
| 5 · Read controls, audit and history | Fine-grained read controls, read auditing and tamper-evident log verification, extending Phase 2's sign-in. Historical queries by event time and knowledge time. Endpoint merges and decommissioning, which close active agreements. | A deployment with more than one reader community. |
| 6 · Adapters, import connectors and scale-out | Custom contract adapters, and agreement import from Data Usage Agreement Specification documents and Open Data Product Standard input ports. Scaling from PostgreSQL replicas to partitioned storage, queue-based ingest and an optional graph backend. | The adapter interface from Phase 2. A workload that exceeds the measured single-database limits. |

The concept definition leaves one question for Phase 6: whether the Data Usage Agreement Specification becomes GLineage's file format or stays an import format beside its own.
