<!-- PyPI shows this README as the package's page, so its links are absolute. -->
# GLineage

GLineage compares provider–consumer data agreements with observed OpenLineage runs. The [product specification](https://github.com/arrufus/glineage/blob/main/GLineage%20Product%20Specification.md) defines the MVP and the [implementation plan](https://github.com/arrufus/glineage/blob/main/GLineage%20Implementation%20Plan.md) defines its release gates.

## Install

GLineage needs Python 3.12. The service needs PostgreSQL 16.

- **The CLI and the producer SDK:** `pip install glineage`
- **The service as well:** `pip install "glineage[server]"`
- **The image,** which runs the service and serves the browser interface: `docker pull ghcr.io/arrufus/glineage:0.2.0`

The [0.2.0 release notes](https://github.com/arrufus/glineage/blob/main/docs/release-0.2.0.md) cover what's new, upgrading, checking a release's provenance, and its known limits.

## Run the packaged quickstart

With Docker Compose available, run `./quickstart` from the source. The local service starts on port 8088 and issues a sample report showing governed, dormant, and unverified flows. Open `http://127.0.0.1:8088/ui/` to read it in the browser, signing in as one of the quickstart's roles. [M5 quickstart and release guide](https://github.com/arrufus/glineage/blob/main/docs/m5-release.md)

## Support

`0.2.x` receives security and correctness fixes for six months after `0.2.0` is released. The maintainer is Rotimi Ademola ([arrufus](https://github.com/arrufus)). Report a security problem privately, as [SECURITY.md](https://github.com/arrufus/glineage/blob/main/SECURITY.md) describes, and not in a public issue.

## Development setup

Use Python 3.12.12, uv and Docker Compose. The `server` extra includes the PostgreSQL driver used by migration tests.

```sh
uv sync --locked --extra server
docker compose up -d --wait postgres
GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage uv run --locked --extra server pytest -ra
```

The PostgreSQL service is local development infrastructure. Use a disposable database for integration tests. The [M10 browser interface guide](https://github.com/arrufus/glineage/blob/main/docs/m10-browser-interface.md) covers reading GLineage in a browser, signing people in through an identity provider, and building and testing the interface, and the [stakeholder demonstration](https://github.com/arrufus/glineage/blob/main/docs/stakeholder-demo.md) walks through it. The [M9 classification and adoption guide](https://github.com/arrufus/glineage/blob/main/docs/m9-classification-adoption.md) covers classifying datasets, ranking flows by classification, and seeing which consumers pin which contract version. The [M8 contract checks guide](https://github.com/arrufus/glineage/blob/main/docs/m8-contract-checks.md) covers schema drift and out-of-scope attributes in reports, and the source setting for input schemas that list only the columns read. The [M7 contracts guide](https://github.com/arrufus/glineage/blob/main/docs/m7-contracts.md) covers registering data contracts, the ODCS adapter, and mapping contract datasets to observed data. The [M6 pilot readiness runbook](https://github.com/arrufus/glineage/blob/main/docs/m6-pilot-readiness.md) covers rehearsing and deploying a pilot with its own token issuer, checking the deployment, and the canonical facet schema identity. The [M4 stakeholder demo](https://github.com/arrufus/glineage/blob/main/docs/m4-coverage.md) shows how verified inactivity, gaps and drift appear in a report. The [M3 demo](https://github.com/arrufus/glineage/blob/main/docs/m3-projection-replay.md) walks through streaming, transit, corrections and replay. The [M2 guide](https://github.com/arrufus/glineage/blob/main/docs/m2-agreements-reports.md) covers agreement registration and report history. The [M1 guide](https://github.com/arrufus/glineage/blob/main/docs/m1-service.md) shows how to start the API. The [M0 guide](https://github.com/arrufus/glineage/blob/main/docs/m0-contracts.md) covers conformance fixtures and Marquez compatibility.
