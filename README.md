<!-- PyPI shows this README as the package's page. It names files in the source repository instead of linking to them. -->
# GLineage

GLineage compares provider–consumer data agreements with observed OpenLineage runs. Its reports show governed flows, undeclared flows that run without an agreement, and agreements that are dormant or can't be verified.

The source, the guides and the plans are in the repository `github.com/arrufus/glineage`. Paths below are relative to it.

**New to GLineage?** Start with `docs/getting-started.md`. It explains what GLineage does, runs a sample in five minutes, and sets GLineage up for your own pipelines step by step.

## Install

GLineage needs Python 3.12 or later. The service also needs PostgreSQL 16.

| To get | Run |
| --- | --- |
| The CLI and the producer SDK | `pip install glineage` |
| The service as well | `pip install "glineage[server]"` |
| The image, which runs the service and serves the browser interface under `/ui/` | `docker pull ghcr.io/arrufus/glineage:0.2.1` |

Each release's files carry build provenance. To check one you downloaded, run `gh attestation verify <file> --repo arrufus/glineage`, or for the image, `gh attestation verify oci://ghcr.io/arrufus/glineage:0.2.1 --repo arrufus/glineage`.

The release notes, `docs/release-0.2.1.md`, cover what's new, upgrading from an earlier version, and the known limits.

## Try the quickstart

You need Git and Docker Compose.

```sh
git clone https://github.com/arrufus/glineage.git
cd glineage
./quickstart
```

The service starts on port 8088 and issues a sample report showing governed, dormant and unverified flows. Open `http://127.0.0.1:8088/ui/` in a browser and sign in as one of the quickstart's roles. `docs/m5-release.md` explains what the quickstart sets up.

## Guides

| Guide | What it covers |
| --- | --- |
| `docs/getting-started.md` | What GLineage does, installing it, and running it for the first time. Start here. |
| `docs/m1-service.md` | Starting the API |
| `docs/m2-agreements-reports.md` | Registering agreements, and report history |
| `docs/m3-projection-replay.md` | Streaming, transit, corrections and replay |
| `docs/m4-coverage.md` | How verified inactivity, gaps and drift appear in a report |
| `docs/m5-release.md` | The quickstart, and how a release is qualified |
| `docs/m6-pilot-readiness.md` | Rehearsing and deploying a pilot, checking the deployment, and the facet schemas' canonical identity |
| `docs/m7-contracts.md` | Registering data contracts, the ODCS adapter, and mapping contract datasets to observed data |
| `docs/m8-contract-checks.md` | Schema drift and out-of-scope attributes in reports |
| `docs/m9-classification-adoption.md` | Classifying datasets, ranking flows by classification, and which consumers pin which contract version |
| `docs/m10-browser-interface.md` | Reading GLineage in a browser, signing people in through an identity provider, and building the interface |
| `docs/m12-discovery-onboarding.md` | Setting GLineage up from the runs pipelines already send: suggested scopes and endpoints, agreements drafted from evidence or imported from files, and backfill from Marquez |
| `docs/m13-stewardship.md` | Registry writes in the browser: drafting, activating and ending agreements, superseding contract versions, overriding classifications and accepting discovery's suggestions, each checked first, with its command files for CI |
| `docs/m14-registers-impact.md` | Who reads a dataset, what an endpoint provides and consumes, who a change to a dataset or contract would affect, and what crosses the enterprise's boundary, with exports of each register |
| `docs/m15-policy-checks.md` | Policies a report must pass, checked in CI and on a schedule, and signed webhooks after each scheduled report |
| `docs/m16-harvesters.md` | Harvesters that find consumers in a warehouse's access history, starting with Snowflake, and application read summaries that count reads by period |
| `docs/stakeholder-demo.md` | A walk-through of the browser interface |
| `docs/m0-contracts.md` | Conformance fixtures and Marquez compatibility |

`GLineage Product Specification.md` defines the product, and `GLineage Implementation Plan.md` defines its release gates.

## Support

`0.2.x` receives security and correctness fixes for six months after `0.2.0`'s release, until 3 June 2027. The maintainer is Rotimi Ademola, `arrufus` on GitHub.

To report a security problem, open the repository's **Security** tab on GitHub and choose **Report a vulnerability**. The report stays private. Don't open a public issue for it. `SECURITY.md` says what to include.

## Development setup

Use Python 3.12.12, uv and Docker Compose. The `server` extra includes the PostgreSQL driver used by migration tests.

```sh
uv sync --locked --extra server
docker compose up -d --wait postgres
GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage uv run --locked --extra server pytest -ra
```

The PostgreSQL service is local development infrastructure. Use a disposable database for integration tests. `docs/m10-browser-interface.md` covers building and testing the browser interface.
