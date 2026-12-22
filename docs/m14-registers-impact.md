# M14 registers and impact analysis · Who reads what, what a change would break, and what leaves the enterprise

From M14, GLineage answers three questions from the evidence it already holds:

- **Who reads this dataset, and on what terms?** The consumer register lists every edge for a dataset, an endpoint or a contract. Each row gives the edge's agreement, contract pins, movement, the attributes it reads, its classification and its coverage.
- **What would a change break?** Impact analysis takes a change to a dataset's attributes, or a move from one contract version to another. It says which consumers it affects, which it doesn't, and which can't be told, and why.
- **What crosses the boundary?** The external transfer register lists every flow into or out of the enterprise, with its counterparty, its authority and its latest finding.

The registers can be exported as CSV or JSON files, under a grant of their own. The [M14 plan](m14-registers-impact-plan.md) records the design and its decisions. The [M10 guide](m10-browser-interface.md) covers sign-in and the screens that read.

## Run the end-to-end check

The check needs what [the M10 check](m10-browser-interface.md#run-the-end-to-end-check) needs: Docker, Node 26.14.0 and the interface built. Start the disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
npm --prefix ui ci
npm --prefix ui run build
(cd ui && npx playwright install chromium)
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m14.py
```

Add `--pause` to wait for **Enter** before each scene when you show the check to someone. `GLINEAGE_TEST_IMAGE` runs it against an image, as for the M10 check. The registers run on a service of their own, seeded with a CRM customer table and its readers:

- billing, which reads `email` under an active agreement that pins the contract's version 2.1.0
- marketing, which reads `address.city` while its proposal awaits activation
- an SFTP gateway to a bank, which takes the table with no agreement and no column evidence
- an analytics store, which reads `customer_id` through two transit relays whose deliveries confirm the path
- an archive, which only inference reaches

Billing also reads a vendor's feed through a landing zone. The CRM registers version 2.1.0 of its contract, and a 2.2.0 that drops `email` and retypes `customer_id`. Six scenes follow.

1. **AC-33.** A reader opens **Datasets**, types the table's namespace and name, and reads the register. Each row equals the API's. The analytics store's row names the relays, and the archive is listed apart, as inferred. A reader sees no export buttons. A reviewer exports the register as CSV and as JSON, and each file equals the API's export. Billing's endpoint page shows what it provides and consumes, and the landing zone's page names its direction and counterparty.
2. **AC-34.** From the dataset page, **Check a change** for `email` finds billing affected, with its permission, and marketing unaffected. The gateway is *unknown*, because it has no column evidence. The contract's adoption view offers 2.1.0 to 2.2.0, whose impact view says the change drops `email` and retypes `customer_id`. Billing is affected by the drop, and its pin doesn't admit 2.2.0. The analytics store is affected by the retype, through the relays.
3. **AC-35.** **Transfers** lists the gateway first: outbound, to Acme Bank, with no agreement, and found undeclared in the issued report. The direction filter leaves the vendor's feed. The reviewer exports the register.
4. **The links.** The register pages open from a report's edge, an agreement's datasets and endpoints, a dataset's classification and the graph.
5. **The CLI.** `glineage consumers`, `impact` and `transfers` give the API's rows. `--export` writes the API's files, and a reader without the grant is refused.
6. **The contract.** Every API exchange the pages made matches OpenAPI.

Every browser test moves by keyboard alone, runs axe's WCAG 2.2 AA rules on each new screen and state, and fails on a breach of the Content Security Policy. AC-33's harvested warehouse consumer needs M16's harvester, and M16's check adds it.

## What every read shares

Each M14 read is taken at one checkpoint, which the response names, and at a time `at`, which defaults to now. Agreement status, contract pins, coverage and classification are as at `at`. Measures come from a period, `since` to `at`, which defaults to the seven days before `at`, the report lookback. The first and last movement come from all retained history before `at`.

Lists page at 100 items, and `count` gives them all. A cursor carries its page's `at`, `since` and subject, so the next page reads the same register, and a cursor for another query is refused with `invalid_cursor`. A subject that names nothing the graph or registry holds gets `404`, and a malformed or partial subject gets `422` with the path of what's missing. All three reads need `graph:read`.

## The consumer register

`GET /api/v1/consumers` takes one subject:

| Subject | Parameters | Answers |
| --- | --- | --- |
| A dataset | `namespace` and `name`, with an optional `providerId` | Who consumes this? |
| An endpoint | `endpointId`, with `role` set to `provider` or `consumer` | What do I provide, and to whom? What do I depend on? |
| A contract | `providerId`, `type` and `id` | Who reads the datasets this contract describes? |

Endpoints follow aliases. A contract describes a dataset when any registered version derives its OpenLineage identity, or when an activated agreement maps the contract's dataset to it.

Each row is one edge: a provider, a consumer and a dataset. The rows are the subject's confirmed edges, and the edges an agreement active at `at` names, as reports find their declared edges. Each row holds:

- **The edge**, with each endpoint's type, environment and party.
- **The agreement** that decides the edge at `at`: the revision active then, else the one that lapsed last, else the next scheduled. An edge with none lists the proposals that await activation.
- **Contract pins.** Each reference on that revision, with its status: `current`, `superseded`, `unregistered` or `range`. A reference to a contract with no registered versions, such as a data sharing agreement, is `by_reference`, with its location and digest.
- **Movement.** The first and last confirmed observation. For the period, the observations, the deliveries and the median gap between them, and the range of delivery measurements, each with the count it rests on, however few.
- **Attributes read.** Each attribute the period's column evidence shows, with its last read and its basis, column lineage or input schema. The row counts the observations with complete evidence, incomplete evidence, lineage that omits the dataset, and none.
- **Classification and coverage**, as a report row gives them for the same edge and time.
- **Evidence.** `confirmed` when the edge moved before `at`, and `declared` when only an active agreement names it. A row reached through transit names its transit endpoints.

Inferred edges come apart, under `inferred`, on the first page. Each has its observation count, last observation and reasons. They aren't consumers: inference says a hand-off could have reached them, not that it did.

## Impact analysis

`GET /api/v1/impact` takes a provider, `providerId`, and one change:

- **Attributes.** A dataset, by `namespace` and `name`, and up to 50 `attribute` names. Each named attribute counts as changed.
- **A contract change.** A contract, by `type` and `id`, with `fromVersion` and `toVersion`, both registered. For each contract dataset, it compares the two versions' parsed properties. Dropped properties and changed physical types break readers. Added properties, newly required ones and changed classifications are listed, but break no reader. Types compare as schema checks compare them, so `int4` and `integer` are the same.

The consumers are the provider's edges for the dataset, or for each dataset `fromVersion` describes, including those reached through confirmed transit. Each consumer is:

- **affected**, when column evidence in the period shows it read a changed attribute. Each affected attribute comes with its last read, and whether the agreement permits it: `permitted`, `not_permitted`, `unrestricted` when the agreement lists no attributes, or `no_agreement`.
- **unaffected**, when every observation in the period has column evidence that can show every attribute read, and none shows a changed one.
- **unknown** otherwise, with its reason: `no_observations`, `no_column_evidence`, `lineage_omits_dataset`, `lineage_incomplete`, or, for a contract change, `unmatched_names`, a name read that matches no property of `fromVersion`.

Names compare in both directions. A consumer that reads `address` reads `address.city`, and one that reads `address.city` is affected when `address` is dropped. A contract property's path is its names joined with `.`, leaving out the `[]` of array items.

For a contract change, each consumer also says whether its pins admit `toVersion`: `pinned`, `in_range`, `not_admitted`, or `no_pin`. Inferred consumers are listed apart, each *unknown*. Counts of affected, unaffected, unknown and inferred consumers head the response, and consumers are listed affected first.

Impact follows the dataset, not a consumer's own outputs. To see who a dropped attribute reaches beyond billing, open the impact on the dataset billing writes.

**Registering a version to check it.** A provider can register `toVersion` before releasing it, and see who it would break. Registering it changes no finding for a literal pin, and a range pin conforms while the data matches any covered version. It can change the dataset's classification, because classification reads the newest version that describes a dataset.

## The external transfer register

`GET /api/v1/transfers` lists every confirmed edge whose provider or consumer is a boundary endpoint, across environments. `direction` takes `inbound` or `outbound`. A boundary endpoint is registered with its direction and counterparty:

```json
{"endpointId": "boundary://acme-sftp", "endpointType": "boundary", "environment": "production",
 "partyId": "platform-team", "direction": "outbound", "counterparty": {"name": "Acme Bank", "type": "bank"}}
```

Each row gives the direction, the counterparty, the boundary endpoint and the internal endpoint on the other side, the dataset and its classification, and its movement. Its authority is the agreement that decides the edge at `at`, with each contract reference it cites. A legal document, such as a data sharing agreement, is a contract reference with no registered versions, so the register shows it cited by reference, with its location and digest. The finding is the primary finding from the newest issued report that holds the edge, with that report's ID and end. An edge in no issued report says so.

Outbound rows come first, then the most sensitive classification, then those with no active agreement, then the most recent movement. So an outbound flow of the most sensitive data with no agreement heads the list.

## Exports

`GET /api/v1/exports/consumers` takes the consumer register's subject and period, and `GET /api/v1/exports/transfers` the transfer register's direction and period. Each takes `format`, `csv` or `json`, and needs `register:export`.

- **Whole, up to 10,000 rows.** An export holds the whole register, read at one checkpoint, inferred edges included. A larger one is refused with `export_too_large`: export a narrower subject, or a direction.
- **Stamped.** The JSON file is the register's document, unpaged, with `register`, `serviceVersion` and `exportedAt`. Each CSV row carries the checkpoint, `at` and `since` beside its fields, so the stamp survives any tool that reads the file. The consumer register's CSV lists its inferred edges after its rows, with evidence `inferred`. Lists in a cell are joined with a semicolon and a space.
- **Safe to open.** Registry and event text can start with `=`, `+`, `-` or `@`, which a spreadsheet would run as a formula. A CSV cell that starts with one, or with a tab or a carriage return, is prefixed with `'`. The JSON file holds the text unchanged.
- **Named.** The file is named for the register, its subject and its checkpoint, such as `glineage-consumers-dataset_postgres_crm-db_5432_crm.public.customer-checkpoint-42.csv`.

**What the grant controls.** `register:export` controls who takes a copy of a register as a file. It can't stop a reader with `graph:read` from paging through the same rows in the API. Read controls by dataset come in Phase 5. An export records nothing in the ledger.

## In the browser

| Page | What it shows | Reached from |
| --- | --- | --- |
| **Datasets** | A form for a dataset's namespace and name. The dataset page shows its providers, their classification, the contracts that describe it, and its consumer register, with **Check a change**. | The navigation, a report's edge, an agreement's datasets, a classification page, and each register row's dataset |
| Endpoint | The endpoint's type, environment and party, and a boundary endpoint's direction and counterparty. Then two registers, **Provides** and **Consumes**. | Any register row, a report's edge, an agreement's endpoints, and the graph once it is centred on an endpoint |
| Impact of a change | The change, the counts, and each consumer's status and reason, agreement and pin | **Check a change** on a dataset page, and the contract adoption view, which offers each registered version against the newest |
| **Transfers** | The transfer register, with a direction filter | The navigation |

Each page needs `graph:read`, and takes the time and period as `at` and `since`. **Export CSV** and **Export JSON** appear only with `register:export`. Each fetches the whole register with the session's token, then offers the file to save.

## From the CLI

```sh
glineage consumers --namespace postgres://crm-db:5432 --name crm.public.customer
glineage consumers --endpoint app://billing --role consumer
glineage consumers --provider store://crm --type ODCS --id crm-customer
glineage impact --provider store://crm --namespace postgres://crm-db:5432 --name crm.public.customer --attribute email
glineage impact --provider store://crm --type ODCS --id crm-customer --from 2.1.0 --to 2.2.0
glineage transfers --direction outbound
glineage consumers --namespace postgres://crm-db:5432 --name crm.public.customer --export csv --output customers.csv
```

Each takes `--at`, `--since`, `--min-checkpoint` and `--cursor`, and `--json` prints the API's document. On `consumers` and `transfers`, `--export csv` or `--export json` writes the whole register to `--output`, or to standard output without it, and needs `register:export`. An export holds every row, so it takes no `--cursor`.

`glineage graph edges` and `graph observations` gain filters, which combine with the environment and each other: `--provider`, `--consumer`, `--namespace` with `--name`, and `--contract-provider` with `--contract-type` and `--contract-id`. The API takes them as `providerId`, `consumerId`, `namespace`, `name`, `contractProviderId`, `contractType` and `contractId`.

## Upgrade

M14 adds migration `0014`, three indexes on `graph_observation`, by provider, consumer and dataset, each with strength and edge. Creating them needs no rebuild. It keeps rule version `phase2-draft-2`, so reports issued before the upgrade don't change.

`register:export` joins the permissions. Grant it to the people who may take registers as files: the pilot's auth example names a register reviewer for it. The quickstart gains a `reviewer`, with `graph:read` and `register:export`. The quickstart keeps the credentials it made when it first started. To get the new role, remove the sample's data, as [Part 1 of the getting-started guide](getting-started.md#stop-restart-or-remove-the-sample) describes, and start it again.

## Timings

`tools/long_ledger.py --hours 672 --skip-catch-up --reads 5 --browser 20 --registers 20` builds the pilot profile's 28 days. With `--registers`, it does the following:

1. It registers two versions of a contract for the busiest edge's dataset, and cites the contract in that edge's agreement.
2. It adds two boundary endpoints, and sends an hour of flows through them.
3. It times 20 of each register read, impact analysis and export through the API.

It holds each to the profile's report budget of 2,000 ms at p95, and exits 1 if one misses it. With `--browser`, it also times 20 opens of each new page. The pilot owner hasn't added the proposed page targets to the profile: 2 s at p95, or 4 s on a first open. So the tool doesn't check them, and the tables below compare them by hand.

On 22 December 2026, on 356,175 ledger entries, the reads took:

| Read | Rows | p50 | p95 |
| --- | ---: | ---: | ---: |
| Who reads the busiest edge's dataset | 2 | 25 ms | 47 ms |
| What the busiest provider provides | 61 | 855 ms | 904 ms |
| What the busiest consumer consumes | 61 | 950 ms | 1,014 ms |
| The impact of a contract change | 2 | 18 ms | 38 ms |
| The impact of an attribute change | 2 | 15 ms | 17 ms |
| The transfer register | 2 | 20 ms | 20 ms |
| The dataset's register as CSV | 2 | 28 ms | 50 ms |
| The transfer register as JSON | 2 | 20 ms | 21 ms |
| The provider's register as CSV | 61 | 957 ms | 1,077 ms |
| The consumer's register as JSON | 61 | 924 ms | 991 ms |

The two largest exports were timed on a second 28-day ledger of the same profile. There, the registers they export took 1,022 ms and 1,053 ms at p95. A register reads the period's observations of each of its edges, so the busiest endpoints, with 61 edges each, give the slowest reads. Their busiest edge moved 2,688 times in the 28 days. Every read meets the report budget.

The new pages took:

| Page | p95 | First open |
| --- | ---: | ---: |
| A dataset page | 56 ms | 40 ms |
| The busiest consumer's endpoint page, until both its registers show | 981 ms | 985 ms |
| The impact of a contract change | 38 ms | 25 ms |
| External transfers | 24 ms | 37 ms |

Loading the interface took 76 to 87 ms before each first open. Every page meets the proposed targets. An endpoint page takes about as long as its larger register's read. The report, edge detail and graph pages took what they took in M11.

**What the indexes cost.** On the same 28 days, with 177,408 observations:
- Creating the three indexes, as migration `0014` does, took 0.8 s.
- A rebuild took 636 s with the indexes and 618 s without them, within the proposed 30 minutes.
- Live catch-up of the whole ledger took 737 s with the indexes and 742 s without them, so their cost to catch-up is too small to measure.

Catch-up slows as the ledger grows, with or without the indexes. Each 5,000 entries took about 8.5 s at the start and about 11 s at the end. At the pilot's rate of about 530 entries an hour, that is about a second of projection for each hour of traffic.

## What later milestones add

- **M16** harvests warehouse query history, so the consumer register gains the consumers no OpenLineage producer reports.
- **Phase 4** exports the registers to catalogues.
- **Phase 5** adds read controls by dataset, and read auditing, so a register shows each reader only what they may see.
