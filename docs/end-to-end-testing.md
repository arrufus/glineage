# Testing GLineage end to end

This guide takes a team through testing GLineage from a clean checkout to a working deployment, in three parts:

1. **Automated qualification.** Run the test suite and every end-to-end check that CI runs, first against the package and then against the image. This takes about 40 minutes and needs no judgement: everything passes or it doesn't.
2. **A hands-on walkthrough.** Build one deployment and play out a story in which each role does its job: an operator, two stewards, a governance reviewer, a pipeline, a monitor, a warehouse harvester and an application. Each step says what to run, what you should see and which test it records. It takes about two hours.
3. **Scale, optional.** Generate a 28-day ledger and time reports, registers and pages against their budgets.

It tests `main`. Discovery, stewardship in the browser, registers, policies, schedules and harvesters came after `0.2.1` and aren't released yet. So you build GLineage from the repository, and `glineage --version` still prints `0.2.1`. The hands-on part was run as written on commit `dfbd3c5`, on 29 December 2026.

## Who does what

The parts don't depend on each other, so two people can run them at once.

| Part | Who | Needs |
| --- | --- | --- |
| 1 · Automated qualification | An engineer | A terminal, Docker, uv and Node |
| 2 · Hands-on walkthrough | A tester, or a tester and a second person playing the stewards in the browser | A terminal, Docker, Python 3.12 or later, and a browser |
| 3 · Scale | An engineer, on a quiet machine | As for part 1, and about an hour |

Record each test's result as you go, in a sheet like the one in [recording results](#recording-results).

## Before you start

| You need | Version | Check it with |
| --- | --- | --- |
| Git, and Docker with Compose | Docker Desktop, OrbStack, or Docker Engine with its Compose plugin | `docker compose version` |
| Python | 3.12 or later, for part 2's command-line tool | `python3 --version` |
| uv | 0.9.27, the version the lock file was made with, for parts 1 and 3 | `uvx --from uv==0.9.27 uv --version` |
| Node.js | 26.14.0, as `ui/.nvmrc` names it, for parts 1 and 3 | `node --version` |
| `curl` | Any | `curl --version` |

The parts use these ports on `127.0.0.1`. Stop anything else that uses them, such as the quickstart sample, before you start.

| Port | Used by |
| --- | --- |
| 55432 | Part 1's test database |
| 8088 and 55450 | Part 1's image tests, which start the quickstart under its own project name |
| 8000 | Part 2's deployment |

Clone the repository once, and run every part from that clone:

```sh
git clone https://github.com/arrufus/glineage.git
cd glineage
git log -1 --format='%h %s'
```

Write the commit in your results. Every result belongs to one commit.

## Part 1 · Automated qualification

CI runs this part on every push, in two jobs. **Service** tests the package, and **compatibility** tests the image that the quickstart builds. The steps below run the same commands on your machine. The workflow is [.github/workflows/ci.yml](../.github/workflows/ci.yml).

### 1.1 · Build and start the test database

```sh
alias uv='uvx --from uv==0.9.27 uv'
npm --prefix ui ci
npm --prefix ui run build
uv sync --locked --extra server
docker compose up -d --wait postgres
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage
```

`npm run build` fails if the interface's API types are out of date with the OpenAPI contract, so a pass here is a test too. The database keeps its data in memory, and every test and check makes a disposable schema of its own.

### 1.2 · The test suite

```sh
.venv/bin/python -m pytest -ra
```

**Expect** no failures and one skip, the live Snowflake test, which runs only when `GLINEAGE_SNOWFLAKE_CONFIG` names an account. At `dfbd3c5`, the suite passed 1,056 tests in about 3.5 minutes on a laptop. Record the counts.

### 1.3 · The end-to-end checks

Each milestone has a check that runs its acceptance criteria end to end, through the installed command-line tool and the HTTP API, on a real service. Each prints its scenes and ends with a line saying it passed. Run them in this order, which is CI's:

```sh
for check in m1 m2 m3 m4 m7 m8 m9 m12; do
  .venv/bin/python tools/check_$check.py || { echo "check_$check failed"; break; }
done
```

The browser checks need Chromium for Playwright:

```sh
(cd ui && npx playwright install chromium)
for check in m10 m13 m14 m15 m16; do
  .venv/bin/python tools/check_$check.py || { echo "check_$check failed"; break; }
done
```

| Check | What it tests | Time on a laptop |
| --- | --- | --- |
| `check_m1` | Registration, HTTP ingest, projection, a restart and duplicate events | 3 s |
| `check_m2` | Agreements and reports through the CLI | 9 s |
| `check_m3` | Replay across a restart, and corrections | 12 s |
| `check_m4` | Monitoring scopes, checkpoints, gaps, repairs and dormancy | 21 s |
| `check_m7` | Contract registration and replay (AC-16, AC-21, AC-22) | 42 s |
| `check_m8` | Schema drift and out-of-scope attributes (AC-17, AC-18) | 25 s |
| `check_m9` | Classification and contract adoption (AC-19, AC-20) | 40 s |
| `check_m12` | Discovery, drafts from evidence and agreement imports (AC-29 to AC-31) | 33 s |
| `check_m10` | The browser interface (AC-24 to AC-28) | 1 min 45 s |
| `check_m13` | Stewardship in the browser (AC-32) | 57 s |
| `check_m14` | Registers, impact analysis and the transfer register (AC-33 to AC-35) | 49 s |
| `check_m15` | Policy checks, schedules and signed webhooks (AC-36, AC-37) | 38 s |
| `check_m16` | Harvesters and application read summaries (AC-38, AC-39) | 38 s |

