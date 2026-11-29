# M5 quickstart and release qualification

GLineage 0.1.0rc1 packages the server, CLI and Python helper under Apache 2.0. The quickstart includes a disposable fictional CRM and Billing example.

## Run the quickstart

From the project folder, run one command with Docker Compose available.

```sh
./quickstart
```

The script builds the pinned application image, starts PostgreSQL and GLineage, creates scoped local credentials, ingests an ordinary batch run, activates the sample agreements, and issues a report. Open [the local service](http://127.0.0.1:8088/) to check that it is running. The terminal shows three results.

| Feed | Result | Evidence |
| --- | --- | --- |
| Customers | Governed flow | A confirmed delivery matches the active agreement. |
| Renewals | Dormant agreement | A complete interval has zero deliveries. The report states when completeness ends and which time remains pending. |
| Invoices | Unverified agreement | A recorded gap interrupts completeness. |

Each run uses the saved sample data and credentials. At the same checkpoint it returns the same issued report. Set `GLINEAGE_QUICKSTART_PORT` for the application, `GLINEAGE_QUICKSTART_DB_PORT` for PostgreSQL, and `GLINEAGE_QUICKSTART_PROJECT` for a separate Compose project. The defaults are 8088, 55450, and `glineage-quickstart`. The packaged Compose file publishes both ports on loopback.

To inspect the report with the packaged CLI, use the report ID shown by the quickstart.

```sh
docker compose -f compose.quickstart.yaml -p glineage-quickstart exec -T glineage \
  glineage --auth-file /var/lib/glineage/auth.json --principal reader --json report show REPORT_ID

docker compose -f compose.quickstart.yaml -p glineage-quickstart exec -T glineage \
  glineage --auth-file /var/lib/glineage/auth.json --principal operator operator status
```

`operator status` shows accepted and rejected ingest records, the ledger and projected checkpoints, projection lag, and monitoring freshness. It requires `operator:read`. `operator diagnostic RECEIPT_ID` uses the `diagnostics:read` grant for quarantine and trust evidence. Use `/healthz` for process liveness and `/readyz` for database and projection readiness. `/readyz` returns `503` with `projection_failing` after three consecutive failed projection batches, and `operator status` reports the projector's state, last error and last success. A run whose evidence cannot be projected appears as a `run_projection_failed` projection diagnostic and stays out of the graph until it is corrected or withdrawn. Find the local agreement, monitoring, and replay demonstrations in the [M2 guide](m2-agreements-reports.md), [M3 walkthrough](m3-projection-replay.md), and [M4 walkthrough](m4-coverage.md).

```sh
docker compose -f compose.quickstart.yaml -p glineage-quickstart down
```

The quickstart stores data and credentials in named volumes. Back them up for recovery of a local rehearsal.

### Configure a deployment

The runtime image starts Uvicorn as a non-root process. Set `GLINEAGE_DSN` and mount an enterprise JWT configuration at the path provided as `GLINEAGE_AUTH_FILE`. Provide an issuer, audience, public JWKS, and scoped grants as shown in the [authentication guide](m1-service.md). Route enterprise traffic through the deployment's TLS endpoint. The server checks migration history and applies new migrations at startup. The quickstart separately opts into development tokens and generates its own credentials.

## Install the Python helper and CLI

This release candidate supports Python 3.12. From the project folder, create a separate environment and direct the installation to its interpreter. An active uv environment can still resolve a bare `pip` command to the system installation if the environment has no `pip` executable.

```sh
uv venv --python 3.12.12 .venv-rc1
uv pip install --python .venv-rc1/bin/python ./dist/0.1.0rc1/glineage-0.1.0rc1-py3-none-any.whl
.venv-rc1/bin/glineage --version
```

The version command prints `glineage 0.1.0rc1`. To run the API from the same environment, add the `server` extra by appending `[server]` to the wheel path and quoting the full argument.

The helper builds current OpenLineage run events and validates all six GLineage facet placements. Attach `endpoint_facet(producer, "job", ...)` and `endpoint_facet(producer, "dataset", ...)` under `facets.glineage_endpoint`. Use the input or output variants of `agreement_facet` and `share_facet` under the corresponding dataset activity facets. The generated `_schemaURL` identifies the versioned schema and definition pointer. The client and server resolve supported schemas locally. [OpenLineage custom facet guidance](https://openlineage.io/docs/spec/facets/custom-facets/)

### Send a sample event from your Python environment

From the project folder, run the example against the Compose quickstart.

```sh
./quickstart
.venv-rc1/bin/python examples/send_lineage.py --quickstart
```

The [example script](../examples/send_lineage.py) reads the published loopback address and the producer credential from the quickstart. It sends a `COMPLETE` event for the registered `glineage-quickstart/billing` job and the `warehouse://quickstart` dataset `crm.customers`. Success prints a receipt ID and checkpoint. If you use a custom Compose project, set the same `GLINEAGE_QUICKSTART_PROJECT` when starting the service and running the example.

For another deployment, set `GLINEAGE_URL` to the service base URL and `GLINEAGE_TOKEN` to a bearer token with `ingest:write`. Use the job and dataset identifiers registered for that source, then run the script without `--quickstart`.

The sender limits queued and in-flight events together. A ticket reports queue pressure, validation failures, delivery failures, or the durable receipt. Retries send the same wire bytes. A failed or unresolved ticket is evidence for the monitor to investigate or register a gap. Set a bounded wait with `flush(timeout=...)` or `close(timeout=...)`. Post a checkpoint after the eligible deliveries have acknowledged receipts. Use the [M4 guide](m4-coverage.md) for the gap and repair commands.

The GLineage facet schema is served at `/spec/facets/0-1-0/GLineageFacets.json`. The vendored OpenLineage 2.0.2 schema is served at `/spec/2-0-2/OpenLineage.json`. Both documents are included in the wheel and source archive. The candidate retains the draft facet identity `https://schemas.glineage.example/spec/facets/0-1-0/GLineageFacets.json`. Public distribution depends on a confirmed canonical schema host and versioned publication decision. M6 added version `0-2-0` under the canonical host and keeps accepting this draft identity, as the [M6 guide](m6-pilot-readiness.md#facet-schema-identity) describes.

## Verify a backup and restore

Create a custom-format archive from the local example. The archive holds raw submissions, so write it outside the project folder. The repository ignores `*.dump` files as a safeguard.

```sh
BACKUP="$(mktemp -d)/glineage.dump"
docker compose -f compose.quickstart.yaml -p glineage-quickstart exec -T postgres \
  pg_dump -U glineage --no-owner --format=custom glineage > "$BACKUP"
```

Restore to a separate empty database. The following uses a separate database name within the example's PostgreSQL service.

```sh
docker compose -f compose.quickstart.yaml -p glineage-quickstart exec -T postgres \
  createdb -U glineage glineage_restored

docker compose -f compose.quickstart.yaml -p glineage-quickstart exec -T postgres \
  pg_restore -U glineage --exit-on-error --no-owner --dbname=glineage_restored < "$BACKUP"
```

Start a separate GLineage instance against the restored database with the corresponding authentication and runtime settings. Retrieve a known report and its evidence by ID. Run `glineage operator rebuild` and check that `matchesActive` is true. The release check runs this sequence after raw reduction. Keep authentication configuration and credentials in the deployment's protected backup process. [PostgreSQL custom-format backup and restore](https://www.postgresql.org/docs/16/app-pgdump.html)

## Reproduce release qualification

Use a fresh disposable Compose project for the release scripts. Start the [pinned Marquez service](m0-contracts.md#reproduce-the-live-checks) with `GLINEAGE_MARQUEZ_PORT=55040` and `GLINEAGE_MARQUEZ_ADMIN_PORT=55041`. The check uses the known Airflow interpreter with the versions pinned in `tools/airflow-lock.txt`.

```sh
GLINEAGE_QUICKSTART_PROJECT=glineage-m5-review ./quickstart

uv run --locked --extra server python tools/check_m5.py --project glineage-m5-review \
  --airflow-python .venv-airflow/bin/python --results compatibility.json

GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55450/glineage \
  uv run --locked --extra server python tools/measure_m5.py --project glineage-m5-review \
  --results reference-results.json
```

The compatibility check posts each captured or enriched fixture as the same bytes to GLineage and Marquez. It checks acceptance and separately compares every facet against the stored event. The workload uses 240 mixed batch and stream runs, 8 writers, 2 report readers and 12 datasets, followed by 48 handoffs through a transit store while a monitoring scope is registered. It counts stable receipts and projected deliveries, and measures latency, lag and sampled ledger lock contention. Review the parameters in the [reference workload](../conformance/reference-workload.json). The reference budgets support local and CI qualification. A pilot owner defines the representative production workload and acceptance targets. [PostgreSQL activity and wait events](https://www.postgresql.org/docs/16/monitoring-stats.html#MONITORING-PG-STAT-ACTIVITY-VIEW)

The local comparison used OpenLineage schema 2.0.2, Airflow 2.11.2, provider 2.21.0, the 1.55.0 OpenLineage client, and PostgreSQL 16.14. Both backends returned HTTP 201 for the two plain and two enriched updates. The release bundle includes the byte hashes and measured results.

| Facet placement | GLineage 0.1.0rc1 | Marquez 0.50.0 |
| --- | --- | --- |
| Endpoint on a job | Preserved | Preserved |
| Endpoint on a dataset | Preserved | Preserved |
| Agreement on an input | Preserved | Preserved |
| Agreement on an output | Preserved | Preserved |
| Share on an input | Preserved | Preserved |
| Share on an output | Preserved | Preserved |

Since M7, the check also registers the [ODCS conformance contract](../conformance/contracts/odcs/customer-contract.odcs.yaml) through the packaged CLI and service:

- A repeat must return the original receipt.
- The parsed record must match the conformance suite's expected record.
- The operator read must return the document byte for byte.
- After the backup and restore, the restored service must list the same contracts.

The results add a `contracts` section, which holds the adapter and format version that parsed the contract, and every contract format the package supports: adapter versions, accepted ODCS `apiVersion`s and pinned schema checksums.

## Assemble the local release candidate

Build with `uv build` and the pinned Dockerfile. The packaging tool exports the image archive alongside the wheel and source archive and records the image ID, platform, schema identities and SHA-256 checksums. It also includes the compatibility and reference-workload results. The manifest records the supported contract formats and pins the vendored ODCS schemas. The tool refuses results that do not show the packaged ODCS adapter parsing a contract.

```sh
uv build --out-dir dist/0.1.0rc1
uv run --locked --extra server python tools/package_m5.py --directory dist/0.1.0rc1 \
  --compatibility compatibility.json --workload reference-results.json --tests 202
```

Verify the artifacts from their directory with `shasum -a 256 -c SHA256SUMS`. Load the image archive on the recorded platform with `docker load --input IMAGE_ARCHIVE`. Production workload sign-off and approval of the publication destinations are separate gates for the public release.
