# GLineage 0.2.0

GLineage 0.2.0 makes reconciliation contract-aware and puts GLineage in a browser. Reports now check observed schemas and attributes against the contract each agreement cites, rank flows by classification, and show which consumers pin which contract version. People sign in through an OpenID Connect provider to read reports, follow a finding to its evidence and history, and see the graph coloured by finding.

`0.2.0` is on PyPI as `glineage`, and in the GitHub container registry as `ghcr.io/arrufus/glineage`. It is released before the pilot the [M11 plan](m11-pilot-validation-release-plan.md) set out, as its [known limits](#known-limits) explain. `0.2.x` receives security and correctness fixes for six months, as the [README](../README.md#support) says.

## What's new since 0.1.0rc1

- **Pilot readiness (M6).** Review findings L1 to L9 are fixed. Transit derivation bounds inferred paths. Operator status counts the checkpoint contradictions behind each monitoring scope. A read-only readiness check and a [pilot runbook](m6-pilot-readiness.md) prepare a deployment. Facet schema `0-2-0` is current under `https://arrufus.github.io/glineage/`.
- **Contracts (M7).** Providers register ODCS v3 contract documents, from `apiVersion` v3.0.0 to v3.2.0. GLineage parses each through a versioned adapter and keeps what it parsed, so replay never parses again. Agreements can map contract datasets to observed data. [Guide](m7-contracts.md)
- **Schema drift and out-of-scope attributes (M8).** A report checks each observation's schema against the contract version its agreement pins. It also checks the attributes a consumer read against the agreement's permitted list. Without evidence, a check is *unknown*, never compliant. [Guide](m8-contract-checks.md)
- **Classification and adoption (M9).** Datasets take their classification from their contract, or from a governance override. Reports rank flows by classification. The adoption view shows who pins which contract version, at a time and over a period. [Guide](m9-classification-adoption.md)
- **Browser interface (M10).** The service serves the interface under `/ui`. People sign in through any number of trusted issuers, with grants from their group claims. The quickstart offers a role picker. [Guide](m10-browser-interface.md) · [Stakeholder demonstration](stakeholder-demo.md)

The API's existing paths and documents are unchanged, except that reports carry their finding counts and new fields for the new checks. OpenAPI documents every addition.

## Install

The package needs Python 3.12. The image runs the service and serves the interface. It needs PostgreSQL 16.

- **The package:** `pip install "glineage[server]"`, or without `[server]` for the CLI and the producer SDK only
- **The image:** `ghcr.io/arrufus/glineage:0.2.0`
- **The quickstart:** run `./quickstart` from the source, then open `http://127.0.0.1:8088/ui/`

Each release attaches the wheel, the source archive, the image archive, a manifest and their checksums. Check them from the folder you downloaded them to:

```sh
sha256sum -c SHA256SUMS
```

A final release's wheel, source archive and image also carry build provenance. Check them against the repository with `gh attestation verify <file> --repo arrufus/glineage`, or `gh attestation verify oci://ghcr.io/arrufus/glineage:0.2.0 --repo arrufus/glineage` for the image.

## Upgrade from 0.2.0rc1

`0.2.0` is `0.2.0rc1`'s code with its version changed. It adds no migrations. Replace the package or the image, and restart the service.

## Upgrade from 0.1.0rc1

1. **Back up** the database, as the [M5 backup check](m5-release.md#verify-a-backup-and-restore) describes. A 0.1.0rc1 service refuses a database with migrations it doesn't know, so rolling back means restoring that backup.
2. **Start 0.2.0.** It applies migrations `0007` to `0012` on startup:
    - `0007` and `0008` add the contract registry and its projection.
    - `0009` and `0012` each ask for one projection rebuild, which runs once:
        - `0009` adds column evidence.
        - `0012` adds what transit legs need to pair by delivery ID.

      Reads that ask for a later checkpoint wait until the rebuild finishes. On a laptop, a ledger of 28 days at the pilot profile's rates rebuilt in under 14 minutes. Upgrade at a quiet time.
    - `0010` and `0011` add indexes.
3. **Keep your auth file.** The single-issuer form still works. To sign people in through a browser, use the issuers form the [M10 guide](m10-browser-interface.md#sign-people-in-through-your-identity-provider) describes. Two new grants control the new commands:
    - `contract:write`, for registering contracts, tied to the provider's party
    - `classification:write`, for the classification list and overrides

   Reading contracts, classification and adoption needs only `graph:read`.
4. **Producers need no change.** Ingest accepts facet schema `0-1-0` throughout 0.2.x, alongside `0-2-0`.

**Reports.** Reports issued under 0.1.0rc1's rule version, `mvp-draft-4`, stay as issued. Reissuing one starts a new series under `phase2-draft-2`. Previews use `phase2-draft-2`.

**A new setting.** `GLINEAGE_CONTRACT_ADAPTERS` names the contract adapters the service loads. It defaults to ODCS.

## Known limits

- **No pilot has validated it yet.** The product owner chose on 3 December 2026 to release `0.2.0` before the pilot. Its latency and rebuild targets were measured on a laptop and in CI, on the reference workload and on a generated 28-day ledger at the proposed pilot rates, not on a real source. The pilot readiness test, an operator explaining a contract finding in the browser from retained evidence alone, hasn't run on pilot data. The pilot's validation stays open.
- **The interface reads, previews and issues.** Registry commands, events, coverage, corrections and retention stay in the CLI and the API.
- **Expired sign-ins.** The interface doesn't renew a token. When one expires, it asks the person to sign in again and returns to the same page.
- **Reader access covers the whole graph.** Fine-grained read controls follow in a later phase.
- **No command removes normalized evidence by age.** Raw payloads have retention. Normalized evidence keeps what the rules read.
