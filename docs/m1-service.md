# M1 ingest and report service

M1 accepts a plain OpenLineage run over HTTP and projects one observation per direct batch share. With an empty agreement registry, the preview shows an undeclared flow. It uses an event-time window and a committed projection checkpoint. For agreement registration and issued reports, see the [M2 guide](m2-agreements-reports.md).

## Run the workflow

Use the pinned Python environment and disposable PostgreSQL service from [development setup](../README.md#development-setup).

```sh
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
uv run --locked --extra server python tools/check_m1.py
```

The check starts a real HTTP server, registers endpoints and source scopes, sends the captured `START` and `COMPLETE`, and deliberately closes the client connection without reading the completion response. It restarts the service against the same database and verifies that replay returns the original receipt and that exactly one share and one undeclared finding remain. Each run uses a temporary schema and local credentials.

Use the separate locked Airflow environment from the [M0 guide](m0-contracts.md#reproduce-the-live-checks) to send real provider events directly to the service.

```sh
uv run --locked --extra server python tools/check_m1.py --airflow-python .venv-airflow/bin/python
```

## Run the API separately

Create a local auth JSON file with separate principals and secret tokens. The following is its development shape. Replace each token with a unique value generated for your environment.

```json
{
  "mode": "development",
  "principals": {
    "operator": {"permissions": ["registry:write", "diagnostics:read"]},
    "reader": {"permissions": ["graph:read"]},
    "producer": {"permissions": ["ingest:write"], "sourceId": "airflow-fixture"}
  },
  "tokens": {
    "replace-with-generated-operator-token": "operator",
    "replace-with-generated-reader-token": "reader",
    "replace-with-generated-producer-token": "producer"
  }
}
```

```sh
export GLINEAGE_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
export GLINEAGE_AUTH_FILE=/path/to/local-auth.json
export GLINEAGE_ENABLE_DEV_TOKENS=1
uv run --locked --extra server uvicorn glineage.api:from_env --factory --host 127.0.0.1 --port 8000
```

Leave Uvicorn running and open [the local service address](http://127.0.0.1:8000/) in your browser, or run this in a second terminal.

```sh
curl -fsS http://127.0.0.1:8000/
```

The service responds with `{"service":"GLineage","status":"ok"}`. The `/healthz` endpoint also provides a liveness check. For the full ingest-to-report test, run `tools/check_m1.py` as shown under [Run the workflow](#run-the-workflow).

For enterprise tokens, configure `mode` as `jwt`, set `issuer`, `audience` and the issuer's public `jwks`, and map verified subject IDs to `principals`. The verifier accepts RS256 signatures from configured signing keys and checks issuer, audience and expiration. Grant permissions and source bindings in the configuration. Reload the service to refresh issuer keys or grants. `GLINEAGE_DEFAULT_ENVIRONMENT` defaults to `production`. `GLINEAGE_MAX_EVENT_BYTES` defaults to 2 MiB. [PyJWT verification](https://pyjwt.readthedocs.io/en/stable/api.html#jwt.decode)

## API and ordering

The [OpenAPI contract](../contracts/openapi.yaml) describes the interface. M1 introduced `register_endpoint`, `register_mapping` and `register_source` at `/api/v1/registry/commands`. The [plain Airflow fixture](../conformance/plain-airflow.case.json) contains sample requests. Existing database installations apply the packaged migrations automatically at startup.

- Registry writes and ingest return a receipt after the ledger transaction commits. Concurrent transactions serialize on the ledger head. Rejected submissions have diagnostic receipts and a separate raw payload when within the size limit. An identical replay returns the original receipt without appending another ledger entry.
- A source can be scoped by job namespace and exact or prefix name, by registered job endpoint, or both. For a run, the first accepted update anchors the job identity, mapping checkpoint and source environment. Each dataset's identity is anchored on its first accepted appearance in that run. Reads use an exact mapping ahead of a prefix, or the longest matching prefix.
- The projector commits observation changes and its checkpoint together. Graph queries and report previews honor a requested `minCheckpoint`. If projection is still behind, `202` includes a suggested retry delay. A graph-list cursor belongs to its environment and continues after the last item of the previous page, even when the projection advances between pages. Each page reports the checkpoint it read.
- `GET /api/v1/evidence/{receiptId}` exposes accepted normalized evidence to a reader. For run events, `normalized` holds the fields the rules read and `original` holds the submitted event until raw retention removes it. `GET /api/v1/operator/diagnostics/{receiptId}` exposes raw diagnostic evidence to an authorized operator.

## Verification result

On 23 November 2026, all 88 pytest cases passed from a clean wheel against PostgreSQL 16.14. Both live HTTP checks passed from the same wheel. The first discarded the completion response before restarting the service. The second sent events from the pinned Airflow provider. Each produced one store-to-application observation and one undeclared finding, and replay returned the original receipt after restart. The Marquez compatibility regression, Compose validation and CI workflow lint also passed locally.