Each browser check moves through the interface by keyboard alone, runs axe's WCAG 2.2 AA rules on every screen, and ends by checking every API exchange the interface made against [the OpenAPI contract](../contracts/openapi.yaml). Add `--pause` to any check to stop before each scene, for a demonstration or to watch a failure.

**Expect** every check to pass. When one fails, record the scene it was in and the last lines it printed.

### 1.4 · The same checks against the image

The compatibility job builds the image through the quickstart, then runs the checks against containers started from it. The quickstart here runs under the project name `glineage-release`, so it doesn't touch a sample you started yourself:

```sh
export GLINEAGE_QUICKSTART_PROJECT=glineage-release
./quickstart
export GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55450/glineage
export GLINEAGE_TEST_IMAGE=glineage:0.2.1 GLINEAGE_TEST_NETWORK=glineage-release_default
for check in m1 m2 m3 m4 m7 m8 m9 m12 m10 m13 m14 m15 m16; do
  .venv/bin/python tools/check_$check.py || { echo "check_$check failed"; break; }
done
```

`./quickstart` prints the sample report first, which is a test of its own: it should match [part 1 of the getting-started guide](getting-started.md#start-it). The image is tagged `glineage:0.2.1` until the next release, although it is built from `main`.

### 1.5 · Airflow and Marquez, optional

CI also runs a real Airflow DAG with its OpenLineage provider, sends the captured run to Marquez 0.50.0, and backfills from Marquez into GLineage. These need Python 3.12.12, about 1 GB of downloads and an `linux/amd64` Marquez image, which runs under emulation on Apple silicon. With the image tests' settings still exported:

```sh
uv venv --python 3.12.12 .venv-airflow
uv pip sync --python .venv-airflow/bin/python tools/airflow-lock.txt
.venv-airflow/bin/python tools/capture_airflow.py /tmp/airflow-run.json
docker compose --profile compatibility up -d --wait marquez
uv run --locked python tools/check_marquez.py /tmp/airflow-run.json --expect conformance/marquez-0.50.0.expected.json
.venv/bin/python tools/check_m12.py --marquez-url http://127.0.0.1:55000
```

These are CI's own commands. CI runs them on every push.

### 1.6 · Clean up part 1

```sh
docker compose -f compose.quickstart.yaml -p glineage-release down -v
docker compose --profile compatibility down
docker compose down
unset GLINEAGE_TEST_DSN GLINEAGE_TEST_IMAGE GLINEAGE_TEST_NETWORK GLINEAGE_QUICKSTART_PROJECT
```

## Part 2 · The hands-on walkthrough

### The story

A CRM team's PostgreSQL warehouse holds customers, orders and invoices. Five systems read from it, or receive what it holds:

```mermaid
flowchart LR
  crm[("store://crm-warehouse<br/>crm-team")]
  billing["app://billing<br/>billing-team's Airflow"]
  dashboard["app://finance-dashboard<br/>found by a harvester"]
  pricing["app://pricing-api<br/>counts its reads"]
  vendor["boundary://insight-vendor<br/>outside the company"]
  crm -- "customers, under an agreement<br/>that doesn't permit email" --> billing
  crm -- "orders, with no agreement" --> billing
  crm -. "invoices, agreed but never read" .-> billing
  crm -- "customers, under an agreement" --> dashboard
  crm -- "customers, with no agreement" --> pricing
  billing -- "a customer export, personal data,<br/>with no agreement" --> vendor
```

The walkthrough finds what is wrong, proves what didn't happen, brings one flow under an agreement, and checks a policy against the result. It uses the files in [examples/e2e/](../examples/e2e/):

| File | What it holds |
| --- | --- |
| `registry/` | Five endpoints, five mappings, four sources and two monitoring scopes, which the operator sends |
| `contracts/` | Two versions of the CRM customer contract, in ODCS. Version 2.0.0 drops `email` and retypes `segment`. |
| `governance/` | The classification list, and a classification for the vendor export |
| `agreements/` | Three agreements, each proposed and activated by the CRM team |
| `send_history.py` | A week of billing's Airflow runs, one a day at 02:00 UTC |
| `harvest_log.py` | The finance dashboard's access log for the last 8 days, and the file harvester's configuration |
| `read_summary.py` | The pricing API's 1,000 reads, summarized with the SDK |
| `policy-personal-data-outbound.json` | A policy: personal data leaves the company only under an active agreement |
| `schedule-every-5-minutes.json` | A schedule that issues a report and checks the policy every 5 minutes |

All data is fictional.

[tests/test_e2e_walkthrough.py](../tests/test_e2e_walkthrough.py) runs this part's terminal steps on every CI build, with these files and scripts, and checks the outcomes this part quotes. If a step here doesn't give what it says, the build or your setup differs from `main`'s: record it as a failure.

### 2.1 · Set up

**Build the image and install the command-line tool,** from the clone:

```sh
docker build -t glineage:e2e .
python3 -m venv ~/glineage-e2e-cli
source ~/glineage-e2e-cli/bin/activate
pip install .
glineage policy --help
cd ..
```

If `python3` is older than 3.12, use a newer one's command in the second line, such as `python3.14`. `glineage policy --help` lists the policy commands, which `0.2.1` doesn't have. Keep this environment active for the rest of part 2, so that `python` and `glineage` are this version.

**Make a folder for the deployment,** beside the clone:

```sh
mkdir glineage-e2e
cd glineage-e2e
cp -R ../glineage/examples/e2e scenario
```

Run every later step from `glineage-e2e`. If your clone has another name, use it in the `cp` command.

**Create the identities.** Each person and program gets a principal with only the grants it needs:

| Principal | Grants | Plays |
| --- | --- | --- |
| `admin` | `registry:write`, `diagnostics:read`, `graph:read`, `operator:read` | The operator who registers systems and watches the service |
| `maintainer` | `projection:rebuild`, `evidence:retain`, `operator:read` | The operator who rebuilds and applies retention |
| `crm-steward` | `agreement:write`, `contract:write` and `graph:read`, for `crm-team` | The provider's steward and data owner |
| `billing-steward` | `agreement:write` and `graph:read`, for `billing-team` | The consumer's steward |
| `governance` | `classification:write`, `policy:write`, `graph:read`, `register:export` | The governance reviewer |
| `issuer` | `report:issue` | Whoever issues reports and registers schedules |
| `reader` | `graph:read` | Anyone who reads |
| `billing-airflow` | `ingest:write`, for the source `billing-airflow` | Billing's Airflow deployment |
| `crm-monitor` | `coverage:write`, for the source `crm-monitor` | The CRM warehouse's monitor |
| `harvester` | `ingest:write` and `coverage:write`, for `warehouse-harvest` | The warehouse harvester |
| `pricing-api` | `ingest:write`, for `pricing-api` | The pricing application |

This writes them to an auth file, with a new random token for each:

```sh
new_token() { python -c 'import secrets; print(secrets.token_urlsafe(32))'; }
cat > glineage-auth.json <<EOF
{
  "mode": "development",
  "principals": {
    "admin": {"permissions": ["registry:write", "diagnostics:read", "graph:read", "operator:read"]},
    "maintainer": {"permissions": ["projection:rebuild", "evidence:retain", "operator:read"]},
    "crm-steward": {"permissions": ["agreement:write", "contract:write", "graph:read"], "partyIds": ["crm-team"]},
    "billing-steward": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["billing-team"]},
    "governance": {"permissions": ["classification:write", "policy:write", "graph:read", "register:export"]},
    "issuer": {"permissions": ["report:issue"]},
    "reader": {"permissions": ["graph:read"]},
    "billing-airflow": {"permissions": ["ingest:write"], "sourceId": "billing-airflow"},
    "crm-monitor": {"permissions": ["coverage:write"], "sourceId": "crm-monitor"},
    "harvester": {"permissions": ["ingest:write", "coverage:write"], "sourceId": "warehouse-harvest"},
    "pricing-api": {"permissions": ["ingest:write"], "sourceId": "pricing-api"}
  },
  "tokens": {
    "$(new_token)": "admin",
    "$(new_token)": "maintainer",
    "$(new_token)": "crm-steward",
    "$(new_token)": "billing-steward",
    "$(new_token)": "governance",
    "$(new_token)": "issuer",
    "$(new_token)": "reader",
    "$(new_token)": "billing-airflow",
    "$(new_token)": "crm-monitor",
    "$(new_token)": "harvester",
    "$(new_token)": "pricing-api"
  }
}
EOF
chmod 644 glineage-auth.json
```

A development auth file lets the command-line tool pick a principal, and the browser offer a sign-in for each. Never use one on a service other machines can reach.

**Start GLineage and its database:**

```sh
cat > compose.yaml <<'EOF'
services:
  postgres:
    image: postgres:16
    environment:
      POSTGRES_DB: glineage
      POSTGRES_USER: glineage
      POSTGRES_PASSWORD: glineage
    volumes:
      - database:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U glineage -d glineage"]
      interval: 2s
      retries: 30
  glineage:
    image: glineage:e2e
    environment:
      GLINEAGE_DSN: postgresql://glineage:glineage@postgres:5432/glineage
      GLINEAGE_AUTH_FILE: /etc/glineage/auth.json
      GLINEAGE_ENABLE_DEV_TOKENS: "1"
    volumes:
      - ./glineage-auth.json:/etc/glineage/auth.json:ro
    ports:
      - "127.0.0.1:8000:8000"
    depends_on:
      postgres:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/readyz', timeout=2).close()"]
      interval: 2s
      retries: 30
volumes:
  database:
EOF
docker compose up -d --wait
curl http://127.0.0.1:8000/readyz
```

**Expect** `{"status":"ready"}`.

**Make two shortcuts.** They last until you close the terminal, so define them again in a new one:

```sh
glineage_as() { principal="$1"; shift; glineage --auth-file glineage-auth.json --principal "$principal" "$@"; }
checkpoint() { python -c 'import json, sys; print(json.load(sys.stdin)["checkpoint"])'; }
```

`glineage_as reader report list` runs `glineage report list` as `reader`. `checkpoint` reads the checkpoint from a command's `--json` output, so the next read can wait for GLineage to process it.

Receipt IDs, times and report IDs below will differ from yours. Checkpoint numbers match if you run each step once, in order.

### 2.2 · Register the systems

```sh
glineage_as admin registry send scenario/registry
```

**Expect** 16 lines, one for each file in name order, each with a receipt, at checkpoints 1 to 16:

```text
01-endpoint-crm-warehouse.json: register_endpoint · receipt bcb0902a-… at checkpoint 1
…
16-scope-dashboard-reads.json: register_scope · receipt b941ed32-… at checkpoint 16
```

**T-01.** Every file is accepted.

Send one file again:

```sh
glineage_as admin registry send scenario/registry/01-endpoint-crm-warehouse.json
```

**T-02.** It prints `(already sent)` and the original receipt, at checkpoint 1. A command file sent again changes nothing, so a team can send its registry from CI on every build.

### 2.3 · Contracts, classification and agreements

The CRM steward registers the customer contract. Governance sets the classification list, from `public` up to `special`, and classifies the vendor export as `personal`. Then the CRM steward proposes and activates three agreements:
- Billing may read `id` and `segment` of the customer table, but not `email`.
- Billing may read the invoice table.
- The finance dashboard may read the customer table.

```sh
glineage_as crm-steward contract register scenario/contracts/register-1.0.0.json --document scenario/contracts/crm-customers-1.0.0.odcs.yaml
glineage_as governance registry send scenario/governance
glineage_as crm-steward registry send scenario/agreements
```

**T-03.** The contract gets `revision 1.0.0 at checkpoint 17`, the two governance commands checkpoints 18 and 19, and the six agreement commands 20 to 25.

The contract classifies `email` as `personal`, so every dataset it describes ranks as personal.

### 2.4 · Send the pipeline's history

`send_history.py` sends a week of billing's Airflow runs, as Airflow's OpenLineage provider would. Each day at 02:00 UTC:
- `load_customers` reads `id`, `segment` and `email` from the customer table
- `load_orders` reads the order table
- `export_customers_to_vendor` reads the customer table and writes a file to the vendor's SFTP server

The week ends with today's runs if 02:30 UTC has passed, and yesterday's otherwise.

```sh
python scenario/send_history.py
```

**Expect** 21 receipts, ending:

```text
export_customers_to_vendor at 2026-12-29T02:30:00Z: receipt 61186167-… at checkpoint 46
Sent 21 events. The last is at checkpoint 46.
```

Send the latest day again, then send it with different row counts:

```sh
python scenario/send_history.py --days 1
python scenario/send_history.py --days 1 --rows 5
```

- **T-04.** The first returns the same three receipts as before. The run IDs derive from the job and the day, so the events are the same.
- **T-05.** The second stops at its first event with `409 event_conflict: A different payload was accepted for this run update`, and exits 1. GLineage never replaces an event it accepted.

### 2.5 · The first report

```sh
REPORT_ID=$(glineage_as issuer --json report issue | python -c 'import json, sys; print(json.load(sys.stdin)["reportId"])')
glineage_as reader report show "$REPORT_ID"
FIRST_REPORT=$REPORT_ID
```

**Expect** this, with one `Attributes outside the permitted list` line for each of billing's 14 reads of the customer table:

```text
Report through 2026-12-29T20:19:47.0845Z at checkpoint 47
Endpoints  0/5 instrumented · 1 silent · 4 unobserved
Edges  0/5 instrumented · 4 silent · 1 unobserved · low coverage
app://billing → boundary://insight-vendor  sftp://files.insight-vendor.example:22 / exports/customers.csv  undeclared_flow · personal
  The observation has no covering agreement or applicable lapse
store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.customers  out_of_scope_attributes · personal
  An observation shows attributes outside the agreement's permitted list
  Attributes outside the permitted list at 2026-12-23T02:00:00Z: email (from input schema)
  …
store://crm-warehouse → app://finance-dashboard  postgresql://crm-db:5432 / crm.public.customers  unverified_agreement · personal
  Matching monitoring scopes are overdue
store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.invoices  unverified_agreement · unclassified
  Matching monitoring scopes are overdue
store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.orders  undeclared_flow · unclassified
  The observation has no covering agreement or applicable lapse
```

**T-06.** Each row has the finding in this table:

| Row | Finding | Why |
| --- | --- | --- |
| The vendor export | `undeclared_flow`, `personal` | Personal data leaves the company, and no agreement covers it |
| Billing reads customers | `out_of_scope_attributes` | Billing reads `email`, which its agreement doesn't permit |
| The finance dashboard | `unverified_agreement` | Its agreement is active and nothing has been seen yet, but no evidence proves nothing moved |
| Billing reads invoices | `unverified_agreement` | Nothing moved either, and the monitor hasn't reported, so GLineage won't call it dormant |
| Billing reads orders | `undeclared_flow` | Billing reads it with no agreement |

The monitoring scopes are *silent*: they are registered, but their monitors haven't reported. *Low coverage* warns that the report can't be complete.

### 2.6 · Prove what didn't happen

The CRM monitor watches every read of the CRM tables by billing. It reports that it is alive with a heartbeat, and that it saw every run for the last 8 days with a checkpoint. This writes both commands, timed now:

```sh
python - <<'EOF'
import json
from datetime import datetime, timedelta, timezone
now = datetime.now(timezone.utc).replace(microsecond=0)
stamp = lambda moment: moment.isoformat().replace("+00:00", "Z")
json.dump({"commandId": f"crm-to-billing-heartbeat-{now:%Y%m%dT%H%M%S}", "kind": "heartbeat",
           "scopeId": "crm-to-billing"}, open("heartbeat.json", "w"))
json.dump({"commandId": f"crm-to-billing-through-{now:%Y%m%dT%H%M%S}", "kind": "checkpoint", "scopeId": "crm-to-billing",
           "interval": {"start": stamp(now - timedelta(days=8)), "end": stamp(now)}}, open("checkpoint.json", "w"))
EOF
glineage_as crm-monitor coverage heartbeat heartbeat.json
AT=$(glineage_as crm-monitor --json coverage checkpoint checkpoint.json | checkpoint)
glineage_as reader report preview --min-checkpoint "$AT"
```

A preview is a report that isn't stored. **Expect** coverage to rise, and invoices to change:

```text
Endpoints  1/5 instrumented · 0 silent · 4 unobserved
Edges  3/5 instrumented · 1 silent · 1 unobserved · low coverage
…
store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.invoices  dormant_agreement · unclassified
  Complete checkpoint coverage supports inactivity through the stated time
  Coverage complete through 2026-12-29T20:19:47Z
  Coverage pending from 2026-12-29T20:19:47Z to 2026-12-29T20:20:24.319896Z
```

**T-07.** Invoices is `dormant_agreement`. The agreement is active, nothing read the table, and the monitor proves it saw every run. Billing's three edges are instrumented.

Now the monitor reports that it was down for an hour two days ago:

```sh
python - <<'EOF'
import json
from datetime import datetime, timedelta, timezone
hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(days=2)
stamp = lambda moment: moment.isoformat().replace("+00:00", "Z")
json.dump({"commandId": f"crm-to-billing-gap-{hour:%Y%m%dT%H}", "kind": "gap", "scopeId": "crm-to-billing",
           "interval": {"start": stamp(hour), "end": stamp(hour + timedelta(hours=1))},
           "reason": "The monitor was down for an hour"}, open("gap.json", "w"))
EOF
GAP=$(glineage_as crm-monitor --json coverage gap gap.json)
GAP_RECEIPT=$(echo "$GAP" | python -c 'import json, sys; print(json.load(sys.stdin)["receiptId"])')
glineage_as reader report preview --min-checkpoint "$(echo "$GAP" | checkpoint)"
```

**T-08.** Invoices is `unverified_agreement`, because `Recorded loss or invalidation interrupts checkpoint coverage`. The edges line falls to `0/5 instrumented`. A gap never supports dormancy.

The monitor replays the hour, finds nothing, and repairs the gap:

```sh
cat > repair.json <<EOF
{"commandId": "crm-to-billing-repair-1", "kind": "repair", "scopeId": "crm-to-billing",
 "supersedesReceiptId": "$GAP_RECEIPT", "reason": "The monitor replayed the hour and found no runs"}
EOF
AT=$(glineage_as crm-monitor --json coverage repair repair.json | checkpoint)
glineage_as reader report preview --min-checkpoint "$AT"
```

**T-09.** Invoices is `dormant_agreement` again, and the edges line is back to `3/5 instrumented`.

### 2.7 · Find the dashboard in the warehouse's access history

The finance dashboard sends no lineage, but the warehouse records its queries. A harvester reads that record and tells GLineage what it found. The `file` harvester reads a JSON Lines access log, and stands in for Snowflake's here:

```sh
python scenario/harvest_log.py
glineage_as harvester harvest check --config harvest/harvester.json --period "$(python -c 'import json; print(json.load(open("harvest/harvester.json"))["start"])')"
```

The first command writes 384 queries, two in each hour of the last 8 days, to `harvest/access-log.jsonl`, and the harvester's configuration beside it. The second prints the event the first hour would give, without sending it.

**T-10.** `harvest check` prints `1 events for` the first hour, then one event. Its input is `crm.public.customers`, with a schema facet listing `id` and `segment` and a `glineage_share` facet with `"readCount":2`. It carries no query text.

Run the harvester once:

```sh
glineage_as harvester harvest run --config harvest/harvester.json --once
```

**Expect** one line for each hour, then the last:

```text
2026-12-29T20:20:25.370865Z  Harvesting file for scope dashboard-reads, 3600 s periods, polling every 900 s. The scope's heartbeat must exceed 4500 s.
2026-12-29T20:20:25.452746Z  2026-12-21T20:00:00Z to 2026-12-21T21:00:00Z: 1 events, 1 new, checkpointed
…
2026-12-29T20:20:34.435100Z  Checkpointed through 2026-12-29T20:00:00Z, 0 open gaps
```

**T-11.** It exits 0, with every hour checkpointed and no gaps.

```sh
glineage_as reader report preview
```

**T-12.** The edges line now counts `1 harvested`. The dashboard's row is `governed_flow`, with `Coverage complete through` the start of the current hour. The harvester reads only final hours, so the current one is pending.

Read the same history again, as a harvester that lost its state would:

```sh
rm harvest/harvester-state.json
glineage_as harvester harvest run --config harvest/harvester.json --once
```

**T-13.** Every hour says `0 new`. Re-reading changes nothing.

### 2.8 · Count an application's reads

The pricing API looks customers up 1,000 times. Rather than send 1,000 events, it counts them with the SDK's `ReadSummary`, which sends one event for the hour:

```sh
python scenario/read_summary.py
sleep 2
glineage_as reader --json report preview | python -c '
import json, sys
for row in json.load(sys.stdin)["rows"]:
    if row["edge"]["consumerId"] == "app://pricing-api":
        print(row["findings"], [observation["readCount"] for observation in row["observations"]])'
```

**T-14.** It prints `Sent one summary of 1000 reads of crm.public.customers`, then `['undeclared_flow'] [1000]`: one observation, carrying the count, on an edge no agreement covers.

### 2.9 · What would a contract change break?

The CRM team plans version 2.0.0 of the customer contract, which drops `email` and changes `segment` to a number. The steward registers it, which changes no agreement, and asks who it would affect:

```sh
glineage_as crm-steward contract register scenario/contracts/register-2.0.0.json --document scenario/contracts/crm-customers-2.0.0.odcs.yaml
glineage_as reader impact --provider store://crm-warehouse --type ODCS --id crm-customers --from 1.0.0 --to 2.0.0
```

```text
Impact of ODCS crm-customers from 1.0.0 to 2.0.0 from store://crm-warehouse at … (checkpoint 440): 2 affected, 1 unknown, 0 unaffected, 0 inferred
  customers: drops email; retypes segment
app://billing  postgresql://crm-db:5432 / crm.public.customers  affected · reads email (not permitted), segment (permitted) · pin not admitted
app://finance-dashboard  postgresql://crm-db:5432 / crm.public.customers  affected · reads segment (permitted) · pin not admitted
app://pricing-api  postgresql://crm-db:5432 / crm.public.customers  unknown · no column evidence · pin no pin
```

**T-15.** Billing and the dashboard are affected, each with the columns it reads. The pricing API is *unknown*, because it never said which columns it reads. Neither agreement's pin admits 2.0.0.

Ask about one attribute alone:

```sh
glineage_as reader impact --provider store://crm-warehouse --namespace postgresql://crm-db:5432 --name crm.public.customers --attribute email
```

**T-16.** Billing is affected, the pricing API unknown and the dashboard unaffected, because its harvested evidence shows it never reads `email`.

### 2.10 · Who reads what, and what leaves

```sh
glineage_as reader consumers --namespace postgresql://crm-db:5432 --name crm.public.customers
glineage_as reader transfers
```

- **T-17.** The consumer register lists three readers of the customer table:
    - billing: `agreement crm-billing-customers active`, `Reads email, id, segment`, *instrumented*
    - the dashboard: `agreement crm-finance-dashboard active`, `Reads id, segment`, *harvested*
    - the pricing API: `no agreement`, *unobserved*, with `1 of 1 observations have no column evidence`
- **T-18.** The transfer register lists one transfer: `outbound to Insight Analytics (vendor) via boundary://insight-vendor`, `personal · no agreement`, with the report that found it undeclared.

Exporting a register is a grant of its own, because an export is a copy of who holds what:

```sh
glineage_as reader consumers --namespace postgresql://crm-db:5432 --name crm.public.customers --export csv --output consumers.csv
glineage_as governance consumers --namespace postgresql://crm-db:5432 --name crm.public.customers --export csv --output consumers.csv
head -2 consumers.csv
```

**T-19.** `reader` is refused with `forbidden`. `governance` writes the file, whose rows match the register.

### 2.11 · Check a policy

The governance reviewer's policy has three rules:
- no undeclared outbound flow of personal data
- every outbound flow of personal data has an active agreement
- at least half of the report's edges are instrumented or harvested

```sh
glineage policy validate scenario/policy-personal-data-outbound.json
glineage_as governance policy register scenario/policy-personal-data-outbound.json
REPORT_ID=$(glineage_as issuer --json report issue | python -c 'import json, sys; print(json.load(sys.stdin)["reportId"])')
glineage_as reader policy check personal-data-outbound --report "$REPORT_ID" --junit policy.xml
echo "exit $?"
```

```text
Policy personal-data-outbound version 1: fail
report 04fd297e-… at 2026-12-29T20:20:54.443841Z, checkpoint 441, environment production
  FAIL     no-undeclared-personal-outbound: 1 selected result with a listed finding
             app://billing -> boundary://insight-vendor, sftp://files.insight-vendor.example:22 exports/customers.csv: classified personal; undeclared_flow
  FAIL     outbound-authority: 1 outbound flow with no active agreement at the report end
             app://billing -> boundary://insight-vendor, sftp://files.insight-vendor.example:22 exports/customers.csv: classified personal; coverage unobserved (no_matching_scope)
  pass     edge-coverage: 4 of 6 edges instrumented or harvested, meeting the minimum of 0.5
exit 1
```

- **T-20.** `validate` prints `valid`, and `register` prints a receipt for `revision 1 at checkpoint 441`.
- **T-21.** The check fails, names the vendor export in both failed rules, and exits 1, which fails a CI job.
- **T-22.** `policy.xml` holds three test cases, two of them failures: `grep -c "<failure" policy.xml` prints `2`.

Break the policy by giving two rules the same ID, and validate it:

```sh
python -c 'import json; d = json.load(open("scenario/policy-personal-data-outbound.json")); d["rules"][1]["ruleId"] = "edge-coverage"; json.dump(d, open("broken-policy.json", "w"))'
glineage policy validate broken-policy.json
```

**T-23.** It prints `Rule ID 'edge-coverage' appears more than once`, and exits 1. A pull request can catch a broken policy before anyone registers it.

### 2.12 · In the browser, by role

Open `http://127.0.0.1:8000/ui/`. Under **Development sign-in**, each principal has a **Sign in as** button. Do T-25 and T-26 with the keyboard alone, using Tab, Shift+Tab, Enter and Space: every screen should be usable without a mouse.

The browser keeps a sign-in in memory only. Reloading a page, or typing an address, signs out and returns to the sign-in page, so move between pages with the interface's links.

**T-24 · A reader reads the report.** Sign in as `reader`. Open **Reports** and the newest report, the one 2.11 issued. Check that:
- its rows and findings match `glineage_as reader report show "$REPORT_ID"`
- **Coverage** counts 3 instrumented, 1 harvested and 2 unobserved edges
- **Policies** shows `personal-data-outbound` failing on the vendor export
- opening the dashboard's row shows its coverage **Scope** as harvested
- opening the pricing API's row shows its observation's **Reads**, 1,000 in the hour
- **Show this report as a graph** draws the five systems, with a table of the edges under the graph

**T-25 · Billing's steward proposes the orders agreement.**
1. Sign out, and sign in as `billing-steward`.
2. Open the newest report, then the `crm.public.orders` row. The edge's page offers **Propose the drafted agreement**.
3. The draft gives each term and its basis:
    - cadence `86400`, drafted from the median gap
    - volume limits of 5,000 to 5,060 rows, drafted from the delivery measurements
    - permitted attributes `order_id` and `total`
    - purpose, left out, because a person writes it
4. Write `Monthly invoicing` as the purpose, and choose **Check**. It says the proposal would be accepted, and nothing is recorded.
5. Choose **Send**. The page says **Sent**, with the receipt, and offers the command file, which `glineage registry send` can send again.
6. Choose **Open the agreement**. The revision is proposed, the page says only `crm-team`, the provider's party, can activate it, and it offers no action.

**T-26 · CRM's steward activates it.**
1. Sign out, and sign in as `crm-steward`.
2. **Awaiting** lists the proposal under **To activate**, proposed by `billing-steward for billing-team`. Open it.
3. Under **Activate revision**, enter `2026-01-01T00:00:00Z` as the effective time, and choose **Check**. It says the revision would be active from the draft's valid-from time, the first run in the week.
4. Choose **Send**. The revision is active.

**T-27 · The flow is now governed.** In the terminal:

```sh
glineage_as reader report preview | grep -A1 crm.public.orders
```

It prints `governed_flow`, with `Each observation has effective agreement authority`.

**T-28 · The data owner checks a change.** As `crm-steward`, open **Datasets** for the namespace `postgresql://crm-db:5432` and the name `crm.public.customers`. The page lists the same three readers as T-17. **Check a change** for `email` gives the same results as T-16.

**T-29 · The governance reviewer lists what leaves.** Sign in as `governance`. **Transfers** lists the vendor export first, outbound, `personal`, with no agreement. Its export buttons download the register.

**T-30 · The operator watches the service.** Sign in as `admin`. **Operations** shows the ledger and projection checkpoints, the two monitors with their **Level**, instrumented and harvested, and their latest signals.

**T-31 · A pipeline sees nothing.** Sign in as `billing-airflow`. The page says **Nothing to show**: its grants include no screen.

**T-32 · A reload signs out.** Reload any page. The sign-in page appears, and signing in again returns to the same page.

### 2.13 · What each principal can't do

| Test | Run | Expect |
| --- | --- | --- |
| T-33 | `glineage_as reader report issue` | `forbidden` |
| T-34 | As billing's steward, activate an agreement whose provider is CRM: `printf '{"version": 1, "commandId": "billing-activates-invoices", "kind": "activate_agreement", "data": {"agreementId": "crm-billing-invoices", "revisionId": "v1", "effectiveAt": "2026-01-01T00:00:00Z"}}\n' > billing-activate.json` then `glineage_as billing-steward registry send billing-activate.json` | `agreement_party_forbidden`. Only the provider's party activates. |
| T-35 | `glineage_as billing-airflow report list` | `forbidden`. A pipeline's token writes events and reads nothing. |
| T-36 | `glineage_as governance registry send scenario/registry/02-endpoint-billing.json` | `forbidden`: governance can't change the registry |
| T-37 | `curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/api/v1/reports` | `401` with no token |
| T-38 | The pricing API's token sends a billing job's event. See below. | `job_out_of_scope`, with a receipt: the refusal is recorded |

For T-38:

```sh
TOKEN=$(python -c 'import json; d = json.load(open("glineage-auth.json")); print(next(t for t, p in d["tokens"].items() if p == "pricing-api"))')
curl -sS http://127.0.0.1:8000/api/v1/lineage -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d "{\"eventType\": \"COMPLETE\", \"eventTime\": \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\", \"producer\": \"https://example.com/pricing-api\",
       \"schemaURL\": \"https://openlineage.io/spec/2-0-2/OpenLineage.json#/\$defs/RunEvent\",
       \"run\": {\"runId\": \"$(python -c 'import uuid; print(uuid.uuid4())')\"},
       \"job\": {\"namespace\": \"billing-airflow\", \"name\": \"load_customers\"}, \"inputs\": [], \"outputs\": []}"
echo
```

### 2.14 · Operate it

```sh
glineage_as admin operator status
```

**T-39.** The status shows `projectionLag` 0, the projector `running`, counts of accepted and rejected events, and both monitors `live`, one `instrumented` and one `harvested`.

**Rebuild the projection** from the ledger, and compare a preview at a fixed time before and after:

```sh
AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
glineage_as reader --json report preview --at "$AT" > before.json
glineage_as maintainer operator rebuild
sleep 5
glineage_as reader --json report preview --at "$AT" > after.json
cmp before.json after.json && echo "the same"
```

**T-40.** The rebuild prints `"matchesActive": true` and a new `generation`, and the two previews are `the same`.

**Restart the service,** and list the reports before and after:

```sh
glineage_as reader report list > before.txt
docker compose restart glineage
docker compose up -d --wait
glineage_as reader report list > after.txt
cmp before.txt after.txt && echo "the same"
```

**T-41.** The lists are `the same`.

**Remove raw payloads,** as a retention policy would, and read an event's evidence before and after:

```sh
RECEIPT=$(python scenario/send_history.py --days 1 | head -1 | sed -E 's/.* receipt ([0-9a-f-]+) .*/\1/')
glineage_as admin --json evidence show "$RECEIPT" > evidence-before.json
glineage_as maintainer operator reduce-raw --before "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
glineage_as admin --json evidence show "$RECEIPT" > evidence-after.json
python -c '
import json
before, after = json.load(open("evidence-before.json")), json.load(open("evidence-after.json"))
print("original kept:", "original" in after, "· normalized unchanged:", before["normalized"] == after["normalized"])'
```

**T-42.** `reduce-raw` prints how many payloads it removed. It prints `original kept: False · normalized unchanged: True`: the event as sent is gone, and what the rules read remains.

**T-43 · Issued reports never change.**

```sh
glineage_as reader report show "$FIRST_REPORT" | head -3
```

The first report still reads `0/5 instrumented` with two unverified agreements, exactly as it was issued, although invoices has since been proved dormant, the dashboard harvested and orders governed. If you opened a new terminal since 2.5, find it in `glineage_as reader report list`: it is the oldest.

### 2.15 · A scheduled report, and a missed run

This comes last, because the schedule keeps issuing reports until you remove the deployment. It issues a report every 5 minutes, waits 60 seconds after each run's time for late events, and checks the policy against each report:

```sh
glineage_as issuer registry send scenario/schedule-every-5-minutes.json
glineage_as reader schedule show every-5-minutes
```

It shows `next run` at the next multiple of 5 minutes. Wait until a minute after that, then:

```sh
glineage_as reader schedule runs every-5-minutes
glineage_as reader report list | head -2
```

**T-44.** The run is `issued`, a few seconds after it fell due, with `personal-data-outbound fail` and its findings counted as new. The newest issued report is `by schedule:every-5-minutes`. A scheduled report is an ordinary issued report.

Straight after T-44, stop the service through the next two run times, then start it again:

```sh
docker compose stop glineage
sleep 640
docker compose start glineage
docker compose up -d --wait
sleep 30
glineage_as reader schedule runs every-5-minutes
glineage_as reader schedule show every-5-minutes
```

**T-45.** The older of the two runs is `missed`, with no report. The newer is `issued` when the service comes back, about a minute after it fell due, and `schedule show` counts `1 missed, 0 failed, 0 late`. After an outage the service issues only the newest report and records the rest, so a missed run is never silent.

### 2.16 · Clean up part 2

```sh
docker compose down --volumes
cd ..
rm -r glineage-e2e
deactivate
rm -r ~/glineage-e2e-cli
docker image rm glineage:e2e
```

The auth file holds the walkthrough's tokens, so remove the folder when you're done.

## Part 3 · Scale, optional

The long-ledger generator builds a ledger at the pilot profile's rates in a disposable schema, then times projection, rebuild, reports, registers, policies, harvested consumers and pages. Run it from `tools/`, with part 1's environment and test database. The interface must be built, as part 1 builds it.

A day of ledger, about 13,000 entries, takes 2 minutes, and tests that the tool and the budgets work:

```sh
cd tools
GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage \
  ../.venv/bin/python long_ledger.py --hours 24 --reads 5 --browser 5 --registers 5 --harvested 5
```

The 28-day ledger qualifies a release. It takes about 40 minutes and 390,000 ledger entries:

```sh
GLINEAGE_TEST_DSN=postgresql://glineage:glineage@127.0.0.1:55432/glineage \
  ../.venv/bin/python long_ledger.py --hours 672 --skip-catch-up --reads 5 --browser 20 --registers 20 --harvested 50
```

It writes a JSON document of timings to standard output, and a line for each budget it checked to standard error, such as `reportP95Milliseconds of 2000: 129 at the providerRegister read, met`. It exits 1 if a budget fails. Compare it with the last recorded results, in the [M16 guide's timings](m16-harvesters.md#timings):

| Measure | Budget | At `dfbd3c5` |
| --- | --- | --- |
| Rebuild of 28 days | 30 minutes | 680 s |
| Issued report, p95 | 2,000 ms | 958 ms |
| Slowest register read or export, p95 | 2,000 ms | 1,682 ms |
| Page, p95 | 2 s | 1,164 ms at most |
| A harvester's busiest hour of 100,000 reads | 15 minutes | 0.5 s |
| Preview of the busiest environment, p95 | 2,000 ms | 3,554 ms, a known limit the product owner accepted |

## Recording results

Keep one row for each test. A sheet with these columns is enough:

| Test | Result | Notes |
| --- | --- | --- |
| 1.2 Test suite | pass: 1,056 passed, 1 skipped | |
| 1.3 check_m14 | fail | Scene 3; last lines pasted below |
| T-12 | pass | |

Write the commit at the top, and who ran each part on which machine.

For a failure, record:
- the test, and the step's command exactly as you ran it
- what you expected, from this guide, and what you saw
- the output, with receipt and report IDs, which identify the records involved
- whether it happens again when you repeat the step

Never paste a token or an auth file into a result or a defect report.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| `port is already allocated` | Something else holds the port. Stop it, or stop the quickstart sample with `docker compose -f compose.quickstart.yaml -p glineage-quickstart down`. |
| `{"status": "pending", …}` from a preview | GLineage hasn't processed that checkpoint yet. Run the command again. |
| `forbidden` where this guide expects a result | Check the principal: each step names the one to use. |
| `glineage` has no `policy`, `harvest` or `schedule` command | The command-line tool is the released `0.2.1`, not `main`'s. Activate `~/glineage-e2e-cli`, and run `pip install .` in the clone. |
| The dashboard's row in T-12 is `unverified_agreement` | Its edge needs harvested checkpoints for all of the last 7 days. Run `harvest_log.py` and the harvester again. |
| Orders is `dormant_agreement` | Its agreement drafted a daily cadence, so a day without billing's run makes it dormant. Send the latest day with `python scenario/send_history.py --days 1`. |
| The browser shows the sign-in page after you typed an address | Expected: the sign-in lives in memory. Sign in again, which returns to the page. |
| The browser shows no development sign-in | It appears only with `"mode": "development"`, `GLINEAGE_ENABLE_DEV_TOKENS=1`, and an address of `127.0.0.1` or `localhost`. |
| A check in part 1 fails with `GLINEAGE_TEST_DSN must name a disposable PostgreSQL database` | Export `GLINEAGE_TEST_DSN` as 1.1 shows, in the same terminal. |
| Docker restarts during a test | Start the deployment again with `docker compose up -d --wait`. Its data is kept, and the schedule records the runs it missed. |

## What this guide doesn't cover

- **A live Snowflake account.** The Snowflake harvester is tested on recorded history in `check_m16`. With an account, follow the [M16 guide](m16-harvesters.md#snowflake) and set `GLINEAGE_SNOWFLAKE_CONFIG` to run the live test.
- **Signing people in through an identity provider.** The browser checks sign in through a test provider. A deployment's provider is set up as the [M10 guide](m10-browser-interface.md) describes, and rehearsed with Keycloak in the [pilot runbook](m6-pilot-readiness.md).
- **Webhooks.** `check_m15` tests signing, retries and the delivery log against a receiver it runs. The [M15 guide](m15-policy-checks.md#webhooks) explains how to set up targets.
- **Agreement imports and backfill from Marquez.** `check_m12` tests both. The [M12 guide](m12-discovery-onboarding.md) explains them.
- **The pilot,** which runs on real data when its owner settles its decisions, as the [Phase 3 plan](../GLineage%20Phase%203%20Plan.md#the-pilot-in-phase-3) describes.
