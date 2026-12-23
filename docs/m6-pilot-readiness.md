# M6 · Pilot readiness runbook

**Status** Updated for `0.2.0` in M11: contracts, the classification list and people's sign-in. It now deploys `0.2.1`. The facet schemas are published. The pilot owner, Aegis Solutions Ltd, agreed part 1's values on 5 December 2026. The pilot's host, its page-load and rebuild targets, and deployment are open · 5 December 2026

This runbook takes GLineage from the M6 build to a connected pilot source. Work through the parts in order. Each part says who does it, what must be in place first, the exact commands, and what you should see. The [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#m6--pilot-readiness-and-release-gates) defines the milestone. [What M6 changed](#what-m6-changed) lists the code changes.

| Part | Who | Can it run now? |
| --- | --- | --- |
| [1 · Agree the pilot targets](#part-1--agree-the-pilot-targets) | Pilot owner | Agreed on 5 December 2026. The host, the page-load and rebuild targets, and the names of the producer and the monitor are still open. |
| [2 · Rehearse the pilot workload](#part-2--rehearse-the-pilot-workload) | You | Yes. With one service process, the pilot profile fails its budgets. |
| [3 · Rehearse the deployment](#part-3--rehearse-the-deployment) | You | Yes, with a throwaway issuer |
| [4 · Set up the token issuer](#part-4--set-up-the-token-issuer) | You | Yes |
| [5 · Deploy the service](#part-5--deploy-the-service) | You | After part 4. On this machine it needs only Docker. |
| [6 · Register the pilot](#part-6--register-the-pilot) | You | After part 5 |
| [7 · Connect the producer and the monitor](#part-7--connect-the-producer-and-the-monitor) | Pilot source team | After part 6. It needs a monitor that the pilot source team provides. |
| [8 · Confirm readiness](#part-8--confirm-readiness) | You | After part 7, then daily through the pilot |
| [9 · Remove expired raw submissions](#part-9--remove-expired-raw-submissions) | You | Daily through the pilot |
| [10 · Publish the facet schemas](#part-10--publish-the-facet-schemas) | Repository owner | Done on 3 December 2026. Run it again only for a new schema version. |
| [11 · Record the open decisions](#part-11--record-the-open-decisions) | Product owner | Open |

## Before you start

Run every command from the root of a GLineage checkout, on the commit you deploy. The readiness check compares the schemas the service serves with the files in your checkout, so a different commit fails it.

| Tool | Needed for | Check |
| --- | --- | --- |
| Git checkout of this repository | All parts | `git log -1 --oneline` shows the commit you deploy |
| uv 0.9 or later | All parts | `uv --version` |
| Docker with Compose | Parts 2, 3 and 5 | `docker compose version` |
| curl | Parts 3, 4 and 5 | `curl --version` |
| GitHub CLI, signed in to the repository | Part 10 | `gh auth status` |

If uv warns that `VIRTUAL_ENV` does not match the project environment, another virtual environment is active in your shell. The warning is harmless. Run `deactivate` to remove it.

Every command block runs as written, except in two places that need details only you have: the [server route](#on-a-server) in part 5 and [Use an enterprise issuer instead](#use-an-enterprise-issuer-instead), which you skip unless an identity team gives you an issuer. There, text in angle brackets, such as `<db host>`, goes in a file you edit, not in a command. Replace the whole placeholder, brackets included. A check after each edit prints any placeholder you missed.

Commands use these shell variables. Each part that needs them sets them.

| Variable | Meaning |
| --- | --- |
| `PILOT_DIR` | `~/glineage-pilot`, the folder for the pilot's signing key, auth file, tokens and command files. It is outside the repository. Part 3 uses a separate rehearsal folder. |
| `GLINEAGE_URL` | The service's base URL. Part 5 writes it to `$PILOT_DIR/pilot.env`. The CLI and the readiness check read it. |
| `GLINEAGE_OPERATOR_TOKEN` | A token for the operator subject |
| `GLINEAGE_READER_TOKEN` | A token for the reader subject |
| `GLINEAGE_PRODUCER_TOKEN` | A token for the producer subject |
| `GLINEAGE_MONITOR_TOKEN` | A token for the monitor subject |

The `glineage` CLI reads its token from `GLINEAGE_TOKEN`. Commands set it for the one call that needs it, as in `GLINEAGE_TOKEN="$GLINEAGE_OPERATOR_TOKEN" uv run --locked glineage operator status`.

## Part 1 · Agree the pilot targets

**Who** The pilot owner decides. You record the decision.

The pilot owner, Aegis Solutions Ltd, agreed every value below unchanged on 5 December 2026. The same values are in the `pilot` profile of [conformance/reference-workload.json](../conformance/reference-workload.json), which part 2 measures. Its status is `agreed`, so part 2 now passes only when the measurements meet these budgets. The pilot's host is still open. So are the page-load and rebuild targets that the [M11 plan](m11-pilot-validation-release-plan.md#decisions) added, and the names of the producer's deployment and the monitor, which the profile's `source` records.

### Pilot decisions

| Decision | Agreed value | Basis |
| --- | --- | --- |
| Representative source | An Airflow or Spark deployment that already emits OpenLineage with the `columnLineage` facet | M8 needs column evidence. Without it, attribute checks stay unknown on most edges. |
| Monitor | A monitor run by the pilot source team. It posts a checkpoint only after every delivery in the interval has a durable receipt. | The protocol in the [M4 guide](m4-coverage.md). Part 8 checks that it holds. |
| Pilot period | 28 days | Long enough to cover monthly cadences and one raw retention cycle |
| Peak workload | 2,400 runs over 60 datasets, 16 writers and 4 report readers, plus 240 transit handoffs | About ten times the local reference |
| Payload limit | 2 MiB per event | The current default of `GLINEAGE_MAX_EVENT_BYTES` |
| Raw retention | 30 days | Raw bodies exist for diagnosis. Normalized evidence keeps every field the rules read. Part 9 applies it. |
| Normalized retention | 395 days | One audit year plus a month. GLineage has no command that removes normalized evidence, so nothing enforces this yet. |
| Ingest latency | 95th percentile at or below 1 s | The local reference measured 86 ms on a laptop |
| Report latency | 95th percentile at or below 2 s | The local reference measured 40 ms. Phase 2 adds browser page loads in M11. |
| Projection and transit catch-up | Within 60 s of the end of a peak burst, with no lag left | The local reference's transit handoffs confirmed in 1.3 s |

### Record the decision

1. Send the table above to the pilot owner. Ask them to confirm or replace each value. Also ask them to identify the producer, meaning the deployment whose events GLineage will receive, and the monitor, meaning the process that will post checkpoints and the team that runs it.
2. When they agree, edit the `pilot` profile in `conformance/reference-workload.json`.
   - Set `status` to `"agreed"`.
   - Set `decision.agreedAt` to the date they agreed, such as `"2026-12-01"`.
   - Set `source.producer` to the producer's deployment and the `producer` URI its OpenLineage events carry, such as `"Finance Airflow cluster, https://github.com/apache/airflow/tree/providers-openlineage/2.21.0"`.
   - Set `source.monitor` to the monitor process and the team that runs it, such as `"Hourly checkpoint job, run by the data platform team"`.
   - No tool reads these two fields. They record which source the targets were agreed for. The repository is public, so record a deployment and a team here, never a person's name or email address.
   - Change any of `periodDays`, `runs`, `datasets`, `writers`, `reportReaders`, `transitHandoffs`, `limits`, `retention` or `budgets` that they changed.
   - When they agree the page-load and rebuild targets, add them to `budgets` as `pageP95Milliseconds`, `pageFirstOpenMilliseconds` and `rebuildSeconds`. The M11 plan proposes `2000`, `4000` and `1800`. Part 2's [long-ledger run](#page-loads-and-rebuild) checks them.
3. Update the table above to match, and commit both files together.
4. Run part 2 again. It now exits 0 only when the measurements meet the agreed budgets.

A profile with `status` set to `"agreed"` and no `decision.agreedAt` stops the measurement with `Agreed profile pilot must record when the pilot owner agreed it`.

## Part 2 · Rehearse the pilot workload

**Who** You. **Needs** Docker, and nothing else listening on ports 8088 and 55450.

This measures the packaged service on your machine under the pilot profile's workload. It runs against a disposable quickstart stack, not the pilot database, so it shows whether the build can carry the load and not how the pilot's database will perform.

1. Start a disposable quickstart stack.

   ```sh
   GLINEAGE_QUICKSTART_PROJECT=glineage-pilot-rehearsal GLINEAGE_QUICKSTART_DB_POOL_SIZE=20 ./quickstart
   ```

   It ends with `GLineage is ready on http://127.0.0.1:8088/`. `GLINEAGE_QUICKSTART_DB_POOL_SIZE=20` gives the service the 20 database connections that part 5 deploys with. Without it, the quickstart uses the service's default of 10, and that understates the pilot's ingest latency.

2. Run the pilot profile.

   ```sh
   GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55450/glineage \
     uv run --locked --extra server python tools/measure_m5.py --project glineage-pilot-rehearsal \
     --profile-name pilot --results pilot-rehearsal.json
   ```

3. Remove the stack and its data.

   ```sh
   docker compose -f compose.quickstart.yaml -p glineage-pilot-rehearsal down --volumes
   ```

The measurement prints its results as JSON, writes them to `pilot-rehearsal.json` and sets its exit status as follows.

| Last line | Exit status | Meaning |
| --- | --- | --- |
| `}`, the end of the JSON | 0 | Within the budgets, and the targets are agreed |
| `The pilot targets are proposed, not agreed, so this run cannot qualify the pilot` | 1 | Within the budgets, but part 1 is not done |
| `The pilot workload exceeded its budget` | 1 | A latency or catch-up budget was missed. Compare `p95Milliseconds` in `ingest` and `reports`, and `catchupSeconds` in `projection` and `transit`, with `profile.budgets`. |
| A Python traceback | 1 | The run did not finish. See below. |

**Current result: as written, part 2 does not pass the pilot profile.** Runs 1 to 4 were made on 25 November 2026 on an Apple silicon laptop with Docker Desktop. Runs 5 to 10 were made from 26 to 28 November 2026 on an Apple silicon laptop with OrbStack. Runs 1 to 6 used the quickstart's default of 10 connections. Run 7 is the first with the pilot's 20, as step 1 now sets. Runs 8 to 10 repeated run 7 with four Uvicorn workers, set through `WEB_CONCURRENCY`, as [the ingest latency report](m6-ingest-latency.md#how-to-reproduce) describes. `pilot-rehearsal.json` holds run 7.

| Run | Stack | Result |
| --- | --- | --- |
| 1 | Fresh | Stopped after 37 s. The server closed a connection without a response. |
| 2 | Same stack, after run 1 | Stopped. A request took longer than the 20 s client timeout. |
| 3 | Same stack, after run 2 | Stopped. Transit handoffs took longer than 60 s to confirm. |
| 4 | Fresh | Finished, over budget. Ingest p95 was 1,054 ms against 1,000 ms. Report p95 was 737 ms, projection caught up in 0.1 s and transit in 46 s. |
| 5 | Fresh | Finished, over budget. Ingest p95 was 1,172 ms. Report p95 was 787 ms, projection caught up in 0.02 s and transit in 46 s. |
| 6 | Fresh | Finished, over budget. Ingest p95 was 1,198 ms. Report p95 was 800 ms, projection caught up in 0.07 s and transit in 48 s. |
| 7 | Fresh, 20 connections | Finished, over budget. Ingest p95 was 6,007 ms. Report p95 was 722 ms, projection caught up in 0.02 s and transit in 42 s. |
| 8 | Fresh, 20 connections, 4 workers | Finished within budget, ending with the line for proposed targets. Ingest p95 was 574 ms. Report p95 was 540 ms, projection caught up in 0.01 s and transit in 23 s. |
| 9 | Fresh, 20 connections, 4 workers | Finished within budget, ending with the line for proposed targets. Ingest p95 was 763 ms. Report p95 was 306 ms, projection caught up in 0.01 s and transit in 24 s. |
| 10 | Fresh, 20 connections, 4 workers | Finished within budget, ending with the line for proposed targets. Ingest p95 was 195 ms. Report p95 was 472 ms, projection caught up in 0.01 s and transit in 25 s. |

Every finished run with one process missed the ingest budget, and transit used 42 to 48 s of its 60 s budget. Runs 8 to 10, with four workers, met every budget.

[Why pilot ingest misses its latency budget](m6-ingest-latency.md) explains the cause and the options. In brief:

- The service runs as one Python process, and the four report readers use nearly all of its one core.
- Ingest commits one event at a time under the ledger lock, and the event holding that lock waits for its share of the core.
- With 20 connections, more reports run at once than with 10. That is why run 7 is five times slower than run 6.
- Four Uvicorn worker processes spread the work across cores, and runs 8 to 10 met every budget. Part 5 deploys with four.
- With the same settings, ingest p95 was 574 ms, 763 ms and 195 ms in runs 8 to 10, so the margin under the budget varies widely. The report gives a possible cause, not yet tested.
- More workers do not make transit projection faster. The transit catch-up in runs 8 to 10 was shorter only because more of the projection happened while the handoffs were still being sent, before the clock starts. In runs 7 to 10, confirming the handoffs took 45 to 49 s from the first send.
- Confirm the report load with the pilot owner before choosing a fix.

The local reference profile passed on a fresh stack each time. Its ingest p95 was 86 ms on 25 November, 134 ms on 26 November and 90 ms with 20 connections on 27 November. Run straight after run 4 on the same stack, it failed its 15 s projection catch-up budget. Projection appeared to slow as the ledger grew, and a pilot ledger grows for 28 days. M11 found the cause and fixed it: live catch-up now takes the same time for each entry however long the ledger is, and a 28-day ledger rebuilt in under 14 minutes, as the [M11 plan](m11-pilot-validation-release-plan.md#work-plan) records.

To check that the stack itself works, run step 2 on a fresh stack with `--profile-name local-reference` in place of `--profile-name pilot`. Leave out `--results pilot-rehearsal.json`, so that the pilot results are kept. It exits 0.

### Page loads and rebuild

`measure_m5.py` checks the ingest, report and catch-up budgets. The page-load and rebuild targets need a ledger as long as the pilot period, which [tools/long_ledger.py](../tools/long_ledger.py) builds at the profile's rates. Once part 1 adds `pageP95Milliseconds`, `pageFirstOpenMilliseconds` or `rebuildSeconds` to the profile's `budgets`, the tool checks each of them.

It needs the disposable PostgreSQL service from [development setup](../README.md#development-setup). For the pages, it also needs the interface built and Playwright's browser installed, as the [M10 guide's end-to-end check](m10-browser-interface.md#run-the-end-to-end-check) does.

```sh
npm --prefix ui ci
npm --prefix ui run build
(cd ui && npx playwright install chromium)
GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage \
  uv run --locked --extra server python tools/long_ledger.py --hours 672 --reads 20 --browser 20 > long-ledger.json
```

`--hours 672` builds the pilot's 28 days. It prints its results as JSON, and `budgets` in them lists each check:

| `passed` | Meaning |
| --- | --- |
| `true` | Met. A first open counts loading the interface as well as the page. |
| `false` | Missed. The tool ends with `The pilot profile's long ledger exceeded a page-load or rebuild budget` and exits 1. |
| `null` | This run can't show it. The pages weren't timed, or the ledger is shorter than the pilot period, which can miss the rebuild budget but can't meet it. |

## Part 3 · Rehearse the deployment

**Who** You. **Needs** Docker, and nothing else listening on port 8000.

This runs parts 5 to 8 on your machine. It uses [tools/token_issuer.py](../tools/token_issuer.py), the issuer that part 4 sets up for the pilot, with a throwaway key and rehearsal settings. The tool creates a signing key, an auth file that trusts it, and tokens for the six pilot subjects. The registration files in [examples/pilot/](../examples/pilot/) describe a fictional Airflow source that reads warehouse tables, with a contract and an agreement for the table it reads. People sign in to the browser through a throwaway [Keycloak](https://www.keycloak.org/), as the pilot's self-hosted provider would. Use a new terminal, so that no variable from a real pilot is set.

**Also needs** Port 8080 free for Keycloak, and a browser.

1. Create a throwaway issuer and its auth file.

   ```sh
   export PILOT_DIR=~/glineage-pilot-rehearsal
   uv run --locked --extra server python tools/token_issuer.py init "$PILOT_DIR"
   ```

   It prints the path of `auth.json`.

2. Build the image, then start PostgreSQL and the service on a private Docker network.

   ```sh
   docker build -t glineage:0.2.1 .
   docker network create glineage-rehearsal
   docker run -d --name glineage-rehearsal-db --network glineage-rehearsal \
     -e POSTGRES_DB=glineage -e POSTGRES_USER=glineage -e POSTGRES_PASSWORD=glineage \
     postgres:16.14-alpine
   until docker exec glineage-rehearsal-db pg_isready -h 127.0.0.1 -U glineage -d glineage >/dev/null 2>&1; do sleep 1; done
   docker run -d --name glineage-rehearsal --network glineage-rehearsal -p 127.0.0.1:8000:8000 \
     -e GLINEAGE_DSN=postgresql://glineage:glineage@glineage-rehearsal-db:5432/glineage \
     -e GLINEAGE_AUTH_FILE=/etc/glineage/auth.json \
     -e GLINEAGE_DB_POOL_SIZE=20 \
     -e WEB_CONCURRENCY=4 \
     -v "$PILOT_DIR/auth.json:/etc/glineage/auth.json:ro" \
     glineage:0.2.1
   until curl -fs http://127.0.0.1:8000/readyz; do sleep 1; done; echo
   ```

   The last command prints `{"status":"ready"}`. The service runs four Uvicorn workers, as part 5 deploys it. If it keeps waiting for more than a minute, press Ctrl-C and read `docker logs glineage-rehearsal`.

3. Mint a token for each role.

   ```sh
   export GLINEAGE_URL=http://127.0.0.1:8000
   issue() { uv run --locked --extra server python tools/token_issuer.py token "$PILOT_DIR" "$@"; }
   export GLINEAGE_OPERATOR_TOKEN="$(issue pilot-operator)"
   export GLINEAGE_READER_TOKEN="$(issue pilot-reader)"
   export GLINEAGE_PRODUCER_TOKEN="$(issue pilot-producer)"
   export GLINEAGE_MONITOR_TOKEN="$(issue pilot-monitor)"
   export GLINEAGE_STEWARD_TOKEN="$(issue pilot-steward)"
   ```

   Each command also prints its token's expiry, 12 hours away.

4. Register the endpoints, mapping rules, source and monitoring scope.

   ```sh
   export GLINEAGE_TOKEN="$GLINEAGE_OPERATOR_TOKEN"
   uv run --locked glineage endpoint register examples/pilot/01-endpoint-provider.json
   uv run --locked glineage endpoint register examples/pilot/02-endpoint-consumer.json
   uv run --locked glineage endpoint map examples/pilot/03-map-datasets.json
   uv run --locked glineage endpoint map examples/pilot/04-map-jobs.json
   uv run --locked glineage source register examples/pilot/05-source.json
   uv run --locked glineage coverage register examples/pilot/06-scope.json
   unset GLINEAGE_TOKEN
   ```

   Each command prints a line such as `Receipt 544869be-9bcb-48ad-9e3a-acc206e70862 at checkpoint 1`. The ID differs every time, and the checkpoint rises from 1 to 6.

5. Register the orders table's contract, the classification list and the agreement, as the provider's steward. The agreement cites the contract and maps its dataset to the name the source reports.

   ```sh
   export GLINEAGE_TOKEN="$GLINEAGE_STEWARD_TOKEN"
   uv run --locked glineage contract register examples/pilot/07-contract.json --document examples/pilot/orders-contract.odcs.yaml
   uv run --locked glineage classification scale set examples/pilot/08-classification-list.json
   uv run --locked glineage agreement propose examples/pilot/09-proposal.json
   uv run --locked glineage agreement activate examples/pilot/10-activation.json
   unset GLINEAGE_TOKEN
   ```

   Each prints a receipt line, and the checkpoint rises from 7 to 10.

6. Send one run event as the producer, the way Airflow's HTTP transport does.

   ```sh
   curl -sS --fail-with-body -H "Authorization: Bearer $GLINEAGE_PRODUCER_TOKEN" -H "Content-Type: application/json" \
     --data-binary @examples/pilot/sample-event.json "$GLINEAGE_URL/api/v1/lineage"; echo
   ```

   It prints a JSON receipt with `"checkpoint":11`.

7. Attest a complete interval as the monitor.

   ```sh
   GLINEAGE_TOKEN="$GLINEAGE_MONITOR_TOKEN" uv run --locked glineage coverage checkpoint examples/pilot/checkpoint.json
   ```

   It prints a receipt line ending in `at checkpoint 12`.

8. Start Keycloak with the rehearsal's realm, and let GLineage trust it for people. [keycloak-realm.json](../examples/pilot/keycloak-realm.json) defines the interface's client, a group for each role and three throwaway users. `add-people` moves the auth file to its issuers form, keeps the pilot issuer's principals, and adds Keycloak's keys and the group grants in [people-groups.json](../examples/pilot/people-groups.json). The service reads its auth file at startup, so it restarts.

   ```sh
   docker run -d --name glineage-rehearsal-idp -p 127.0.0.1:8080:8080 \
     -v "$PWD/examples/pilot/keycloak-realm.json:/opt/keycloak/data/import/glineage-pilot.json:ro" \
     quay.io/keycloak/keycloak:26.8.2@sha256:7e66a96e4739239070aeaf72e4c5decf0f7f682cfc725b9f7ea2b336eaba38b3 \
     start-dev --import-realm --hostname http://127.0.0.1:8080
   until curl -fs http://127.0.0.1:8080/realms/glineage-pilot/.well-known/openid-configuration >/dev/null; do sleep 2; done
   uv run --locked --extra server python tools/token_issuer.py add-people "$PILOT_DIR" http://127.0.0.1:8080/realms/glineage-pilot
   docker restart glineage-rehearsal
   until curl -fs http://127.0.0.1:8000/readyz; do sleep 1; done; echo
   ```

   Keycloak takes up to a minute to start. `add-people` prints the auth file's path, and the last command prints `{"status":"ready"}`.

9. Sign in through the browser. Open `http://127.0.0.1:8000/ui/` and choose **Sign in with Pilot sign-in**. Sign in to Keycloak as `rehearsal-reader` with the password `rehearsal`. The interface shows **Reports**, **Graph**, **Agreements** and **Contracts**. **Contracts** lists `pilot-orders` 1.0.0, and **Agreements** lists `pilot-orders-reporting` as active. Choose **Sign out**. `rehearsal-issuer` also sees **Issue a report**, and `rehearsal-operator` sees only **Operations** and **Diagnostics**.

10. Run the readiness check.

    ```sh
    uv run --locked python tools/check_pilot.py --scope pilot-warehouse-reads \
      --sign-in http://127.0.0.1:8080/realms/glineage-pilot
    ```

    Every line starts with `pass` and the exit status is 0. The `contract check coverage` line counts the edges whose contract checks had observations in the last seven days, the report's default window. The sample event is older than that, so it counts none. On the pilot, it gives the share of edges where each check had evidence.

11. See the check catch a monitor that attested too early. This event happened inside the interval the monitor has already attested, so its arrival contradicts the checkpoint.

    ```sh
    curl -sS --fail-with-body -H "Authorization: Bearer $GLINEAGE_PRODUCER_TOKEN" -H "Content-Type: application/json" \
      --data-binary @examples/pilot/late-event.json "$GLINEAGE_URL/api/v1/lineage"; echo
    uv run --locked python tools/check_pilot.py --scope pilot-warehouse-reads
    ```

    The last line is now `FAIL  scope pilot-warehouse-reads attests after durable receipts` with `"late_delivery": 1`, and the exit status is 1. Projection runs in the background, so if the line still says `pass`, run the check again a few seconds later.

12. Remove the rehearsal.

    ```sh
    docker rm -f glineage-rehearsal glineage-rehearsal-db glineage-rehearsal-idp
    docker network rm glineage-rehearsal
    rm -rf "$PILOT_DIR"
    ```

## Part 4 · Set up the token issuer

**Who** You. **Needs** The same tools as part 3.

GLineage trusts one token issuer. It checks each token's signature against the public keys in its auth file, which it reads at startup. GLineage is experimental and has no enterprise issuer, so you run the issuer yourself with [tools/token_issuer.py](../tools/token_issuer.py), the tool part 3 used. It keeps a private signing key, writes the auth file that trusts the key, and mints a token for a role when you ask. The service verifies these tokens exactly as it would an enterprise issuer's. If an enterprise issuer becomes available later, [Use an enterprise issuer instead](#use-an-enterprise-issuer-instead), near the end of this runbook, replaces this part. Do not run it as well as this part.

1. Create the issuer.

   ```sh
   export PILOT_DIR=~/glineage-pilot
   uv run --locked --extra server python tools/token_issuer.py init "$PILOT_DIR" \
     --issuer glineage-pilot-issuer --audience glineage-pilot
   ```

   It prints the path of `$PILOT_DIR/auth.json`, and also writes `$PILOT_DIR/signing-key.pem`, which only you can read. Every token carries the issuer and audience names, and the service compares them with the auth file. They are labels, not addresses, so they need no host name. The registration templates in part 6 give the provider's endpoints the party `pilot-provider`, which `init` lets the provider steward act for. If you change that party in part 6, pass the same name to `init` with `--provider-party`.

   If the folder already holds a key or an auth file, `init` stops rather than replace it. If they are left from an earlier attempt and you have not handed out any of their tokens, remove both with `rm "$PILOT_DIR/signing-key.pem" "$PILOT_DIR/auth.json"`, then run `init` again.

2. Protect the signing key. Anyone who can read `signing-key.pem` can mint a token for any role.
   - Keep `$PILOT_DIR` on the machine where you mint tokens. Copy only `auth.json` to the service host.
   - Keep the folder out of the repository and out of synced folders such as Dropbox.
   - Back up `signing-key.pem` somewhere private. Without it you cannot mint tokens, and a new key means minting every token again.

3. Check the auth file. The command must print `auth file OK`.

   ```sh
   GLINEAGE_DSN=postgresql://unused GLINEAGE_AUTH_FILE="$PILOT_DIR/auth.json" \
     uv run --locked --extra server python -c 'from glineage.api import from_env; from_env(); print("auth file OK")'
   ```

### Mint tokens

Define this shell function in each terminal where you need tokens. It mints a token for the subject you name.

```sh
issue() { uv run --locked --extra server python tools/token_issuer.py token "$PILOT_DIR" "$@"; }
```

`issue pilot-operator` prints a token, and a second line, on standard error, gives its expiry. Tokens last 12 hours unless you add `--hours`, up to one year.

| Subject | Role | Lifetime | Used in |
| --- | --- | --- | --- |
| `pilot-operator` | Registers the pilot, reads status and diagnostics, removes raw submissions | 12 hours. Mint a new one each day. | Parts 6, 8 and 9 |
| `pilot-reader` | Reads the graph | 12 hours | Parts 6 and 8 |
| `pilot-producer` | Sends run events | 35 days (`--hours 840`) for Airflow. 12 hours for part 8. | Parts 7 and 8 |
| `pilot-monitor` | Posts checkpoints | 35 days (`--hours 840`) for the monitor | Part 7 |
| `pilot-steward` | Proposes and activates agreements, and registers contracts, for the provider party | 12 hours | Part 6, for agreements |
| `pilot-report-issuer` | Issues reports | 12 hours | When you issue reports |
| `pilot-harvester` | Sends a warehouse harvester's run events, checkpoints and gaps, for the `pilot-harvest` source | 35 days (`--hours 840`) for the harvester | Part 7, with a harvester |

Airflow, the monitor and a harvester each hold one fixed token, so theirs last the whole pilot. Mint them once, give them to the pilot source team over a private channel, and note when they expire. Mint replacements a few days before then.

### Rotate the key

Rotate the key if it may have been exposed, or to revoke every token at once.

```sh
uv run --locked --extra server python tools/token_issuer.py rotate "$PILOT_DIR"
```

Then restart the service with `docker restart glineage`. On the server route, first copy the new `auth.json` to `/etc/glineage/auth.json` on the host. Every earlier token is refused with `401` from then on, so mint new tokens for every role, and repeat part 7 for Airflow's and the monitor's.

## Part 5 · Deploy the service

**Who** You. **Needs** The auth file from part 4. Run part 4's check in step 3 again just before you start, and go on only if it prints `auth file OK`. A service started with a bad auth file never becomes ready, and its log repeats the error.

Choose where the service runs.

| Route | Choose it when | Needs |
| --- | --- | --- |
| [On this machine](#on-this-machine) | You have no server for GLineage. This suits an experimental pilot. | Docker, and nothing else listening on port 8000. Airflow and the monitor must run on this machine too, and it must be on while they run. |
| [On a server](#on-a-server) | You have a host for the service and a database for it | A host that runs containers. An empty PostgreSQL 16 database that accepts at least 80 connections, and a user that can create tables in it. A TLS endpoint, such as a load balancer or reverse proxy, that serves a host name and forwards to the container's port 8000. |

Both routes end by writing `$PILOT_DIR/pilot.env`, which holds the service's URL. Parts 6 to 9 read it. [Service settings](#service-settings) explains each setting the routes use.

### On this machine

Docker runs PostgreSQL and the service on a private network. PostgreSQL publishes no port, so only the service can reach it, and its password can stay fixed. The pilot's data lives in the `glineage-pilot-db` volume, which survives restarts of the containers and their removal.

1. Build the image, and create the network and the volume.

   ```sh
   export PILOT_DIR=~/glineage-pilot
   docker build -t glineage:0.2.1 .
   docker network create glineage-pilot
   docker volume create glineage-pilot-db
   ```

2. Start PostgreSQL, and wait until it accepts connections.

   ```sh
   docker run -d --name glineage-pilot-db --network glineage-pilot --restart unless-stopped \
     -e POSTGRES_DB=glineage -e POSTGRES_USER=glineage -e POSTGRES_PASSWORD=glineage \
     -v glineage-pilot-db:/var/lib/postgresql/data \
     postgres:16.14-alpine
   until docker exec glineage-pilot-db pg_isready -h 127.0.0.1 -U glineage -d glineage >/dev/null 2>&1; do sleep 1; done
   ```

3. Start the service, and record its URL.

   ```sh
   docker run -d --name glineage --network glineage-pilot --restart unless-stopped -p 127.0.0.1:8000:8000 \
     -e GLINEAGE_DSN=postgresql://glineage:glineage@glineage-pilot-db:5432/glineage \
     -e GLINEAGE_AUTH_FILE=/etc/glineage/auth.json \
     -e GLINEAGE_DEFAULT_ENVIRONMENT=production \
     -e GLINEAGE_MAX_EVENT_BYTES=2097152 \
     -e GLINEAGE_TRANSIT_WINDOW_SECONDS=86400 \
     -e GLINEAGE_DB_POOL_SIZE=20 \
     -e WEB_CONCURRENCY=4 \
     -v "$PILOT_DIR/auth.json:/etc/glineage/auth.json:ro" \
     glineage:0.2.1
   echo 'export GLINEAGE_URL=http://127.0.0.1:8000' > "$PILOT_DIR/pilot.env"
   ```

   The service listens only on this machine's loopback address, so it needs no TLS.

If a step's `docker run` reports that the container name is already in use, an earlier attempt left that container behind. Remove only the container that step names, then run that step again:

- Step 2 names `glineage-pilot-db`: run `docker rm -f glineage-pilot-db`.
- Step 3 names `glineage`: run `docker rm -f glineage`. Leave `glineage-pilot-db` running, since the service needs it.

Removing a container keeps the volume, so no data is lost. `docker network create` also reports an error when the network exists already, which is harmless.

Docker starts both containers again whenever it starts. To keep the pilot running after this machine restarts, turn on **Start Docker Desktop when you sign in to your computer** in Docker Desktop's settings.

Go on to [Check the service](#check-the-service).

### On a server

1. Build the image for the host, and push it to a registry the host can pull from. Add `--platform linux/amd64` when this machine and the host differ, such as an Apple silicon laptop and an x86 host.

   ```sh
   docker build -t glineage:0.2.1 .
   ```

2. Copy `$PILOT_DIR/auth.json` to `/etc/glineage/auth.json` on the host. Copy no other file from `$PILOT_DIR`. On the host, make the file readable by all with `chmod 644 /etc/glineage/auth.json`, because the service runs as another user inside its container.

3. On the host, create `/etc/glineage/glineage.env` containing these lines. In the first line, replace `<user>`, `<password>`, `<db host>` and `<database>` with the database's details. If the password contains characters such as `@`, `:` or `/`, percent-encode them.

   ```
   GLINEAGE_DSN=postgresql://<user>:<password>@<db host>:5432/<database>?sslmode=require
   GLINEAGE_AUTH_FILE=/etc/glineage/auth.json
   GLINEAGE_DEFAULT_ENVIRONMENT=production
   GLINEAGE_MAX_EVENT_BYTES=2097152
   GLINEAGE_TRANSIT_WINDOW_SECONDS=86400
   GLINEAGE_DB_POOL_SIZE=20
   WEB_CONCURRENCY=4
   ```

   Then protect the file, which holds the password, and check it. The `grep` must print nothing. If it prints a line, a placeholder is left in it.

   ```sh
   chmod 600 /etc/glineage/glineage.env
   grep -n '[<>]' /etc/glineage/glineage.env
   ```

4. On the host, start the service. Use the image name you pushed in step 1.

   ```sh
   docker run -d --name glineage --restart unless-stopped -p 127.0.0.1:8000:8000 \
     --env-file /etc/glineage/glineage.env \
     -v /etc/glineage/auth.json:/etc/glineage/auth.json:ro \
     glineage:0.2.1
   ```

   Point the TLS endpoint at port 8000. The service speaks plain HTTP, so do not expose port 8000 beyond the host.

5. Back on this machine, create `$PILOT_DIR/pilot.env` containing this line. Replace `<GLineage host>` with the host name that the TLS endpoint serves.

   ```
   export GLINEAGE_URL=https://<GLineage host>
   ```

   Check it. The `grep` must print nothing.

   ```sh
   grep -n '[<>]' "$PILOT_DIR/pilot.env"
   ```

### Sign people in

People sign in to the browser interface through an OpenID Connect provider, which the auth file trusts beside the pilot's token issuer. Use the enterprise provider if its team can register a client for GLineage in time. Otherwise run Keycloak beside the service, as part 3 rehearses. The [M10 guide](m10-browser-interface.md#the-identity-provider) lists what the provider needs.

**With the enterprise provider.** Ask its team for a public client with the authorization code flow and PKCE, with:
- the redirect URI `https://<GLineage host>/ui/callback`
- the web origin `https://<GLineage host>`
- access tokens for the audience `glineage`, with the person's groups in a `groups` claim
- one group for each role in [people-groups.json](../examples/pilot/people-groups.json), or your own group names in a copy of that file

**With Keycloak.** Run `quay.io/keycloak/keycloak:26.8.2`, pinned by digest as part 3 runs it, in production mode, `start` rather than `start-dev`. It needs its own HTTPS host name and its own PostgreSQL database. Import a copy of [keycloak-realm.json](../examples/pilot/keycloak-realm.json) with three changes:
- the redirect URI and web origin naming the GLineage host
- no `users` section
- the pilot's people added in Keycloak's administration console, each in the groups for their role

Keycloak's [server guide](https://www.keycloak.org/server/configuration-production) covers production mode.

Then add the provider to the auth file and restart the service. The command fetches the provider's signing keys, so run it again whenever the provider rotates them.

```sh
export PEOPLE_ISSUER="https://<provider host>/realms/glineage-pilot"   # the provider's issuer, exactly as its tokens carry it
uv run --locked --extra server python tools/token_issuer.py add-people "$PILOT_DIR" "$PEOPLE_ISSUER"
```

Copy `$PILOT_DIR/auth.json` to the service host again and restart the service. The file now uses the issuers form, and `token` and `rotate` keep working on it. Part 8's check confirms that the sign-in page offers the provider.

### Check the service

Run this on the machine where you mint tokens.

```sh
export PILOT_DIR=~/glineage-pilot
. "$PILOT_DIR/pilot.env"
until curl -fs "$GLINEAGE_URL/readyz"; do sleep 1; done; echo
curl -fsS "$GLINEAGE_URL/healthz"; echo
```

It prints `{"status":"ready"}` and then `{"status":"ok"}`. `/readyz` returns `503` with `starting` until the first projection, and with `projection_failing` after three failed projection batches in a row.

If it keeps waiting for more than a minute, press Ctrl-C and read the service's log with `docker logs glineage`, on the host for the server route. When a setting is wrong, each worker stops at once with one line that names the setting, such as `glineage: GLINEAGE_DB_POOL_SIZE must be an integer of at least 2, not '1'`. Uvicorn starts the worker again, so the line repeats. Meanwhile, the container keeps running without answering requests. Correct the setting, remove the container with `docker rm -f glineage`, and run the route's start step again.

### Service settings

| Variable | Required | Pilot value | Notes |
| --- | --- | --- | --- |
| `GLINEAGE_DSN` | Yes | The database's connection URL | Each startup applies any pending migrations. |
| `GLINEAGE_AUTH_FILE` | Yes | `/etc/glineage/auth.json` | The path inside the container where the auth file from part 4 is mounted read-only |
| `GLINEAGE_DEFAULT_ENVIRONMENT` | No | `production` | The environment that reads use when a request names none. It matches the `environment` in the registration files. |
| `GLINEAGE_MAX_EVENT_BYTES` | No | `2097152` | The agreed payload limit in bytes |
| `GLINEAGE_TRANSIT_WINDOW_SECONDS` | No | `86400` | The first startup records it in the database. A later startup with a different value stops with `transit_window_changed`. |
| `GLINEAGE_DB_POOL_SIZE` | No | `20` | At least the agreed writers plus report readers. Each worker has its own pool of this size. The minimum is 2. |
| `WEB_CONCURRENCY` | No | `4` | The number of Uvicorn worker processes. The default is 1. With one, the pilot workload misses its ingest budget, as [part 2](#part-2--rehearse-the-pilot-workload) records. The service can open up to `WEB_CONCURRENCY` times `GLINEAGE_DB_POOL_SIZE` connections, 80 for the pilot. |
| `GLINEAGE_HEARTBEAT_SECONDS`, `GLINEAGE_CADENCE_TOLERANCE`, `GLINEAGE_VOLUME_TOLERANCE`, `GLINEAGE_LOW_COVERAGE_THRESHOLD` | No | Leave unset | Defaults are 86400, 0.2, 0 and 0.8. |
| `GLINEAGE_WEBHOOKS_FILE` | No | Leave unset, unless a schedule notifies a target | A JSON file of webhook targets, mounted read-only as the auth file is. Each target has a name, an HTTPS URL and the path of a file holding its secret. A bad file stops startup. Without it, schedules still run, and their deliveries fail as unconfigured. See the [M15 guide](m15-policy-checks.md#webhooks). |

Never set `GLINEAGE_ENABLE_DEV_TOKENS`. It only matters for development auth files, and the pilot uses issuer tokens.

## Part 6 · Register the pilot

**Who** You, with the operator token. **Needs** The pilot's job namespace, its dataset namespaces and table names, and the endpoints and parties they belong to.

Run these lines in the terminal you use for parts 6 to 9. They read the service's URL from `pilot.env` and mint an operator token and a reader token. The tokens last 12 hours, so in a new terminal or on a later day, run all five lines again.

```sh
export PILOT_DIR=~/glineage-pilot
. "$PILOT_DIR/pilot.env"
issue() { uv run --locked --extra server python tools/token_issuer.py token "$PILOT_DIR" "$@"; }
export GLINEAGE_OPERATOR_TOKEN="$(issue pilot-operator)"
export GLINEAGE_READER_TOKEN="$(issue pilot-reader)"
```

GLineage accepts a producer's events only for jobs in its source's registered scope, and maps jobs and datasets to endpoints by rule. Copy the templates and edit them to describe the pilot.

```sh
cp -R examples/pilot "$PILOT_DIR/commands"
rm "$PILOT_DIR/commands/sample-event.json" "$PILOT_DIR/commands/late-event.json"
```

| File | Command | Change |
| --- | --- | --- |
| `01-endpoint-provider.json` | `register_endpoint` | `endpointId`, `endpointType` and `partyId` for the system that provides the data. Add one file per endpoint. |
| `02-endpoint-consumer.json` | `register_endpoint` | The same, for the system that consumes it |
| `03-map-datasets.json` | `register_mapping` | `namespace` and `name` as the source reports its datasets. A trailing `*` in `name` matches a prefix. Add one file per rule. |
| `04-map-jobs.json` | `register_mapping` | `namespace` is Airflow's `AIRFLOW__OPENLINEAGE__NAMESPACE`. `name` `*` maps every job in it to one endpoint. |
| `05-source.json` | `register_source` | `jobScopes` must cover every job the producer sends. |
| `06-scope.json` | `register_scope` | `dataset` and `endpointId` for what the monitor attests, and `effectiveFrom` set to the pilot's start |
| `checkpoint.json` | Coverage checkpoint | A template for the monitor in part 7. Do not register it. |

Each registration file needs a `commandId` that no other command has used. Keep `$PILOT_DIR/commands` under version control. Re-sending a file unchanged returns its original receipt, so the commands are safe to repeat.

Register the files in this order. A mapping rule must name a registered endpoint, and a scope must name a registered source and endpoint. Otherwise the command fails with `422 unknown_endpoint` or `422 unknown_source`.

```sh
export GLINEAGE_TOKEN="$GLINEAGE_OPERATOR_TOKEN"
uv run --locked glineage endpoint register "$PILOT_DIR/commands/01-endpoint-provider.json"
uv run --locked glineage endpoint register "$PILOT_DIR/commands/02-endpoint-consumer.json"
uv run --locked glineage endpoint map "$PILOT_DIR/commands/03-map-datasets.json"
uv run --locked glineage endpoint map "$PILOT_DIR/commands/04-map-jobs.json"
uv run --locked glineage source register "$PILOT_DIR/commands/05-source.json"
uv run --locked glineage coverage register "$PILOT_DIR/commands/06-scope.json"
unset GLINEAGE_TOKEN
```

**Check** Each command prints a line that starts with `Receipt` and ends with `at checkpoint` and a number. To list the registered endpoints, run `GLINEAGE_TOKEN="$GLINEAGE_READER_TOKEN" uv run --locked glineage graph endpoints`.

To change a registration later, edit the file and give it a new `commandId`. Re-sending a changed file with its old `commandId` fails with `409 command_conflict`.

**Contracts, the classification list and agreements.** The provider's steward registers these with a steward token. The rehearsal's files show each one:

| File | Command | Change |
| --- | --- | --- |
| `07-contract.json` with `orders-contract.odcs.yaml` | `register_contract` | The provider's ODCS contract document and its `type`, `id` and `version`. Add one pair per contract version. The [M7 guide](m7-contracts.md) explains them. |
| `08-classification-list.json` | `set_classification_scale` | The pilot's classification labels, lowest first. The [M9 guide](m9-classification-adoption.md#set-the-classification-list) explains it. |
| `09-proposal.json` | `propose_agreement` | The agreement: its endpoints, selectors, `permittedAttributes` and `contractRefs`. A mapping in `contractRefs` names the contract dataset for each observed dataset, where the contract's servers don't derive the same name. The [M8 guide](m8-contract-checks.md) explains the checks they drive. |
| `10-activation.json` | `activate_agreement` | The same agreement and revision, and when it takes effect |

```sh
export GLINEAGE_TOKEN="$(issue pilot-steward)"
uv run --locked glineage contract register "$PILOT_DIR/commands/07-contract.json" --document "$PILOT_DIR/commands/orders-contract.odcs.yaml"
uv run --locked glineage classification scale set "$PILOT_DIR/commands/08-classification-list.json"
uv run --locked glineage agreement propose "$PILOT_DIR/commands/09-proposal.json"
uv run --locked glineage agreement activate "$PILOT_DIR/commands/10-activation.json"
unset GLINEAGE_TOKEN
```

Register a contract before the agreement that cites it, so the mapping's contract dataset is checked when the agreement is proposed. The [M2 guide](m2-agreements-reports.md) explains agreements.

## Part 7 · Connect the producer and the monitor

**Who** You mint two tokens. The pilot source team configures Airflow and runs the monitor. If you run Airflow and the monitor yourself, you are the pilot source team.

1. In a terminal set up as in part 6, mint a token for Airflow and one for the monitor. Each lasts 35 days, which covers the 28-day pilot. Each goes into a file in `$PILOT_DIR` that only you can read, and each command prints its token's expiry. Note both expiry dates.

   ```sh
   (umask 077
    issue pilot-producer --hours 840 > "$PILOT_DIR/producer.token"
    issue pilot-monitor --hours 840 > "$PILOT_DIR/monitor.token")
   ```

2. Choose the URL at which Airflow reaches GLineage, and set it.

   | Route in part 5 | Where Airflow runs | Run |
   | --- | --- | --- |
   | On a server | Anywhere that can reach the TLS endpoint | `AIRFLOW_LINEAGE_URL="$GLINEAGE_URL"` |
   | On this machine | On this machine, in Docker | `AIRFLOW_LINEAGE_URL=http://host.docker.internal:8000` |
   | On this machine | On this machine, outside Docker | `AIRFLOW_LINEAGE_URL=http://127.0.0.1:8000` |

3. Write Airflow's two OpenLineage settings to `$PILOT_DIR/airflow.env`, with the producer token in them.

   ```sh
   (umask 077; printf '%s\n' 'AIRFLOW__OPENLINEAGE__NAMESPACE=pilot-airflow' \
     "AIRFLOW__OPENLINEAGE__TRANSPORT={\"type\": \"http\", \"url\": \"${AIRFLOW_LINEAGE_URL:?Set it as step 2 says}\", \"endpoint\": \"api/v1/lineage\", \"auth\": {\"type\": \"api_key\", \"apiKey\": \"$(cat "$PILOT_DIR/producer.token")\"}}" \
     > "$PILOT_DIR/airflow.env")
   ```

   If you changed the job namespace in `05-source.json` in part 6, edit `pilot-airflow` in the file to match.

4. Give the pilot source team `airflow.env` and `monitor.token` over a private channel, with the expiry dates.

### Producer

Load `airflow.env` into the environment of Airflow's scheduler and workers, and restart them. It is in Docker's environment file format: with Docker Compose, add it to each Airflow service under `env_file`, and with `docker run`, pass `--env-file`. Outside Docker, export each line, with the value of `AIRFLOW__OPENLINEAGE__TRANSPORT` in single quotes. The provider sends `apiKey` as a bearer token.

When the producer token expires, GLineage refuses Airflow's events with `401`. A few days before its expiry, repeat steps 1 to 4 and restart Airflow. With an enterprise issuer, agree instead how Airflow gets fresh tokens, as [Use an enterprise issuer instead](#use-an-enterprise-issuer-instead) describes.

**Check** Trigger one DAG run that reads or writes a registered dataset. Then confirm that `ingest.accepted` went up and `ingest.rejected` did not.

```sh
GLINEAGE_TOKEN="$GLINEAGE_OPERATOR_TOKEN" uv run --locked glineage --json operator status
```

If `ingest.rejected` went up, look for the failed OpenLineage request in the Airflow task log. A rejection response holds a `code`, which [Troubleshooting](#troubleshooting) explains, and a `receiptId` for the stored diagnostic.

**Hand-offs through a transit store.** Where the pilot hands data on through a registered transit endpoint, such as a file drop, have both sides name each delivery. The writer's output and the reader's input then carry the same `deliveryId` in their `glineage_share` facet.
- **Put the ID on every event that lists the dataset.** If any event about the dataset lacks it, the delivery pairs by time instead: with every other hand-off on that dataset within the transit window, one day by default.
- **Why it matters.** Pairing by time makes a pairing inferred rather than confirmed. It also makes projection derive the hand-off with all the others in the window, which is slow at the pilot's volume.

### Monitor

GLineage does not include a monitor for Airflow. The pilot source team runs one, using the monitor token. For each interval it attests, the monitor must do the following.

1. Wait until every delivery in the interval has a durable GLineage receipt: an HTTP 200 or 201 response with a `receiptId`.
2. Report a known gap with `glineage coverage gap` before attesting past it.
3. Post the checkpoint. A monitor in a shell does it like this, with `CHECKPOINT_FILE` set to the path of that interval's checkpoint file.

   ```sh
   GLINEAGE_TOKEN="$(cat "$PILOT_DIR/monitor.token")" uv run --locked glineage coverage checkpoint "$CHECKPOINT_FILE"
   ```

Each checkpoint file needs its own `commandId`, the `scopeId` from `06-scope.json` and an interval. Intervals are half-open, so `end` is excluded. [examples/pilot/checkpoint.json](../examples/pilot/checkpoint.json) shows the shape, and the [M4 guide](m4-coverage.md) covers heartbeats, gaps and repairs.

Airflow's transport does not pass receipts back to the DAG, so step 1 needs a design of its own. Agree it with the pilot source team before the pilot starts. Part 8 shows whether it holds.

A consumer that sends no events, such as a dashboard over a warehouse, can be covered by a harvester instead, which is a monitor GLineage includes. It reads the warehouse's access history under a principal of its own, as the [M16 guide](m16-harvesters.md) describes, and the [auth example](../examples/pilot-auth.example.json) has its principal, `pilot-harvester` once the token issuer writes it.

## Part 8 · Confirm readiness

**Who** You. **Needs** A terminal set up as in part 6.

The first line mints a 12-hour producer token for the check, separate from Airflow's. If you changed the `scopeId` in `06-scope.json`, put yours in place of `pilot-warehouse-reads`.

```sh
export GLINEAGE_PRODUCER_TOKEN="$(issue pilot-producer)"
uv run --locked python tools/check_pilot.py --scope pilot-warehouse-reads --sign-in "$PEOPLE_ISSUER" \
  --results "$PILOT_DIR/pilot-check.json"
```

Repeat `--scope` for each registered scope. `PEOPLE_ISSUER` is the provider that signs people in, from [Sign people in](#sign-people-in). The check only reads. It needs `GLINEAGE_OPERATOR_TOKEN`. When `GLINEAGE_READER_TOKEN` and `GLINEAGE_PRODUCER_TOKEN` are set, it also checks that each role is limited to its grants. With the reader token, it previews a report and checks the contract work. It prints one line per check and exits 0 only when every line starts with `pass`.

| Check | A failure means |
| --- | --- |
| `readiness` | `/readyz` is not ready. See part 5. |
| `schema /spec/…` | The service serves different schema bytes from your checkout. Check out the deployed commit. |
| `anonymous reads refused` | A read succeeded without a token. Stop and check the auth file's `mode`. |
| `operator status` | The operator token was refused. See [Troubleshooting](#troubleshooting). |
| `projector` | Projection is not running. `lastError` gives the reason. |
| `reader grants`, `producer cannot read the graph` | A role holds more permissions than it should. Correct `principals` in the auth file and restart. |
| `scope … registered` | A scope from `--scope` is missing. Repeat part 6. |
| `interface served with its policy` | `/ui/` isn't served with its Content Security Policy. Check that the image was built from this checkout. |
| `no local sign-in` | The service runs with development tokens. Remove `GLINEAGE_ENABLE_DEV_TOKENS` and restart. |
| `sign-in offers …` | The auth file doesn't offer people's provider. Run `add-people` again, as [Sign people in](#sign-people-in) shows, and restart. |
| `classification list set` | No classification list is set, so rows can't rank by classification. Set it as part 6 shows. |
| `cited contracts registered` | An agreement cites a contract that isn't registered. The detail names it. Register it as part 6 shows. |
| `contract check coverage` | Never fails. It counts the edges whose schema and attribute checks had evidence, and names the reasons where they hadn't, such as `no_column_evidence`. Few evaluated edges mean the pilot source sends too little schema or column evidence. |
| `scope … attests after durable receipts` | A delivery arrived after the monitor attested its interval, so the monitor attested too early. Fix the monitor, then repair the invalidation as the [M4 guide](m4-coverage.md) describes. A repair does not clear this check: it reports whether the monitor ever attested early, so it keeps failing for that scope. |

Run the check once after part 7, then daily through the pilot. A pass on every day of the pilot confirms that the monitor attests only after durable receipts.

## Part 9 · Remove expired raw submissions

**Who** You, with the operator token from part 6, which holds `evidence:retain`. Mint a new one if it is more than 12 hours old.

Raw request bodies are kept for diagnosis only. Each day, remove those received more than 30 days ago, or the agreed raw retention.

```sh
BEFORE="$(date -u -v-30d +%Y-%m-%dT%H:%M:%SZ)"                    # macOS
BEFORE="$(date -u -d '30 days ago' +%Y-%m-%dT%H:%M:%SZ)"           # Linux
GLINEAGE_TOKEN="$GLINEAGE_OPERATOR_TOKEN" uv run --locked glineage operator reduce-raw --before "$BEFORE"
```

Run only the `BEFORE` line for your system. The last command prints the number of raw bodies removed, as `"removed": 120`. Normalized evidence is kept.

## Part 10 · Publish the facet schemas

**Who** The repository owner.

This part was done on 3 December 2026. The repository became public with `0.2.0`, Pages publishes from GitHub Actions, and `verify` reports both identities as published. Run steps 2 and 3 again only when a new schema version is added.

1. Enable GitHub Pages. In the repository's **Settings → Pages**, set **Build and deployment → Source** to **GitHub Actions**. Pages for a private repository needs a paid GitHub plan. The alternative is making the repository public. The schema site is public either way.
2. Run the publishing workflow and wait for it to finish.

   ```sh
   gh workflow run schemas.yml --ref main
   sleep 5
   gh run watch --exit-status "$(gh run list --workflow schemas.yml --limit 1 --json databaseId --jq '.[0].databaseId')"
   ```

   The watch ends with the run's result and exits 0 on success. The workflow refuses to deploy if a live identity differs from the packaged schema.

3. Check that every identity is live and unchanged.

   ```sh
   uv run --locked python tools/publish_schemas.py verify
   ```

   It prints a `published` line for each identity under the canonical host that is live and unchanged, such as facet schema `0-2-0` and conformance case schema 1, and exits 0. `0-1-0` keeps its draft identity, so `verify` does not check it. Allow a few minutes after the first deployment. An `unpublished` line means the identity is not live yet. A version added since the last publication, such as facet schema `0-3-0` and case schema 2 from M16, is unpublished until this part runs again.

**Package names.** Both are claimed. [`glineage`](https://pypi.org/project/glineage/) on PyPI was claimed by `0.2.0rc1`, and `ghcr.io/arrufus/glineage` by `0.2.0`. CI published both, through PyPI trusted publishing and the GitHub token.

## Part 11 · Record the open decisions

| Decision | Recommendation | Owner |
| --- | --- | --- |
| Pilot source, workload, retention and targets | Decided on 5 December 2026: Aegis Solutions Ltd agreed part 1's values unchanged | Pilot owner |
| The pilot's host, and its page-load and rebuild targets | Page loads within 2 s at p95, or 4 s on a first open, and a rebuild of the pilot's ledger within 30 minutes, as the M11 plan proposes | Pilot owner |
| The producer and the monitor | Name the deployment whose events GLineage receives and the `producer` URI they carry, and the monitor process and the team that runs it. Part 1 records them in the profile's `source`. | Pilot owner |
| How the monitor confirms receipts | Agree the design in part 7 before the pilot period starts. | Pilot source team |
| The maintainer for `0.2.x` | Decided on 3 December 2026: Rotimi Ademola, named in the README | Product owner |

Record each decision in this table and in the [Phase 2 plan](../GLineage%20Phase%202%20Plan.md).

Decided on 1 December 2026, as the [M11 plan](m11-pilot-validation-release-plan.md#decisions) records:
- **Pages and package names.** The repository becomes public at 0.2.0, which enables Pages without a paid plan. The package is `glineage` on PyPI and the image `ghcr.io/arrufus/glineage`, claimed in M11 before the pilot. If the pilot's events carry GLineage facets, the schemas are published before the pilot starts.
- **The OpenLineage community review.** After the pilot validates, with its evidence of the facets in use, and no later than 0.2.0. Replaced on 5 December 2026: the facets stay GLineage's own custom facets, and are proposed for promotion once the pilot and adopters show them in use, as the [Phase 2 plan](../GLineage%20Phase%202%20Plan.md#m11--pilot-validation-and-release-020) records.
- **Sustainability.** 0.2.x receives security and correctness fixes for six months.

Decided on 26 November 2026: while GLineage is experimental, the pilot runs its own token issuer, as part 4 describes. The service verifies its tokens as it would an enterprise issuer's, so moving to one later changes only the auth file.

## Use an enterprise issuer instead

Skip this section unless an identity team gives GLineage an issuer. It replaces `init` in part 4 and is not an extra step: if you ran `init`, this section would overwrite the auth file that trusts your signing key. Everything else in the runbook stays the same, except that later parts take tokens from the enterprise issuer instead of from `issue`.

1. Ask the identity team for the issuer as tokens carry it in `iss`, an audience for GLineage as tokens carry it in `aud`, the issuer's JWKS URL, and one subject (`sub`) for each of the six roles. Also ask how each client gets fresh tokens. Tokens must be signed with RS256, carry the signing key's `kid` in their header, and include `sub`, `iss`, `aud` and `exp`.
2. Copy the template. The command stops without copying if `auth.json` exists already. If that file came from `init` and you are moving to the enterprise issuer, move it out of the folder first.

   ```sh
   export PILOT_DIR=~/glineage-pilot
   mkdir -p "$PILOT_DIR"
   if [ -e "$PILOT_DIR/auth.json" ]; then echo "Stopped: $PILOT_DIR/auth.json exists already"; else cp examples/pilot-auth.example.json "$PILOT_DIR/auth.json" && chmod 644 "$PILOT_DIR/auth.json"; fi
   ```

   Then download the issuer's public keys from the JWKS URL the identity team gave you, and save them as `$PILOT_DIR/jwks.json`. With curl, run `curl -fsS -o "$PILOT_DIR/jwks.json"` followed by the URL in quotes.

3. Edit `$PILOT_DIR/auth.json`. Set `issuer` and `audience`. Replace the `jwks` value with the whole contents of `jwks.json`. Replace each `REPLACE with the … subject` name with that role's subject, and `REPLACE with the provider party` with the provider's `partyId`.
4. Check it. `grep -n REPLACE "$PILOT_DIR/auth.json"` must print nothing, and the command in [step 3 of part 4](#part-4--set-up-the-token-issuer) must print `auth file OK`. The service starts even with a placeholder subject left in, so the `grep` is the only check for those.

Enterprise tokens usually last an hour, which breaks Airflow's fixed token in part 7. Agree with the identity team either a producer token that lasts the pilot, or a custom token provider in the OpenLineage client that fetches fresh tokens. When the issuer rotates its keys, download `jwks.json` again, update the file and restart the service.

## Troubleshooting

| Response or message | Cause | Fix |
| --- | --- | --- |
| `401 invalid_credentials` | The token has expired, was minted before the key was rotated, or does not match the auth file's `iss`, `aud` or keys | Mint a new token with `issue`. With an enterprise issuer, compare the token's claims with the auth file. The command below prints them without verifying the token. |
| `403 forbidden`, `The principal has no configured grants` | The token's `sub` is not a principal in the auth file. With an enterprise issuer, a placeholder subject may be left in. | Add the subject, or correct the placeholder. |
| `403 forbidden`, `lacks the required permission` | The principal lacks the permission for this call | Grant it in the auth file and restart. |
| `403 source_unbound` | The producer or monitor principal has no `sourceId` | Add `"sourceId": "pilot-source"` to it. |
| `403 source_unregistered` | The source in the token's grant is not registered | Register `05-source.json`. |
| `403 job_out_of_scope` | The event's job namespace or name is outside `jobScopes` | Fix `AIRFLOW__OPENLINEAGE__NAMESPACE`, or widen `jobScopes` with a new `commandId`. |
| `409 command_conflict` | A changed file was sent with a used `commandId` | Give the changed command a new `commandId`. |
| `422 unknown_endpoint` or `422 unknown_source` | A mapping rule or scope names something not yet registered | Register the files in the order given in part 6. |
| `403 scope_forbidden` | The monitor's `sourceId` differs from the scope's | Make `sourceId` the same in the auth file and `06-scope.json`. |
| `422 coverage_out_of_scope` | The checkpoint interval falls outside the scope's effective period | Start intervals at or after the scope's `effectiveFrom`. |
| `413 payload_too_large` | An event exceeds `GLINEAGE_MAX_EVENT_BYTES` | Raise the limit if the pilot owner agrees. |
| `422 invalid_facet` | A GLineage facet names an unknown schema version or breaks its schema | Use `0-3-0`, `0-2-0` or `0-1-0` facets. A read count needs `0-3-0`. |
| `glineage: Invalid authentication configuration: Invalid JSON Web Key Set` at startup | The auth file's `jwks` holds no usable key. If you run your own issuer, something replaced the file after `init`, such as the template copy in [Use an enterprise issuer instead](#use-an-enterprise-issuer-instead). | Remove `signing-key.pem` and `auth.json` from `$PILOT_DIR`, run part 4 again, and mint every token again. Then remove the container with `docker rm -f glineage` and run the start step of your part 5 route again. |
| `glineage: Invalid authentication configuration …` at startup | The auth file is invalid. The message names the field. | Correct the field, then repeat the part 4 check. |
| `glineage: Cannot read GLINEAGE_AUTH_FILE: Permission denied` | User 10001 cannot read the mounted file | `chmod 644` the file. |
| `transit_window_changed` at startup | `GLINEAGE_TRANSIT_WINDOW_SECONDS` differs from the value recorded at first startup | Restore the recorded value, which the error gives. |

To read a token's claims, run this. It reads Airflow's token. For another token, put it in place of `"$(cat "$PILOT_DIR/producer.token")"`, in single quotes.

```sh
uv run --locked --extra server python -c 'import jwt, sys; t = sys.argv[1]; print(jwt.get_unverified_header(t)); print(jwt.decode(t, options={"verify_signature": False}))' "$(cat "$PILOT_DIR/producer.token")"
```

To read the stored diagnostic for a rejected event, including the body as received, set `RECEIPT_ID` to the `receiptId` from the rejection response, such as `RECEIPT_ID=544869be-9bcb-48ad-9e3a-acc206e70862`, and run this.

```sh
GLINEAGE_TOKEN="$GLINEAGE_OPERATOR_TOKEN" uv run --locked glineage operator diagnostic "${RECEIPT_ID:?Set RECEIPT_ID first}"
```

## Facet schema identity

The facet schemas have a canonical identity on GitHub Pages under the repository owner.

| Version | Identity | Status |
| --- | --- | --- |
| `0-3-0` | `https://arrufus.github.io/glineage/spec/facets/0-3-0/GLineageFacets.json` | Current, from M16. It adds the share facet's `readCount`. The Python helper emits it only for a facet with a read count. |
| `0-2-0` | `https://arrufus.github.io/glineage/spec/facets/0-2-0/GLineageFacets.json` | Current. The Python helper emits it for every facet without a read count, so its events are accepted by `0.2.x` services. |
| `0-1-0` | `https://schemas.glineage.example/spec/facets/0-1-0/GLineageFacets.json` | Draft. Accepted at ingest throughout the 0.2.x releases. |

`0-3-0` is `0-2-0` with one more optional field, so a producer moves to it only when it sends a read count, and ingest accepts all three versions, in one event if need be. `0-2-0` republishes the `0-1-0` definitions unchanged under the canonical identity. Events already in a ledger keep the draft identity, and replay never revalidates them. Ingest accepts both identities until at least 0.3.0, whose release notes will announce the end of the transition. A facet that names any other version is refused with `invalid_facet`.

The service serves every accepted version at `/spec/facets/{version}/GLineageFacets.json`. The conformance case schema moved to `https://arrufus.github.io/glineage/spec/conformance/1/Case.json`, since it had never been published under the placeholder host.

A published version never changes. The test suite pins each schema file's SHA-256 digest, so any change means adding a new version. Pages identities sit under the personal account, so that site must keep serving them if the repository later moves to an organisation.

## What M6 changed

M6 closed the nine low-severity findings from the [M5 code review](m5-code-review.md), bounded transit path enumeration, moved the facet schemas to a canonical identity, and added the pilot profile, the readiness check and this runbook.

### Review findings closed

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

The eleven permissions are `agreement:write`, `coverage:write`, `diagnostics:read`, `evidence:correct`, `evidence:retain`, `graph:read`, `ingest:write`, `operator:read`, `projection:rebuild`, `registry:write` and `report:issue`.

### Verification

All 246 tests pass against PostgreSQL 16.14. Thirty-two are new in M6: 30 in `tests/test_m6_readiness.py` and two CLI tests. Two of them keep the token issuer and the `examples/pilot` templates valid. The service checks `check_m1` to `check_m4` pass. With a single worker, a pool size of `1` stops Uvicorn with the one-line message above and exit status 1. The schema site builds byte-identical copies of the published identities. Part 3 was run as written on 25 November 2026, and every step gave the output stated. On 26 November 2026, parts 4 to 8 were run on the on-this-machine route, with only the folder, the container names and the port changed, and every step gave the output stated. A container using `airflow.env` sent an event through `host.docker.internal`, and a service started from a server-route environment file became ready. Later that day, parts 2 to 9 were run end to end as written, with the key rotation and both troubleshooting commands, and every step gave the output stated. Part 2 exceeded its budget, as its results table records. On 27 November 2026, part 2 was run again as written, with 20 connections. It gave run 7, and the local reference check after it exited 0. Run 8 repeated part 2 with four Uvicorn workers. The same day, part 5's on-this-machine route was run with `WEB_CONCURRENCY=4`, with only the folder, the container names and the port changed. The service started four workers and became ready. It answered operator calls, and after `docker restart` it became ready again. With a missing auth file, each worker logged its one-line message and was started again, and the container kept running. Part 3 was then run as written with four workers, and every step gave the output stated. Run 9 repeated run 8 later that day, and run 10 repeated it on 28 November 2026.

```sh
GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage uv run --locked --extra server pytest -ra
uv run --locked python tools/publish_schemas.py build --out "$(mktemp -d)/schema-site"
```
