# M6 · Pilot readiness and release gates

**Status** Engineering complete, pilot decisions and publication open · 25 November 2026

M6 prepares GLineage for a pilot source. It closes the nine low-severity findings from the [M5 code review](m5-code-review.md), bounds transit path enumeration and moves the facet schemas to a canonical identity. It also adds the deployment material and checks an operator needs to connect a pilot. The [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#m6--pilot-readiness-and-release-gates) defines the milestone.

| M6 step | State |
| --- | --- |
| 1 · Record the pilot owner's decisions | Proposed. A `pilot` profile in the [reference workload](../conformance/reference-workload.json) holds proposed targets until the pilot owner agrees them. |
| 2 · Deploy with the enterprise token issuer | Ready to deploy. [The example configuration](../examples/pilot-auth.example.json) and [the readiness check](../tools/check_pilot.py) are in place. Deployment waits on the pilot source. |
| 3 · Publish the facet schemas as `0-2-0` | Schema defined, served and packaged. Publication on GitHub Pages needs Pages enabled for the repository. Package names are not yet reserved. |
| 4 · Close L1 to L9 and bound transit paths | Done. |
| 5 · OpenLineage community review and sustainability route | Open, with a recommendation below. |

## Pilot decisions

The pilot owner has not yet set the pilot's source, workload, retention or targets. The values below are proposals for the owner to confirm or replace. The pilot profile sits beside the local reference profile in [conformance/reference-workload.json](../conformance/reference-workload.json).

| Decision | Proposal | Basis |
| --- | --- | --- |
| Representative source | An Airflow or Spark deployment that already emits OpenLineage with the `columnLineage` facet | M8 needs column evidence. Without it, attribute checks stay unknown on most edges. |
| Monitor | The source's own delegated monitor, attesting after durable receipts | The protocol in the [M4 guide](m4-coverage.md). Confirm it with the readiness check below. |
| Pilot period | 28 days | Long enough to cover monthly cadences and one retention cycle. |
| Peak workload | 2,400 runs over 60 datasets, 16 writers and 4 report readers, plus 240 transit handoffs | About ten times the local reference, which ingested 52 events per second on a laptop. |
| Payload limit | 2 MiB per event (`GLINEAGE_MAX_EVENT_BYTES`) | The current default. |
| Raw retention | 30 days | Raw bodies exist for diagnosis. Normalized evidence keeps every field the rules read. |
| Normalized retention | 395 days | One audit year plus a month. |
| Ingest latency | 95th percentile at or below 1 s | The local reference measured 358 ms. |
| Report latency | 95th percentile at or below 2 s | The local reference measured 89 ms. Phase 2 adds browser page loads in M11. |
| Projection and transit catch-up | Within 60 s of the end of a peak burst, with no lag left | The local reference caught up in under 1 s. |

To record agreement, set the pilot profile's `status` to `agreed` and its `decision.agreedAt` to the date, and record any changed values in this table. Until then, `tools/measure_m5.py --profile-name pilot` reports its measurements but exits nonzero, so proposed targets can never pass as agreed ones.

## Deploy with the enterprise token issuer

Start from [examples/pilot-auth.example.json](../examples/pilot-auth.example.json). It names one principal for each pilot role and fails validation until every placeholder is replaced, so it cannot start a service by accident.

| Field | Value |
| --- | --- |
| `issuer` and `audience` | The exact `iss` and `aud` values in tokens the issuer mints for GLineage |
| `jwks` | The issuer's public JSON Web Key Set. RS256 keys with unique key IDs are used. |
| `principals` | One entry per token subject (`sub`), with its permissions, a `sourceId` for producers and monitors, and `partyIds` for stewards |

The JWKS is read at startup. When the issuer rotates its signing keys, update the file and restart the service. Unknown permission names now stop startup rather than granting nothing. The permissions are `agreement:write`, `coverage:write`, `diagnostics:read`, `evidence:correct`, `evidence:retain`, `graph:read`, `ingest:write`, `operator:read`, `projection:rebuild`, `registry:write` and `report:issue`.

Run the published image with these settings. Never set `GLINEAGE_ENABLE_DEV_TOKENS` in a pilot deployment.

| Variable | Pilot value |
| --- | --- |
| `GLINEAGE_DSN` | The pilot PostgreSQL 16 database |
| `GLINEAGE_AUTH_FILE` | The mounted issuer configuration |
| `GLINEAGE_DEFAULT_ENVIRONMENT` | The pilot source's environment, for example `production` |
| `GLINEAGE_MAX_EVENT_BYTES` | `2097152`, or the agreed payload limit |
| `GLINEAGE_TRANSIT_WINDOW_SECONDS` | `86400`. The first startup records it, and later startups refuse a different value. |
| `GLINEAGE_DB_POOL_SIZE` | At least `reportReaders + writers`, for example `20` |

An invalid value stops startup with one line naming the variable, for example `glineage: GLINEAGE_DB_POOL_SIZE must be an integer of at least 2, not '1'`. `/healthz` reports the process and `/readyz` reports the database and projector. Schedule raw retention with `glineage operator reduce-raw --before <30 days ago>` under a principal holding `evidence:retain`.

## Register the pilot and connect its transport

Register endpoints, mapping rules, the source binding and monitoring scopes with versioned command files, as in the [M2 guide](m2-agreements-reports.md) and [M4 guide](m4-coverage.md). Against the deployed service, set `GLINEAGE_URL` and `GLINEAGE_TOKEN` to a token for the operator subject. Keep the files in version control with stable command IDs, so that CI can reapply them and retries return the original receipts.

Point the pilot's existing OpenLineage HTTP transport at the service with the producer's token. For Airflow's provider, set the transport to:

```json
{"type": "http", "url": "https://GLINEAGE_HOST", "endpoint": "api/v1/lineage", "auth": {"type": "api_key", "apiKey": "PRODUCER_TOKEN"}}
```

The provider sends the key as a bearer token. Use the job namespace registered in the source's `jobScopes`.

The monitor posts a checkpoint for an interval only after every eligible delivery in it has a durable receipt. A delivery that arrives later contradicts the checkpoint. GLineage records it as a `late_delivery` invalidation that names the checkpoint, and operator status now counts invalidations for each scope under `monitoring[].invalidations`. The count includes contradictions that have since been repaired.

## Confirm readiness

Run the read-only readiness check against the deployed service.

```sh
GLINEAGE_OPERATOR_TOKEN=... GLINEAGE_READER_TOKEN=... GLINEAGE_PRODUCER_TOKEN=... \
  uv run --locked python tools/check_pilot.py --url https://GLINEAGE_HOST --scope PILOT_SCOPE_ID --results pilot-check.json
```

It checks readiness, the served schemas, that anonymous reads are refused, that each role sees only its grants, and the projector's state. For every monitoring scope it fails when a late delivery has contradicted a checkpoint. A pass across the pilot period confirms that the monitor attests only after durable receipts.

To rehearse the pilot workload before connecting the source, run the pilot profile on a disposable deployment of the same image and database class.

```sh
GLINEAGE_QUICKSTART_PROJECT=glineage-pilot-rehearsal ./quickstart
GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55450/glineage \
  uv run --locked --extra server python tools/measure_m5.py --project glineage-pilot-rehearsal \
  --profile-name pilot --results pilot-rehearsal.json
```

## Facet schema identity

The facet schemas now have a canonical identity on GitHub Pages under the repository owner.

| Version | Identity | Status |
| --- | --- | --- |
| `0-2-0` | `https://arrufus.github.io/glineage/spec/facets/0-2-0/GLineageFacets.json` | Current. The Python helper emits it. |
| `0-1-0` | `https://schemas.glineage.example/spec/facets/0-1-0/GLineageFacets.json` | Draft. Accepted at ingest throughout the 0.2.x releases. |

`0-2-0` republishes the `0-1-0` definitions unchanged under the canonical identity. Events already in a ledger keep the draft identity, and replay never revalidates them. Ingest accepts both identities until at least 0.3.0, whose release notes will announce the end of the transition. A facet that names any other version is refused with `invalid_facet`.

The service serves every accepted version at `/spec/facets/{version}/GLineageFacets.json`. The conformance case schema moved to `https://arrufus.github.io/glineage/spec/conformance/1/Case.json`, since it had never been published under the placeholder host.

A published version never changes. The test suite pins each schema file's SHA-256 digest, so any change means adding a new version. Pages identities sit under the personal account, so that site must keep serving them if the repository later moves to an organisation.

**Publish.** The repository is private and Pages is not yet enabled.

1. Enable GitHub Pages with "GitHub Actions" as its source. Pages for a private repository needs a paid GitHub plan; the alternative is making the repository public. The schema site is public either way.
2. Run the **Publish facet schemas** workflow (`.github/workflows/schemas.yml`). Before deploying, it refuses to replace a live identity whose bytes differ from the package.
3. Confirm with `uv run --locked python tools/publish_schemas.py verify`, which passes once every identity is live and byte-identical.

**Package names.** Reserve `glineage` on PyPI and the container name `ghcr.io/arrufus/glineage` before 0.2.0. The repository organisation question above applies here too.

## Review findings closed

| ID | Fix | Behaviour change |
| --- | --- | --- |
| L1 | Activation and amendment take effect at or before receipt time. A suspension or termination cannot predate its revision's activation. An activated revision whose validity starts later shows as `scheduled`. A revision closed before its validity started reports an empty interval. | `422 future_effective_time` and `422 invalid_closure_time`. New agreement status `scheduled`. |
| L2 | A report end later than the request time cannot be issued. A preview for such a time is marked `"provisional": true`. | `422 future_report_end` on issuance. |
| L3 | Ingest normalizes the payload before taking the ledger lock. Every write path stamps its receipt time under the lock, so receipt times never run backwards against ledger positions. | None. A concurrency test reproduced the old ordering fault and now passes. |
| L4 | The legacy observation path in reconciliation is removed. | None. |
| L5 | Unexpected errors return `500` with code `internal_error` in the error contract. Numeric settings and the authentication file are validated at startup with a one-line message. | Startup failures exit without a traceback. |
| L6 | Grants accept only the eleven known permission names. | A misspelt permission stops startup. |
| L7 | The CLI sends development credentials to `localhost` as well as `127.0.0.1` and `::1`, and explains why other hosts are refused. | None. |
| L8 | CI actions are pinned to commit SHAs, with the release tag in a comment. | None. |
| L9 | `glineage.dump` is no longer tracked and `*.dump` is ignored. The backup guide writes archives to a temporary directory. The sample auth file moved to `examples/` with tokens that fail validation, beside the sample agreement commands. | The dump remains in history at `5b9cc16`. Removing it requires a history rewrite. |
| Transit bound | Each final delivery explores at most 1,024 inferred transit path steps. Confirmed steps are never limited, because any path with an inferred step is itself inferred. When the bound applies, a `transit_path_limit` projection diagnostic names the delivery. | New diagnostic code. |

## Open decisions

| Decision | Recommendation | Owner |
| --- | --- | --- |
| Pilot source, workload, retention and targets | Confirm or replace the proposals above, choosing a source that emits column lineage. | Pilot owner |
| Pages enablement and package names | Enable Pages and reserve the names before any external user sees a `_schemaURL`. | Product owner |
| OpenLineage community review | Raise the facets with the community once the pilot shows them in use, at M11. | Product owner |
| Sustainability route | Decide maintenance ownership before 0.2.0 is public. | Product owner |

## Verification

All 244 tests pass against PostgreSQL 16.14. Thirty are new in M6: 28 in `tests/test_m6_readiness.py` and two CLI tests. The service checks `check_m1` to `check_m4` pass. A pool size of `1` stops Uvicorn with the one-line message above and exit status 1. The schema site builds byte-identical copies of the published identities.

```sh
GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage uv run --locked --extra server pytest -ra
uv run --locked python tools/publish_schemas.py build --out /tmp/glineage-schema-site
```
