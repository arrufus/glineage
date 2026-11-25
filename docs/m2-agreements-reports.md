# M2 agreements and issued reports

M2 matches confirmed observations to agreement revisions at event time and preserves issued reports at a fixed ledger checkpoint. The service applies the new migration on startup. See the [M1 guide](m1-service.md#run-the-api-separately) to start Uvicorn.

## Run the end-to-end check

Start the disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m2.py
```

The check starts a local API, registers endpoints through the installed CLI, ingests the plain Airflow fixture, and issues a report. It proposes and backdates an agreement, retries the same activation file, and issues a second report for the same event-time end. After restart, it retrieves the original undeclared finding, its withdrawal and the new governed report. Each run uses a disposable schema and short-lived local credentials.

## Register an agreement

For manual commands, start Uvicorn with the development auth file you intend to use. Register the provider and consumer endpoints on that service first. Their endpoint records supply the party IDs used to authorize the agreement commands. The end-to-end check sets up its own schema and credentials and removes them on exit.

Give the principal `agreement:write` and set `partyIds` in the auth file. A principal belonging to either endpoint's party can propose terms. The provider's party controls activation, amendment, suspension, termination and contract supersession. Grant `registry:write` for endpoint and source setup, `report:issue` for publication, and `graph:read` for agreement history and report contents. Grants can be assigned independently.

Save the proposal as `proposal.json`. The same file is in [examples/proposal.json](../examples/proposal.json).

```json
{
  "version": 1,
  "commandId": "crm-billing-propose-v1",
  "kind": "propose_agreement",
  "data": {
    "agreementId": "crm-billing",
    "revisionId": "v1",
    "providerId": "store://crm",
    "consumerId": "app://billing",
    "purpose": "invoicing",
    "selectors": [{"namespace": "postgresql://warehouse", "name": "crm.public.customer"}],
    "validFrom": "2026-11-23T10:00:00Z",
    "contractRefs": [{"type": "ODCS", "id": "crm-customer", "versionRange": {"min": "2.0.0", "max": "2.1.0"}}]
  }
}
```

Save the corresponding activation as `activation.json`, as in [examples/activation.json](../examples/activation.json).

```json
{
  "version": 1,
  "commandId": "crm-billing-activate-v1",
  "kind": "activate_agreement",
  "data": {"agreementId": "crm-billing", "revisionId": "v1"}
}
```

If you omit `effectiveAt`, activation uses the server's receipt time. An activation may be backdated but never take effect after its receipt; schedule a later start with `validFrom`, and the revision shows as `scheduled` until then. Subsequent amendments activate a proposed successor and name `expectedPredecessorRevisionId`. An authorized retry with identical content reuses the original receipt and revision ID. Use the same command ID for CI retries.

On loopback (`127.0.0.1`, `::1` or `localhost`), pass the same development auth file that Uvicorn loaded and select a principal. [examples/local-auth.json](../examples/local-auth.json) shows the layout; its placeholder tokens are rejected until you replace them with generated values. This example assumes `crm-provider` belongs to `crm-team` and has `agreement:write`. A separate `reader` has `graph:read`.

```sh
uv run --locked glineage --auth-file local-auth.json --principal crm-provider agreement propose proposal.json
uv run --locked glineage --auth-file local-auth.json --principal crm-provider --json agreement activate activation.json
uv run --locked glineage --auth-file local-auth.json --principal reader agreement show crm-billing
```

For a service that uses enterprise tokens, set `GLINEAGE_TOKEN` to the token authorized for each command. `GLINEAGE_URL` defaults to `http://127.0.0.1:8000`.

`glineage endpoint register FILE` accepts `register_endpoint` commands. `glineage agreement amend`, `suspend`, `terminate` and `supersede` take the corresponding versioned command files. The [HTTP contract](../contracts/openapi.yaml) lists all command fields.

Effective intervals are half-open. Coverage begins at the later of validity start and activation. Expiry, suspension, termination or the start of a successor can close it. Selectors are exact names or terminal `*` prefixes within one namespace. Activation and amendment check for overlap against other effective intervals, including their potential dataset names. A `409` conflict identifies the competing agreement or indicates a stale predecessor.

Contract version pins compare literal strings. A `versionRange` compares both inclusive limits by Semantic Versioning precedence. The provider can record supersession using `providerId`, `type`, `id`, `version` and optional `effectiveAt` in a `supersede_contract_version` command. Current literal pins marked superseded can produce `version_lag` even without recent movement. [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html)

## Issue and retrieve reports

Select a fixed `--at` when comparing reports before and after a registry change. Pass the command's checkpoint to wait for the projection that includes it.

```sh
uv run --locked glineage --json report issue --at 2026-11-23T12:00:00Z --min-checkpoint 9
uv run --locked glineage --json report show "$REPORT_ID"
uv run --locked glineage --json finding show "$FINDING_ID"
```

`report preview` evaluates the same rules and supports `--finding` for display. `report issue` stores the whole report. A reissue uses the same environment, report end, requested window policy and rule settings. Identical findings reuse their IDs. Changed evidence appends a revision, and a finding that disappears gets a withdrawal in its history. The original snapshot remains available by report ID. A reader can filter an issued report without changing its population or history.

Each row shows the current declaration and the authority found independently for every observation. An invalid emitter claim is reported with its original evidence and any matching agreement. Exact active declarations can appear without observations. Active prefixes expand only over confirmed provider datasets known at the report cut, and unmatched prefixes are listed separately. M2 uses unobserved coverage while the monitoring protocol and drift checks follow in M4.

## Verification result

On 23 November 2026, all 111 tests passed from a clean wheel against PostgreSQL 16.14. The live CLI check verified provider-only activation, receipt reuse on retry, and both issued reports and the original finding's withdrawal after restart. The live Airflow regression, CI workflow lint and Compose validation also passed locally.
