# GLineage — Concept Definition

Nov 22, 2026 · @Rotimi Ademola

## Summary

GLineage is an open-source lineage graph datastore that records, for one enterprise, which endpoint consumes which data from which other endpoint, and under which agreement. It then compares what the agreements declare with what OpenLineage events observe, and reports the difference.

It extends OpenLineage and does not replace it. GLineage events are valid OpenLineage events with a small set of custom facets, so existing emitters and backends keep working. The agreement on the edge and the declared-versus-observed comparison are the two things it adds.

### Decisions taken

| Decision | Outcome | Consequence |
| --- | --- | --- |
| Audience | Enterprises of any size, small to large | One codebase that runs as a single container or as a scaled-out service |
| Scope | Inside one enterprise | No federation between organisations; external transfers are recorded at the boundary interface that sends or receives the data |
| Specification | Extend OpenLineage with custom facets | No new event format; GLineage defines facets and a server that understands them |
| Facet placement | Edge-level facets sit in `inputFacets` and `outputFacets` | They describe the dataset as used by one job, not the dataset itself |
| Contract formats | ODCS, or any custom contract the organisation uses | The agreement refers to a contract by type, identifier and version; depth of checking depends on an adapter |
| Name | GLineage | Facet prefix `glineage`; no existing tool or package of that name was found |
| Licence | Apache 2.0 | Permissive, with a patent grant |
| Commercial model | Fully open source | No paid tier; enterprise features sit in the open codebase |

## The gap

No single record answers three questions together: who consumes this data, under what terms, and is that what happens in practice. Lineage tools answer part of the first. Contract tools answer part of the second. Almost nothing answers the third.

