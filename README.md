# GLineage

GLineage compares provider–consumer data agreements with observed OpenLineage runs. The [product specification](GLineage%20Product%20Specification.md) defines the MVP and the [implementation plan](GLineage%20Implementation%20Plan.md) defines its release gates.

## Run the packaged quickstart

With Docker Compose available, run `./quickstart`. The local service starts on port 8088 and issues a sample report showing governed, dormant, and unverified flows. Open `http://127.0.0.1:8088/ui/` to read it in the browser, signing in as one of the quickstart's roles. [M5 quickstart and release guide](docs/m5-release.md)

## Development setup

Use Python 3.12.12, uv and Docker Compose. The `server` extra includes the PostgreSQL driver used by migration tests.

```sh
uv sync --locked --extra server
docker compose up -d --wait postgres
GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage uv run --locked --extra server pytest -ra
```

The PostgreSQL service is local development infrastructure. Use a disposable database for integration tests. The [M10 browser interface guide](docs/m10-browser-interface.md) covers reading GLineage in a browser, signing people in through an identity provider, and building and testing the interface, and the [stakeholder demonstration](docs/stakeholder-demo.md) walks through it. The [M9 classification and adoption guide](docs/m9-classification-adoption.md) covers classifying datasets, ranking flows by classification, and seeing which consumers pin which contract version. The [M8 contract checks guide](docs/m8-contract-checks.md) covers schema drift and out-of-scope attributes in reports, and the source setting for input schemas that list only the columns read. The [M7 contracts guide](docs/m7-contracts.md) covers registering data contracts, the ODCS adapter, and mapping contract datasets to observed data. The [M6 pilot readiness runbook](docs/m6-pilot-readiness.md) covers rehearsing and deploying a pilot with its own token issuer, checking the deployment, and the canonical facet schema identity. The [M4 stakeholder demo](docs/m4-coverage.md) shows how verified inactivity, gaps and drift appear in a report. The [M3 demo](docs/m3-projection-replay.md) walks through streaming, transit, corrections and replay. The [M2 guide](docs/m2-agreements-reports.md) covers agreement registration and report history. The [M1 guide](docs/m1-service.md) shows how to start the API. The [M0 guide](docs/m0-contracts.md) covers conformance fixtures and Marquez compatibility.
