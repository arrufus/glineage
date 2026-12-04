# GLineage 0.2.1

GLineage 0.2.1 installs on Python 3.12 and later. 0.2.0 installed only on 3.12, so `pip install glineage` failed on Python 3.13, 3.14 and 3.15. Nothing else in GLineage changes: the API, the rules, the migrations, the facet schemas and the browser interface are 0.2.0's.

`0.2.1` is on PyPI as `glineage`, and in the GitHub container registry as `ghcr.io/arrufus/glineage`. Like 0.2.0, it is released before the pilot the [M11 plan](m11-pilot-validation-release-plan.md) set out, as its [known limits](#known-limits) explain. `0.2.x` receives security and correctness fixes until 3 June 2027, as the [README](../README.md#support) says.

## What's new since 0.2.0

- **Python 3.12 and later.** The package accepts any Python from 3.12. CI runs the tests on 3.12, 3.13, 3.14 and 3.15, and a release is published only when all of them pass. The image still runs Python 3.12.
- **psycopg 3.3.9.** The `server` extra and the image move from psycopg 3.2.13 to 3.3.9, the first series with wheels for Python 3.15. On CI's reference workload, ingest took 409 ms at p95 and report reads 116 ms, against 456 ms and 137 ms for 0.2.0, within the same budgets.
- **A getting-started guide.** [The guide](getting-started.md) explains what GLineage does, runs the sample, installs the command-line tool, and sets GLineage up for two systems of your own. The README now gives the install routes and the quickstart as commands.

## Install

The package needs Python 3.12 or later. The image runs the service and serves the interface. It needs PostgreSQL 16.

- **The package:** `pip install "glineage[server]"`, or without `[server]` for the CLI and the producer SDK only
- **The image:** `ghcr.io/arrufus/glineage:0.2.1`
- **The quickstart:** run `./quickstart` from the source, then open `http://127.0.0.1:8088/ui/`

Each release attaches the wheel, the source archive, the image archive, a manifest and their checksums. Check them from the folder you downloaded them to:

```sh
sha256sum -c SHA256SUMS
```

The wheel, the source archive and the image also carry build provenance. Check them against the repository with `gh attestation verify <file> --repo arrufus/glineage`, or `gh attestation verify oci://ghcr.io/arrufus/glineage:0.2.1 --repo arrufus/glineage` for the image.

## Upgrade from 0.2.0 or 0.2.0rc1

`0.2.1` adds no migrations and changes no API or rule, so new reports keep rule version `phase2-draft-2`. Replace the package or the image, and restart the service.

**If the database connection uses Kerberos encryption.** psycopg's binary package now turns GSSAPI encryption off unless the connection asks for it. To keep it, add `gssencmode=require` to `GLINEAGE_DSN`, for example `postgresql://glineage@db.example.com:5432/glineage?gssencmode=require`. Other connections need no change.

## Upgrade from 0.1.0rc1

Follow [0.2.0's upgrade guide](release-0.2.0.md#upgrade-from-010rc1), starting 0.2.1 where it starts 0.2.0. Back up the database first, as it says: the upgrade applies migrations `0007` to `0012` and rebuilds the projection once.

## Known limits

- **No pilot has validated it yet.** As for 0.2.0, the latency and rebuild targets were measured on a laptop and in CI, on the reference workload and on a generated ledger at the proposed pilot rates, not on a real source. The pilot readiness test, an operator explaining a contract finding in the browser from retained evidence alone, hasn't run on pilot data. The pilot's validation stays open.
- **Python after 3.15 is untested.** The package accepts later versions, but CI tests 3.12 to 3.15.
- **The interface reads, previews and issues.** Registry commands, events, coverage, corrections and retention stay in the CLI and the API.
- **Expired sign-ins.** The interface doesn't renew a token. When one expires, it asks the person to sign in again and returns to the same page.
- **Reader access covers the whole graph.** Fine-grained read controls follow in a later phase.
- **No command removes normalized evidence by age.** Raw payloads have retention. Normalized evidence keeps what the rules read.