- **Lineage is job-centric.** OpenLineage and the backends built on it describe runs, jobs and datasets. They show what ran and what it touched, not who is entitled to the data or why.
- **Contracts rarely name consumers.** A data contract is written by a producer for many consumers. DataHub describes its contracts as [producer-oriented, one per physical asset](https://docs.datahub.com/docs/generated/metamodel/entities/datacontract-datahub). The Bitol lineage proposal for ODCS lists downstream references only as a [non-preferred alternative](https://github.com/bitol-io/tsc/blob/main/rfcs/0011-lineage.md), noting that producers are unlikely to know all future consumers.
- **Consumer-side declarations exist, but only for data products.** In the Open Data Product Standard, an [input port cites the contract it consumes](https://bitol-io.github.io/open-data-product-standard/v1.0.0). That covers a data product consuming another. It does not cover an application, a report or a transfer to a third party, and nothing checks it against what flows.
- **The consumer-specific agreement lives elsewhere, if anywhere.** It sits in a marketplace access request, a ticket or a legal document. Collibra draws the same line between a [data sharing agreement and a data contract](https://www.collibra.com/blog/data-sharing-agreements-vs-data-contracts-two-different-promises-around-data).
- **Sharing outside pipelines is invisible.** API consumption, ad hoc extracts and file transfers to third parties rarely emit lineage at all.

GLineage makes the edge between provider and consumer the primary object, stores the agreement on it, and checks it against observed flows.

## Landscape and positioning

Several tools hold one or two of the three parts: lineage, contracts and consumer agreements. Comparing granted access with actual access is an established category. Comparing per-consumer agreements with observed lineage, at dataset and contract level, was not found in the documentation reviewed, and that is where GLineage is placed. The review rests on public documentation as at November 2026 and is not exhaustive.

| Tool | Kind | What it covers | Where GLineage differs |
| --- | --- | --- | --- |
| [OpenLineage](https://openlineage.io/) and [Marquez](https://github.com/MarquezProject/marquez) | Open standard and its reference backend | Runs, jobs and datasets; a job-to-dataset graph with run history | Adds endpoints, agreements and the declared state |
| [Entropy Data](https://www.entropy-data.com/), formerly Data Mesh Manager | Vendor marketplace for data products | ODCS contracts, data usage agreements with a request and approval workflow, and a lineage graph from ingested OpenLineage events | The closest neighbour. It is a marketplace organised around data products and output ports; GLineage is an evidence store for any endpoint, with no workflow |
| [Data Usage Agreement Specification](https://github.com/datamesh-architecture/datausageagreement-specification) | Open specification, MIT, version 0.0.1 | A one-to-one agreement between provider and consumer, with purpose, status, dates and an optional contract | A document format with no events or graph. GLineage can import it |
| [Open Data Product Standard](https://bitol-io.github.io/open-data-product-standard/v1.0.0) | Open standard from Bitol | A data product's input ports, each citing the contract it consumes | Declares consumption for data products only, as a document. GLineage can read it as a source of agreements |
| [Amazon SageMaker Catalog](https://docs.aws.amazon.com/sagemaker-unified-studio/latest/userguide/datazone-data-lineage.html), built on DataZone | Cloud service | Subscription requests with a business justification, and OpenLineage-compatible lineage that includes subscribers of catalogued assets | Tied to one cloud and to assets published in its catalogue |
| [Microsoft Purview Unified Catalog](https://learn.microsoft.com/en-us/purview/unified-catalog-access-policies) | Cloud service | Access requests on data products, with permitted usage purposes and approval workflows | Its documentation states that attestations are not enforced in the product |
| [Snowflake external lineage](https://docs.snowflake.com/release-notes/2026/other/2026-09-03-external-lineage-ga) | Platform feature | Accepts OpenLineage events at a REST endpoint and merges them into native lineage | Lineage only, viewed from one platform. Observations sent to GLineage can also be sent to it |
| [DataHub](https://docs.datahub.com/docs/generated/metamodel/entities/datacontract-datahub) and [OpenMetadata](https://docs.open-metadata.org/v2.0.x/how-to-guides/data-contracts/odcs.md) | Open-source catalogues | Lineage, including OpenLineage ingestion, and contracts attached to an asset. OpenMetadata imports ODCS but does not keep the original file | Contracts are promises about an asset, not agreements with a named consumer |
| [Egeria](https://openlineage.io/blog/openlineage-egeria) | Open-source metadata framework | Captures OpenLineage events, correlates them with other metadata, and can check that processes run as often as expected | A broad metadata exchange framework. Its agreement and subscription types were not reviewed in depth and should be before the specification is frozen |
| [Gable](https://www.gable.ai/) | Vendor platform | Lineage from static analysis of source code, and contract checks in CI | Works from code before deployment. GLineage works from registered agreements and run-time events |
| [Eclipse Dataspace Components](https://eclipse-edc.github.io/documentation/for-adopters/control-plane/) | Open-source framework | Contract agreements negotiated between organisations before any transfer, expressed as usage policies | Built for sharing between organisations and for enforcement. GLineage can cite such an agreement at a boundary endpoint |
| Access governance and data security posture tools | Vendor category | Compare the access that was granted with the access that was used, at account and object level | The same reconciliation idea, applied to permissions. GLineage applies it to agreements, purposes and contract versions, across systems |

Not yet reviewed: Unity Catalog, Atlan, Collibra's marketplace features, Apache Atlas, dbt exposures and model access, and the ODRL and DPV vocabularies for purpose. Each should be checked before the positioning is published.

### What makes GLineage different

1. **The agreement sits on the edge, per consumer.** A contract says what a provider promises to everyone. An agreement says that this consumer takes this data for this purpose. GLineage stores the second and points to the first.
2. **Reconciliation is the product.** The headline output is the list of undeclared flows, dormant agreements, expired agreements still in use, and drift, each qualified by how much could be observed.
3. **Plain OpenLineage on the wire.** Any OpenLineage emitter can write observations to it, and the same observations can go to a catalogue or warehouse that accepts OpenLineage.
4. **Neutral on contract format.** ODCS is supported in depth; any other format is supported by reference, and in depth through an adapter.
5. **Any endpoint, not only data products.** Applications, APIs, reports, models and boundary gateways are all nodes. No marketplace or catalogue has to exist first.
6. **Narrow by design.** It records and reports. It does not grant access, run approvals or host a catalogue, so it can sit beside whichever tools already do.

The exposure is plain: a marketplace or cloud catalogue could add reconciliation to what it already holds. GLineage's defence is that it is open, tied to no platform, and defined by a published specification that others can implement.

## Scope and non-goals

GLineage covers one enterprise: its internal endpoints, and the boundary interfaces through which data enters or leaves. It is a system of record and a reporting engine, and deliberately nothing more.

It is not:

- **A catalogue.** It holds no glossary, search or asset documentation. It feeds catalogues.
- **A contract authoring or testing tool.** Contracts are written and tested elsewhere; GLineage refers to them.
- **An access-control system.** It never grants or revokes access. It reports where flows and agreements disagree.
- **A marketplace or approval workflow.** Agreements are approved wherever the organisation approves them, then registered or imported.
- **A federation between organisations.** A counterparty appears as an attribute of a boundary endpoint, not as a participant.
- **A data quality tool.** It reuses quality results that arrive in standard facets; it runs no checks on data.

## Core model

The model has five concepts. Endpoints and edges form the graph, agreements declare it, observations evidence it, and parties are accountable for it.

| Concept | Definition | Contents |
| --- | --- | --- |
| Endpoint | A system that provides or consumes data | Type (application, data store, API, report, model, agent, boundary interface), owning party, environment |
| Edge | A directed share of one dataset from a provider endpoint to a consumer endpoint | The dataset and its classification; the agreement that covers it; its observations; whether it was observed directly or inferred |
| Agreement | A one-to-one record that a consumer may take stated data from a provider for a stated purpose | Provider, consumer, datasets, purpose, expected cadence and volume, contract references, validity dates, status |
| Observation | Evidence that a share happened | Time, run, schema seen, volume, agreement claimed |
| Party | The team or role accountable for an endpoint | Identified by role or team, not by a named person |

### Identity

A graph is only as good as its ability to recognise the same thing twice. Three rules keep identity stable.

- **Endpoints are registered at the level of ownership, not of platform.** Each has a stable identifier, such as `app://billing/invoice-service`. Registry rules match on dataset namespace and name pattern, and on job namespace and name pattern. A warehouse account is therefore many endpoints, one per owned database, schema or prefix, and never a single node.
- **Unknown names are kept, not dropped.** A name that matches no rule creates an unregistered endpoint, which is itself a finding to resolve.
- **An edge is keyed by provider endpoint, consumer endpoint and dataset.** Datasets keep their OpenLineage namespace and name, following OpenLineage naming conventions.
- **Renames and merges are recorded.** A renamed dataset or a merged endpoint keeps an alias to its former identity, so history stays joined.

Data stores are endpoints in their own right. When application A writes to a store and application B reads from it, the graph holds two edges: A to the store, and the store to B. The agreement that matters is between the store's owning party and B. The path from A to B is found by traversing the graph, not stored as an edge.

### Boundary endpoints

Data that enters or leaves the enterprise is recorded at the interface that receives or sends it: a file transfer gateway, an API gateway, an outbound share or an inbound landing zone. That interface is a boundary endpoint.

- An external transfer is an ordinary edge between an internal endpoint and a boundary endpoint.
- The boundary endpoint carries a direction, inbound or outbound, and the counterparty's name and type.
- The counterparty is an attribute. GLineage records nothing about what happens beyond the boundary.
- The agreement on that edge can cite an external document, such as a legal data sharing agreement, as a custom contract.

This gives a register of every external transfer and its authority, without any federation between organisations.

## OpenLineage extension

GLineage adds no new event format. It maps its model onto OpenLineage's runs, jobs and datasets, and carries the extra meaning in three custom facets under the `glineage` prefix. Every facet is optional: an unmodified emitter still produces a usable graph.

### How the model maps

| GLineage concept | OpenLineage carrier | Rule |
| --- | --- | --- |
| Endpoint that runs code (application, API, model, agent) | Job namespace and name | Resolved to an endpoint by registry rules, or stated in a `glineage_endpoint` job facet |
| Endpoint that holds data (data store, boundary interface) | Dataset namespace and name | Resolved by registry rules, or stated in a `glineage_endpoint` dataset facet |
| Edge | A dataset listed as an input or output of a job | Input: the dataset's endpoint provides to the job's endpoint. Output: the job's endpoint provides to the dataset's endpoint |
| Observation | `RunEvent` | Emitted by pipelines, applications and harvesters |
| Agreement | None. It is a registry record, not an event | Registered through the API or a file. An export as static events is optional and off by default |

Two derivation rules prevent a misleading graph:

- **Same endpoint, no edge.** A job reading or writing a dataset that resolves to its own endpoint is internal and creates no edge.
- **Transit endpoints are joined through.** An integration platform that only moves data is marked as transit. The server pairs its inputs with its outputs and records an edge from the input's endpoint to the output's endpoint. The edge is keyed by the input dataset, and the output dataset is recorded as its delivered form. Chains of transit endpoints are joined until a non-transit endpoint is reached.
- **Pairing is evidenced or marked as inferred.** Where the run carries the standard `columnLineage` facet, inputs are paired with the outputs they feed. Where it does not, every input is paired with every output and the resulting edges are marked inferred. Inferred edges are reported separately and never raise an undeclared finding on their own.
- **Only successful movement counts.** A `COMPLETE` event creates an observation. For streaming and long-running jobs, each `RUNNING` event does. `START` alone creates none, and `FAIL` and `ABORT` are kept as attempts, not as shares.

### Facet set, version 0

| Key | Attaches to | Carries |
| --- | --- | --- |
| `glineage_endpoint` | Job, dataset | Endpoint identifier, type and environment; for a boundary endpoint, direction and counterparty. The owning party comes from the standard `ownership` facet where present |
| `glineage_agreement` | `inputFacets`, `outputFacets` | The agreement the emitter claims to act under, and the contract type, identifier and version it used |
| `glineage_share` | `inputFacets`, `outputFacets` | Purpose and mechanism; the counterpart endpoint where it cannot be derived; the period covered when consumption is summarised |

Three keys give six facet classes, one for each entity a key attaches to.

The agreement and share facets sit in `inputFacets` and `outputFacets` because they describe the dataset as used by one job. The [OpenLineage 2-0-2 schema](https://openlineage.io/spec/2-0-2/OpenLineage.json) types the inputs and outputs of both `RunEvent` and `JobEvent` as input and output datasets, so these facets are valid on run events and on static events.

### Rules the facets follow

- Each facet includes `_producer` and `_schemaURL`. The schema address points to one immutable version and ends in a JSON pointer to the facet definition. Each schema is published at a public address. ([Custom facets](https://openlineage.io/docs/spec/facets/custom-facets))
- Class names follow `{Prefix}{Name}{Entity}Facet` and keys follow `{prefix}_{name}`. ([Facets guide](https://openlineage.io/docs/guides/facets)) The guide pairs `BigQueryStatisticsJobFacet` with `bigQuery_statistics`, so the key prefix `glineage` pairs with the class prefix `Glineage`, as in `GlineageAgreementInputDatasetFacet`. The product name stays GLineage.
- Standard facets are reused wherever they exist: `schema`, `columnLineage`, `ownership`, `dataSource`, `dataQualityMetrics`, `dataQualityAssertions` and `outputStatistics`. GLineage defines only what is missing.
- Stable facets are proposed for promotion into the OpenLineage standard once a pilot and adopters show them in use. Until then they stay GLineage's own custom facets, which the specification allows without approval.

### Facets are claims, and claims are checked

An emitter that attaches an agreement facet is asserting that its flow is covered. The server checks that the agreement exists, is active, and covers this provider, consumer and dataset. A claim that fails is stored as a finding, not rejected.

An emitter that attaches nothing is still reconciled. The server matches the derived edge against the agreement registry by provider, consumer and dataset.

### Upstream developments to track

| Development | Status | Bearing on GLineage |
| --- | --- | --- |
| Static events, [`JobEvent` and `DatasetEvent`](https://openlineage.io/blog/1.0-release) | In the specification since 1.0 | A possible export form for declared flows. Not every backend accepts them: [Google's Data Lineage API](https://cloud.google.com/dataplex/docs/open-lineage) lists both as unsupported. A backend that does accept them may draw a declared flow as if it had run. Hence the export is optional, off by default and never forwarded automatically |
| [Lineage dataset facet](https://openlineage.io/docs/spec/facets/dataset-facets/lineage) | Standard facet on `DatasetEvent` | States which datasets and jobs a dataset derives from, with no run. The other candidate export form |
| [Proposal 5176](https://github.com/OpenLineage/OpenLineage/issues/5176): an `odcs` dataset facet | Opened 17 November 2026; still awaiting triage on 5 December 2026 | Would embed the whole ODCS contract in the event. Complementary: GLineage would read the contract from it, and an agreement is still needed to name the consumer. GLineage joins its discussion rather than proposing a contract facet of its own |
| [Bitol RFC 0011](https://github.com/bitol-io/tsc/blob/main/rfcs/0011-lineage.md): lineage in ODCS | No decision recorded | Would link a contract's output datasets to OpenLineage namespace and name, which is the join GLineage needs |

### Example event

Addresses under `example.org` are placeholders. The event is an observation: a billing job read a customer table and claims agreement `agr-0042`.

```json
{
  "eventType": "COMPLETE",
  "eventTime": "2026-11-22T09:00:00Z",
  "producer": "https://example.org/glineage/python/0.1.0",
  "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent",
  "run": { "runId": "01939f3e-6a1c-7c2e-9d1b-3f5a8e2b4c10" },
  "job": {
    "namespace": "app://billing",
    "name": "invoice-service.load-customers",
    "facets": {
      "glineage_endpoint": {
        "_producer": "https://example.org/glineage/python/0.1.0",
        "_schemaURL": "https://example.org/glineage/spec/facets/0-1-0/GlineageEndpointJobFacet.json#/$defs/GlineageEndpointJobFacet",
        "endpointId": "app://billing/invoice-service",
        "endpointType": "application",
        "environment": "production"
      }
    }
  },
  "inputs": [
    {
      "namespace": "snowflake://acme",
      "name": "CRM.PUBLIC.CUSTOMER",
      "inputFacets": {
        "glineage_agreement": {
          "_producer": "https://example.org/glineage/python/0.1.0",
          "_schemaURL": "https://example.org/glineage/spec/facets/0-1-0/GlineageAgreementInputDatasetFacet.json#/$defs/GlineageAgreementInputDatasetFacet",
          "agreementId": "agr-0042",
          "contract": {
            "type": "ODCS",
            "id": "crm-customer-contract",
            "version": "2.1.0"
          }
        },
        "glineage_share": {
          "_producer": "https://example.org/glineage/python/0.1.0",
          "_schemaURL": "https://example.org/glineage/spec/facets/0-1-0/GlineageShareInputDatasetFacet.json#/$defs/GlineageShareInputDatasetFacet",
          "purpose": "invoicing",
          "mechanism": "batch-extract"
        }
      }
    }
  ]
}
```

This is a valid OpenLineage run event, so an OpenLineage backend should accept it. The custom facets page describes such facets as payload carried as-is. Whether a given backend keeps or discards them is recorded in the compatibility matrix, not assumed.

## Agreements and contracts

A contract and an agreement are different records, and GLineage needs both. The contract is the provider's promise to every consumer. The agreement is one consumer's accepted use of that data.

|  | Contract | Agreement |
| --- | --- | --- |
| Written by | The provider | Provider and consumer together |
| Cardinality | One provider, many consumers | One provider, one consumer |
| States | Schema, quality, service levels, terms of use | Who, which datasets, what purpose, from when until when |
| Lives in | A repository or catalogue | The GLineage agreement registry |
| GLineage's role | Refers to it | System of record for it |

### The agreement registry

The registry is the normative home of agreements. They do not travel as lineage events.

An agreement holds an identifier, the provider and consumer endpoints, the datasets covered, the purpose, the expected cadence and volume of consumption, zero or more contract references, validity dates, a status, and the parties that proposed and approved it.

- **Dataset matching.** Datasets are listed by exact name or by name pattern, with an optional list of permitted attributes.
- **One agreement per edge.** At most one active agreement may cover a given provider, consumer and dataset. An overlapping registration is refused.
- **Who may register.** Either party may propose. Only a party authorised for the provider endpoint may activate, and the consumer's party is named and can dispute it.
- **Amendment.** A changed agreement is a new version that supersedes the old one; history is kept.

Its status moves from proposed to active, and from active to suspended, expired or terminated. Only an active agreement inside its validity dates makes an edge declared.

Agreements reach the registry in three ways:

- **Registered directly**, through the command-line tool in CI or the API.
- **Imported** from wherever approval happens: a marketplace, a catalogue's access requests or a ticketing system.
- **Loaded from files**, including documents in the Data Usage Agreement Specification format.

GLineage does not approve anything. It records the outcome of an approval made elsewhere. An Open Data Product Standard file can also seed proposed agreements, one for each input port that cites a contract.

### Contract formats

An agreement refers to a contract by type, identifier, version, location and digest. The type is `ODCS` or any name the organisation uses for its own format. How much GLineage can check depends on whether it can read the contract.

| Support level | What is needed | What can be checked |
| --- | --- | --- |
| By reference | Type, identifier and version only | Every finding that rests on the agreement alone: undeclared, expired, dormant, cadence and volume drift, and version lag |
| By adapter | An adapter that reads the format and returns schema and classification | All of the above, plus schema drift and attributes read outside those permitted |

The ODCS adapter ships with the server. A custom format needs a small adapter that returns the schema and the classification. An external legal document, such as a data sharing agreement with a third party, is supported by reference.

An agreement can pin one contract version or accept a range. When a provider publishes a new version, the registry shows which consumers remain on the old one.

## Declared versus observed

Every edge has two states, and the difference between them is the product's main output.

- **Declared:** one active agreement, inside its validity dates, covers this provider, consumer and dataset.
- **Observed:** at least one observation of this edge falls inside the reporting window. The window defaults to the agreement's expected cadence plus a tolerance, and is configurable.

| Order | Finding | Declared | Observed | Meaning |
| --- | --- | --- | --- | --- |
| 1 | Claim mismatch | Any | Yes | An event claims an agreement that does not exist, is not active or does not cover it |
| 2 | Expired but flowing | Lapsed | Yes | The agreement ended or was suspended and the flow continued |
| 3 | Undeclared flow | No, or only proposed | Yes | Data moves with no active agreement behind it |
| 4 | Out-of-scope attributes | Yes | Yes, beyond the permitted attributes | Needs column-level evidence on the observation |
| 5 | Drift | Yes | Yes, but different | Schema, cadence or volume departs from what was agreed |
| 6 | Version lag | Yes, pinned to a superseded contract version | Either | Read from the registry, not from what an emitter claims |
| 7 | Dormant agreement | Yes | No, and the edge is observable | An agreement nobody exercises |
| 8 | Unverified agreement | Yes | No, and the edge is not observable | Nothing can be said either way |
| 9 | Governed flow | Yes | Yes, and matching | Data moves as agreed |

Each edge shows one primary finding, the first that applies in this order, with any others listed beneath it. Purpose is recorded and reported. It cannot be observed, so no finding claims to verify it.

### Coverage comes first

Absence of an observation is evidence only where observation was possible. Each endpoint therefore carries an observability level, and an edge is observable when at least one of its two endpoints is instrumented or harvested for that dataset and has been heard from recently.

| Level | Meaning | Effect on findings |
| --- | --- | --- |
| Instrumented | The endpoint's jobs emit OpenLineage events, and something has arrived within its heartbeat interval | Dormant and undeclared findings are reliable |
| Harvested | Flows are read from platform metadata on a schedule | Reliable to the granularity and delay of the source |
| Silent | An instrumented endpoint from which nothing has arrived within its heartbeat interval | Treated as unobserved until it is heard from again |
| Unobserved | Nothing reports on this endpoint | Agreements show as unverified, never as dormant |

Every report states the share of endpoints and edges at each level beside its findings. A clean report over low coverage is labelled as such.

### Drift rules

Schema drift needs a contract that an adapter can read. Cadence and volume drift need only the agreement.

- **Schema:** the observed `schema` facet against the contract's schema. A missing or retyped attribute is a breach; an added attribute is a warning.
- **Cadence:** gaps between observations against the cadence the agreement expects. The contract's refresh frequency describes the provider, not the consumer, and is not used here.
- **Volume:** row or byte counts, where the observation carries statistics, against the range the agreement states.

Tolerances are set per agreement, with organisation-wide defaults.

### Time

The graph keeps two times for every record: when the event happened, taken from the event, and when GLineage learned of it. It can therefore answer both "what was flowing on 30 June?" and "what did we know on 30 June?". Corrections are appended as new records and never overwrite old ones.

## Write paths

There are five ways into GLineage. Four produce observations, which arrive at one ingest endpoint as OpenLineage events. The fifth produces agreements, which go to the registry API.

| Path                   | Produces     | Who uses it                    | How it works                                                                                                                                                                       |
| ---------------------- | ------------ | ------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Pipeline emitters      | Observations | Data engineers                 | Existing OpenLineage integrations emit run events unchanged; a helper adds GLineage facets where wanted                                                                            |
| On-demand API          | Observations | Application and API teams      | A call records consumption that never passes through a pipeline. High-frequency consumption is summarised as one observation per consumer, dataset and period, not one per request |
| Boundary transfers     | Observations | Integration and security teams | The transfer job emits an event, or a harvester reads the gateway's transfer log                                                                                                   |
| Harvesters             | Observations | Platform teams                 | Scheduled readers turn platform metadata, such as share definitions and access history, into events                                                                                |
| Agreement registration | Agreements   | Data owners and stewards       | Command-line step in CI, API call, file load or import from the system where approval happens                                                                                      |

Adoption can start with no change to any pipeline. An organisation already emitting OpenLineage adds GLineage as a second destination and sees its endpoint graph. Registering agreements then turns that graph into findings.

## Trust, security and operations

A record used as audit evidence has to resist false, malformed and missing input, and the graph itself is sensitive: it shows who holds which data.

| Concern | Design |
| --- | --- |
| Who may write | Producers authenticate with tokens from the organisation's identity provider. The endpoint registry binds each credential to the endpoints it may speak for; an event about another endpoint is flagged |
| False claims | Agreement facets are checked against the registry. Only a party authorised for the provider endpoint can activate an agreement |
| Malformed events | Events and facets are validated against their schemas. Failures go to a quarantine queue with the reason, and are never dropped silently |
| Duplicates and late arrivals | Ingest is idempotent on run identifier, event type and event time. Late events are placed by event time, and affected findings are reissued |
| Emitter failure | Clients send asynchronously and fail open, so GLineage being down never stops a pipeline. A heartbeat marks an endpoint that has gone quiet as silent, so lost events lower coverage instead of producing dormant findings |
| Retention | The event log is kept for the audit retention period. After a configurable time, raw payloads may be reduced to the fields the graph uses |
| Findings over time | A finding is stored as issued, with the version of the rules that produced it. Rebuilding the graph adds findings and never rewrites issued ones |
| Who may read | Access is granted by party and domain. Purpose and counterparty fields can be restricted further. Reads of restricted fields are logged |
| Personal data | Parties are roles and teams. Named individuals are not required anywhere in the model |
| Environments | Every endpoint carries an environment, in one graph. Views filter by environment by default. An edge that crosses environments, such as production to test, is kept and can be targeted by policy checks |
| Tamper evidence | The event log is append-only, and each record carries a hash of its predecessor, so removal or alteration is detectable. Corrections are new records that point to what they supersede |
| Lifecycle | Endpoints can be renamed, merged and decommissioned. Decommissioning an endpoint closes its agreements. Aliases keep history joined |

## What users get

The graph answers questions that neither a lineage tool nor a contract repository answers alone.

- **Reconciliation report.** Undeclared flows, expired agreements still in use, dormant agreements and drift, each with its coverage level.
- **Consumer register.** For any dataset or data product, who consumes it, for what purpose and under which agreement.
- **External transfer register.** Every flow through a boundary endpoint, with direction, counterparty and authority.
- **Impact analysis.** Which consumers, under which contract versions, are affected if this attribute changes.
- **Contract coverage and adoption.** The share of observed flows with an agreement, and the consumers still on a superseded contract version, tracked over time.
- **Policy checks.** Rules evaluated in CI or on a schedule, for example "no personal data through an outbound boundary endpoint without an active agreement". A check can fail a build. GLineage itself never blocks a data flow.
- **Audit evidence.** A dated, queryable record of flows and their authority. It contributes to GDPR records of processing and to BCBS 239 lineage evidence; it does not satisfy either on its own.

## Architecture and deployment

An append-only event log is the source of truth, and the graph is a view built from it. That split keeps ingest simple and lets the graph be rebuilt when the derivation rules change.

&#91;embedded content: GLineage architecture · five writers, one server, five readers\]

Observations arrive as OpenLineage events at one endpoint, and agreements through the registry API. Both are logged. The server derives edges, checks claims and compares declared with observed; readers query the result. The catalogue export re-emits observations, so GLineage feeds existing catalogues instead of replacing them.

### Deployment profiles

One codebase serves all three sizes. Only the storage and ingest back ends change.

| Profile | Shape | Storage | Ingest |
| --- | --- | --- | --- |
| Small | Single container | Embedded or one PostgreSQL database | HTTP |
| Medium | Stateless replicas behind a load balancer | PostgreSQL with read replicas | HTTP |
| Large | Separate ingest, materialiser and query services, per domain if needed | Partitioned event store plus a dedicated graph back end | HTTP and a message queue |

PostgreSQL is the default because most enterprises already operate it. The graph back end sits behind an interface, so a native graph database can be added without changing the event model.

## Open-source model

The whole product is open source under Apache 2.0, with no proprietary edition. The facet specification is the lasting asset; the server is its reference implementation.

- **Two deliverables.** The `glineage` facet specification, versioned and published as JSON schemas, and the reference server with its SDK, command-line tool and UI.
- **Conformance suite.** A public set of test events and expected findings, so that another implementation, or a catalogue that reads the facets, can prove it interprets them the same way.
- **Compatibility matrix.** A maintained list of which OpenLineage backends accept GLineage events unchanged, and which accept static events.
- **Enterprise features in the open.** Single sign-on, role-based access, audit logging and high availability are part of the open codebase.
- **Governance.** Public repository, a written proposal process for facet changes, and semantic versioning of every facet.
- **Upstream once proven in use.** The facets stay GLineage's own, published and versioned under its schema host, until a pilot and adopters show them in use. Then stable facets are proposed to the OpenLineage project for promotion into the standard. Until then, GLineage takes part in related OpenLineage proposals and asks to list its facets in the OpenLineage facet registry.
- **Name.** No existing tool or package called GLineage was found. Package names, the repository organisation and a domain should be reserved before the first public commit.
- **Sustainability.** With no paid tier, the options are sponsorship, paid support and implementation services, or donation to a foundation once adoption justifies it.

## MVP and roadmap

The MVP proves one thing: a reconciliation report, with honest coverage, produced from standard OpenLineage events and a registry of agreements.

### MVP scope

1. **Specification draft.** Schemas for the three facet keys, the endpoint resolution rules and the edge derivation rules.
2. **Reference server.** Ingest endpoint, event log, endpoint and agreement registries, and graph, on PostgreSQL, with a query API and token authentication bound to endpoints.
3. **Python helper and command-line tool.** Add facets to emitted events; register endpoints and agreements; run the report.
4. **Reconciliation report.** Every finding that rests on the agreement alone, with coverage. Schema drift follows with the ODCS adapter.

### Acceptance criteria

- [ ] Unmodified events from Apache Airflow's OpenLineage provider produce an endpoint graph with no GLineage facet present.
- [ ] Registering an agreement from the command line turns the matching edge from undeclared to governed.
- [ ] An agreement past its end date, with observations continuing, is reported as expired but flowing.
- [ ] An agreement with no observations is reported as dormant on an instrumented endpoint and as unverified on an unobserved one.
- [ ] An event claiming an agreement that does not cover it produces a claim mismatch.
- [ ] A job reading a dataset in its own endpoint creates no edge, and a transit job without column lineage yields inferred edges.
- [ ] Replaying the same events changes nothing, and a malformed event lands in quarantine with a reason.
- [ ] An event from a credential not bound to its endpoint is flagged.
- [ ] The same run events are accepted unchanged by Marquez.
- [ ] The server starts as a single container with one command.

### After the MVP

1. ODCS adapter: schema drift and attributes read outside those permitted.
2. Boundary endpoints in practice: one transfer-gateway harvester and the external transfer register.
3. One warehouse harvester for shares and access history.
4. Graph UI for impact analysis and the consumer register.
5. Policy checks for CI and schedules.
6. Role-based read access, single sign-on and read audit logging.
7. Adapter kit for custom contract formats, and agreement import connectors.
8. As-at and as-known-at queries over the full history.
9. Scale-out profile with queue-based ingest.

## Risks and open questions

| Risk | Mitigation |
| --- | --- |
| A marketplace or cloud catalogue adds reconciliation | Stay open, platform-neutral and specification-led; interoperate with those tools by import and export |
| Teams will not instrument their pipelines | Accept unmodified OpenLineage events; harvest where nothing emits; make every facet optional |
| Nobody registers agreements, so everything is undeclared | Import from systems where approval already happens; rank undeclared flows by classification so the first list is short |
| False dormant findings from blind spots | Observability levels and coverage on every report |
| The same system appears under several names | Endpoint registry with resolution rules; unregistered endpoints surfaced as findings |
| Upstream changes overlap the facets | Track the `odcs` facet proposal and the lineage dataset facet; reuse standard facets as they land |
| Static events are not accepted by every backend | The registry is the authority; the compatibility matrix states what each backend accepts |
| Seen as another catalogue | Hold the non-goals; keep the UI narrow; export to catalogues |
| No revenue to fund maintenance | Decide the sustainability route before the first public release |

Open questions:

- [ ] If declared flows are exported, should they use `JobEvent`, the lineage dataset facet on `DatasetEvent`, or both?
- [ ] Should the Data Usage Agreement Specification be the file format for agreements, or only an import format beside a GLineage one?
- [ ] Where does classification come from: the contract, a catalogue, or a facet on the event?
- [ ] What are the default reporting window, heartbeat interval and drift tolerances?
- [ ] Do Egeria's agreement types, or any of the tools not yet reviewed, change the positioning?
- [ ] Which sustainability route is preferred?
- [x] When should the agreement facet be raised with the OpenLineage community: before the first release, or after it has users? After it has users. Decided on 5 December 2026: GLineage joins related proposals now, and proposes its facets for promotion once a pilot and adopters show them in use.

## Changes in this version

This version follows two critique passes against comparable specifications and tools: the author's own, then an independent adversarial review of the rewritten draft. The findings below drove the changes. No third pass was run, so the fixes from pass 2 have not themselves been independently reviewed.

| Finding | Pass | Severity | Resolution |
| --- | --- | --- | --- |
| A contract was treated as if it declared an edge, but a contract names no consumer | 1 | Critical | Agreement added as a separate, one-to-one record with its own registry |
| No competitive landscape, so the claim to be different was untested | 1 | Critical | Landscape section; positioning narrowed to reconciliation and the per-consumer agreement |
| Events were trusted: any emitter could claim any agreement | 1 | Critical | Facets treated as claims and checked; producers authenticated and bound to endpoints |
| Dormant findings would be wrong wherever nothing is observed | 1 | Critical | Observability levels, coverage on every report, and an unverified finding |
| Resolving endpoints by namespace alone would turn a whole warehouse into one node | 2 | Critical | Resolution by namespace and name pattern, at the level of ownership; data stores as endpoints |
| Transit joins and multi-input jobs would create false edges; event types were undefined | 2 | Critical | Join key defined; pairing evidenced by column lineage or marked inferred; rule for which events count |
| Agreements could not be carried by lineage events without loss | 2 | Critical | Registry made the normative home; static-event export optional and off by default |
| External transfers and counterparties were vague | 1 | Important | Boundary endpoints, with the counterparty as an attribute |
| Only ODCS was considered | 1 | Important | Contract reference by type; support by reference or by adapter |
| Drift compared a consumer's reads with the provider's refresh | 2 | Important | Expected cadence and volume moved onto the agreement |
| Findings had no precedence, and lost events could look like dormancy | 2 | Important | Ordered findings, heartbeat, silent level and per-edge observability |
| Uniqueness was overclaimed, one source was misreported, and the example broke the naming rule | 2 | Important | Claim restated and scoped; source corrected; class prefix and schema addresses fixed |
| Authentication was deferred past the MVP | 2 | Important | Token authentication bound to endpoints moved into the MVP |
| Regulatory benefits were overstated | 1 | Important | Reworded as contributing evidence |
| No non-goals, acceptance criteria or operational semantics | 1 | Important | Scope and non-goals, testable acceptance criteria, and the trust and operations section |
| Attestation between organisations assumed federation | 1 | Important | Removed; scope is one enterprise |

## Sources

- [OpenLineage: Custom Facets](https://openlineage.io/docs/spec/facets/custom-facets)
- [OpenLineage: Understanding and Using Facets](https://openlineage.io/docs/guides/facets)
- [OpenLineage specification 2-0-2, JSON schema](https://openlineage.io/spec/2-0-2/OpenLineage.json)
- [OpenLineage: Lineage Dataset Facet](https://openlineage.io/docs/spec/facets/dataset-facets/lineage)
- [OpenLineage 1.0 release](https://openlineage.io/blog/1.0-release)
- [OpenLineage issue 5176: ODCS dataset facet proposal](https://github.com/OpenLineage/OpenLineage/issues/5176)
- [OpenLineage and Egeria](https://openlineage.io/blog/openlineage-egeria)
- [Bitol RFC 0011: Lineage](https://github.com/bitol-io/tsc/blob/main/rfcs/0011-lineage.md)
- [Bitol Open Data Product Standard v1.0.0](https://bitol-io.github.io/open-data-product-standard/v1.0.0)
- [Data Usage Agreement Specification](https://github.com/datamesh-architecture/datausageagreement-specification)
- [Entropy Data](https://www.entropy-data.com/)
- [Amazon SageMaker Unified Studio: data lineage](https://docs.aws.amazon.com/sagemaker-unified-studio/latest/userguide/datazone-data-lineage.html)
- [Microsoft Purview: data product access policies](https://learn.microsoft.com/en-us/purview/unified-catalog-access-policies)
- [Snowflake: external lineage, general availability](https://docs.snowflake.com/release-notes/2026/other/2026-09-03-external-lineage-ga)
- [Google Cloud: integrate with OpenLineage](https://cloud.google.com/dataplex/docs/open-lineage)
- [DataHub: Data Contract entity](https://docs.datahub.com/docs/generated/metamodel/entities/datacontract-datahub)
- [OpenMetadata: ODCS import and export](https://docs.open-metadata.org/v2.0.x/how-to-guides/data-contracts/odcs.md)
- [Collibra: data sharing agreements vs data contracts](https://www.collibra.com/blog/data-sharing-agreements-vs-data-contracts-two-different-promises-around-data)
- [Eclipse Dataspace Components: control plane](https://eclipse-edc.github.io/documentation/for-adopters/control-plane/)
- [Gable](https://www.gable.ai/)
