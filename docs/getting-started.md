# Getting started with GLineage

This guide assumes you have never used GLineage. It explains what GLineage does, then takes you through three things in order:

1. **Try the sample.** One command starts GLineage on your computer with fictional data and shows you a finished report. It takes about five minutes.
2. **Install the command-line tool,** so you can work with GLineage from your own terminal.
3. **Set GLineage up for your own pipelines.** You register two systems and an agreement between them, send pipeline runs, and read the report GLineage gives back.

Every command in parts 1 and 2 was run as written on GLineage 0.2.1, and part 3 on the version after it, built from the repository. The commands are for a macOS or Linux terminal. On Windows, run them in WSL, the Windows Subsystem for Linux.

## What GLineage does

Teams share data all the time. A CRM team's customer table feeds the billing system, and a sales dashboard reads the orders table. Who may receive which data, and for what purpose, is usually agreed in documents or tickets. Nobody checks those agreements against what the pipelines actually do.

GLineage does that check. You record each agreement in GLineage: this provider gives this consumer these datasets, for this purpose, from this date. Your pipelines report what they ran through **OpenLineage**, an open standard for describing pipeline runs. Airflow, Spark, dbt and many other tools can send OpenLineage events. GLineage compares the two and issues a **report**. For each flow of data between two systems, the report says whether an agreement covers it.

The report answers questions like these:
- Is data flowing that no agreement covers?
- Is an agreement in force, but the data has stopped flowing?
- Is data still flowing after its agreement ended?

GLineage never reads your data. It only receives descriptions of pipeline runs: which job ran, and which datasets it read and wrote.

## Ideas you'll meet

| Term | What it means |
| --- | --- |
| **Run event** | An OpenLineage message a pipeline sends when a job starts or finishes. It names the job and the datasets the job read and wrote. |
| **Endpoint** | A system that holds or uses data: a *data store*, such as a warehouse, or an *application*, such as a billing service. Each endpoint belongs to a **party**, the team that owns it. |
| **Mapping** | A rule that ties names in run events to endpoints. For example, every table under `crm.public.` belongs to the CRM warehouse, and every job in the `billing-airflow` namespace belongs to the billing application. |
| **Source** | Something that sends run events, such as one Airflow deployment. A source may report only the jobs it's registered for. |
| **Agreement** | A record that a provider endpoint may give a consumer endpoint certain datasets, for a stated purpose, from a date. It is first *proposed*, then *activated* by the provider's party. Only an active agreement covers a flow. |
| **Edge** | One flow of one dataset from a provider endpoint to a consumer endpoint, as observed in run events. Each row of a report is an edge. |
| **Finding** | The result for an edge, such as *governed flow* or *undeclared flow*. The next table lists them all. |
| **Monitoring** | Optional evidence from a **monitor**, a process that watches a source and confirms it saw every run for a period. Without it, GLineage can't tell "nothing moved" from "nobody told us". With it, GLineage can say an agreement is *dormant*. |
| **Principal** | A named identity, such as `reader` or `admin`, with **grants** that say what it may do. People and programs present a token that identifies their principal. |
| **Receipt** | GLineage records every change and every run event in order, and answers each one with a receipt and a **checkpoint**, its position in that order. You can ask a report to wait until it includes a given checkpoint. |

A report gives each edge one primary finding. When several apply, the one higher in this table wins.

| Finding | Meaning |
| --- | --- |
| `claim_mismatch` | A run event names an agreement or contract that doesn't match what is registered. |
| `expired_but_flowing` | Data moved after its agreement expired, was suspended or was terminated. |
| `undeclared_flow` | Data moved and no active agreement covers it. |
| `out_of_scope_attributes` | A consumer read columns the agreement doesn't permit. This needs column-level lineage. |
| `drift` | The flow breaks the agreement's expected cadence or volume, or its schema differs from the agreed contract. |
| `version_lag` | An active agreement pins a contract version that has been superseded. |
| `dormant_agreement` | An agreement is active, monitoring proves the source saw everything, and no data moved. |
| `unverified_agreement` | An agreement is active, no data moved, and the evidence isn't strong enough to call it dormant. |
| `governed_flow` | Data moved, and an active agreement covered it when it moved. This is the healthy result. |

## What you need

| For | You need | Check it with |
| --- | --- | --- |
| Part 1, the sample | Git, and Docker with Compose: Docker Desktop on macOS or Windows, or Docker Engine with its Compose plugin on Linux | `git --version` and `docker compose version` |
| Part 2, the command-line tool | Python 3.12 or later | `python3 --version` |
| Part 3, your own setup | Docker with Compose, the folder you cloned in part 1, the command-line tool from part 2, and `curl` | `curl --version` |

If `python3 --version` shows a version older than 3.12, install a newer Python from python.org, or with your package manager, for example `brew install python@3.14` on macOS. Then use that version's own command, such as `python3.14`, where part 2 says `python3`. Docker Desktop must be running before you start.

## Part 1 · Try the sample

The sample starts GLineage and a PostgreSQL database in Docker. It then plays out a small fictional story: a CRM team supplies three tables to a billing application, under three agreements, and GLineage reports on all three.

### Start it

```sh
git clone https://github.com/arrufus/glineage.git
cd glineage
./quickstart
```

The first run builds GLineage's image, which takes a few minutes. Later runs start in seconds. When it finishes, the terminal shows the sample report. Your IDs and times will differ:

```text
Sample report 68f1ef79-cb8c-4e9c-b7db-9413d23c9336
Report through 2026-12-03T12:18:18Z at checkpoint 20
Endpoints  1/2 instrumented · 0 silent · 1 unobserved
Edges  1/3 instrumented · 0 silent · 2 unobserved · low coverage
store://quickstart-crm → app://quickstart-billing  warehouse://quickstart / crm.customers  governed_flow · unclassified
  Each observation has effective agreement authority
store://quickstart-crm → app://quickstart-billing  warehouse://quickstart / crm.invoices  unverified_agreement · unclassified
  Recorded loss or invalidation interrupts checkpoint coverage
store://quickstart-crm → app://quickstart-billing  warehouse://quickstart / crm.renewals  dormant_agreement · unclassified
  Complete checkpoint coverage supports inactivity through the stated time
  Coverage complete through 2026-12-03T11:18:18Z
  Coverage pending from 2026-12-03T11:18:18Z to 2026-12-03T12:18:18Z

GLineage is ready on http://127.0.0.1:8088/
Open http://127.0.0.1:8088/ui/ in a browser and sign in as one of the roles.
```

### Read the report

Each row is an edge: the provider, an arrow, the consumer, then the dataset, its finding and its classification.

| Table | Finding | Why |
| --- | --- | --- |
| `crm.customers` | `governed_flow` | The billing job read it, and an agreement was active when it did. |
| `crm.renewals` | `dormant_agreement` | The agreement is active, nothing read the table, and the CRM monitor confirmed it saw every run for the period. The report says how far that proof reaches and which last hour is still pending. |
| `crm.invoices` | `unverified_agreement` | Nothing read the table either, but the monitor reported a missing hour. GLineage won't call the agreement dormant on incomplete evidence. |

The two lines above the rows summarise coverage. *Instrumented* means a monitor covers the endpoint or edge. *Silent* means a monitor should be reporting on it but has gone quiet. *Unobserved* means no monitor covers it. *Low coverage* warns that too little is monitored for the report to be complete, so a clean report is never mistaken for full visibility. *Unclassified* means no data classification was given. Classification is an optional feature that the `docs/m9-classification-adoption.md` guide covers.

### Look at it in the browser

1. Open `http://127.0.0.1:8088/ui/`.
2. Under **Development sign-in**, choose `reader`. The sample's roles each have different grants, and `reader` may read everything but change nothing.
3. **Reports** lists one report. Open it by its report end.
4. The report shows the three rows. **Coverage** counts the edges and shows **Low edge coverage**.
5. Open the `crm.renewals` row. Its coverage gives **Complete through** and **Pending**, the proof behind *dormant*.
6. Go back and choose **Show this report as a graph**. A table under the graph lists every edge.

Development sign-in only works on your own machine, for the sample and other local trials. A real deployment signs people in through your organisation's identity provider.

### Use the command-line tool inside the sample

The sample's container already has the `glineage` command, so you can try it before installing anything. Run these from the `glineage` folder:

```sh
docker compose -f compose.quickstart.yaml -p glineage-quickstart exec -T glineage \
  glineage --auth-file /var/lib/glineage/auth.json --principal reader report list

docker compose -f compose.quickstart.yaml -p glineage-quickstart exec -T glineage \
  glineage --auth-file /var/lib/glineage/auth.json --principal operator operator status
```

The first lists issued reports. The second shows the service's health: the events it accepted and rejected, and whether it has caught up with them.

### Stop, restart or remove the sample

| To | Run, from the `glineage` folder |
| --- | --- |
| Stop it and keep its data | `docker compose -f compose.quickstart.yaml -p glineage-quickstart down` |
| Start it again | `./quickstart`. It reuses the saved data and gives the same report. |
| Remove it and its data | `docker compose -f compose.quickstart.yaml -p glineage-quickstart down --volumes` |

The sample uses ports 8088 for GLineage and 55450 for PostgreSQL. If either is taken, choose others when you start it, for example `GLINEAGE_QUICKSTART_PORT=9088 GLINEAGE_QUICKSTART_DB_PORT=56450 ./quickstart`, then use the new port in the browser.

## Part 2 · Install the command-line tool

The `glineage` command talks to a running GLineage service. Install it into its own Python environment:

```sh
python3 -m venv ~/glineage-cli
source ~/glineage-cli/bin/activate
pip install glineage
glineage --version
```

If you installed a newer Python because `python3` was older than 3.12, use its command in the first line, for example `python3.14 -m venv ~/glineage-cli`. The last command prints `glineage 0.2.1`. Each new terminal needs `source ~/glineage-cli/bin/activate` before `glineage` works.

`pip install glineage` gives you the command-line tool and a Python library for sending run events. To run the GLineage service itself outside Docker, install `pip install "glineage[server]"` instead. This guide runs the service in Docker, so you don't need it.

### Connect it to the sample

The tool needs to know which service to call and who you are:

| Option | What it does |
| --- | --- |
| `--url` | The service's address. It defaults to `http://127.0.0.1:8000`. |
| `--auth-file` and `--principal` | Use a principal's token from a development auth file. This works only when the service is on your own machine. |
| `GLINEAGE_TOKEN` | An environment variable holding a token, for a real deployment where tokens come from an identity provider |

The sample keeps its auth file inside its container. Copy it out, then list the sample's reports and agreements. Run these from the `glineage` folder:

```sh
docker compose -f compose.quickstart.yaml -p glineage-quickstart exec -T glineage \
  cat /var/lib/glineage/auth.json > ~/glineage-quickstart-auth.json
chmod 600 ~/glineage-quickstart-auth.json

glineage --url http://127.0.0.1:8088 --auth-file ~/glineage-quickstart-auth.json --principal reader report list
glineage --url http://127.0.0.1:8088 --auth-file ~/glineage-quickstart-auth.json --principal reader agreement list
glineage --url http://127.0.0.1:8088 --auth-file ~/glineage-quickstart-auth.json --principal reader session show
```

`session show` prints the principal you're signed in as and its grants, here `Signed in as reader: graph:read`. Run `glineage --help`, or `glineage report --help` and so on, to see every command.

The auth file holds the sample's tokens. Keep it private, and delete it when you remove the sample.

## Part 3 · Set GLineage up for your own pipelines

This part builds a small setup from nothing, the way you would for real systems. The example is a CRM team whose PostgreSQL warehouse holds customer and order tables, and a billing team whose Airflow jobs read them. Replace the names with your own once you've seen it work.

You won't write any registry command yourself. You register the Airflow deployment, let it send runs, and accept what GLineage suggests from them. You will:
1. Build the version of GLineage this part needs.
2. Create the identities that may use GLineage, and start GLineage and its database.
3. Register the Airflow deployment as a source, with no jobs, and send two runs. GLineage refuses both.
4. Accept the jobs GLineage suggests for the source, and send the runs again.
5. Accept the two systems GLineage found in the runs.
6. Issue a report, which finds two undeclared flows.
7. Propose agreements for both from the report's evidence, and activate one. The next report finds one governed flow, and one that awaits the CRM team.

Each code block below either creates a file or runs a command. Paste it into your terminal as it is. Stop the sample from part 1 first if it's running, since both use Docker. Keep the `~/glineage-cli` environment from part 2 active.

Your receipts, times and report IDs will differ from the ones shown. The suggestion and draft IDs won't, because GLineage derives them from what they cover, so the commands that use them work as written.

### 1 · Build this part's version of GLineage

This part uses discovery and agreement drafts, which come after 0.2.1 and aren't released yet. Until they are, build GLineage from the `glineage` folder you cloned in part 1. Run this from that folder:

```sh
git pull
docker build -t glineage:main .
pip install .
glineage discover --help
cd ..
```

The image build takes a few minutes. `pip install .` replaces the command-line tool from part 2 with this version, and `glineage discover --help` lists the commands this part uses. To follow part 3 with 0.2.1 instead, use [the guide as 0.2.1 shipped it](https://github.com/arrufus/glineage/blob/v0.2.1/docs/getting-started.md#part-3--set-glineage-up-for-your-own-pipelines).

### 2 · Make a folder

```sh
mkdir my-glineage
cd my-glineage
```

Run every later step from this folder.

### 3 · Create the identities

GLineage gives every person and program a **principal** with only the grants it needs. This setup has six:

| Principal | Grants | Used for |
| --- | --- | --- |
| `admin` | `registry:write`, `diagnostics:read`, `graph:read`, `operator:read` | Registering the source and the systems GLineage finds, and checking the service's health |
| `billing-steward` | `agreement:write` and `graph:read`, for the party `billing-team` | Proposing agreements for the data billing receives |
| `crm-steward` | `agreement:write` and `graph:read`, for the party `crm-team` | Activating agreements for the CRM team's data |
| `billing-airflow` | `ingest:write`, for the source `billing-airflow` | The Airflow deployment, sending run events |
| `issuer` | `report:issue` | Issuing reports |
| `reader` | `graph:read` | Reading reports, agreements and the graph |

`diagnostics:read` lets `admin` see the runs GLineage refused, from which it suggests a source's jobs. This command writes the principals to an **auth file**, with a new random token for each:

```sh
new_token() { python3 -c 'import secrets; print(secrets.token_urlsafe(32))'; }
cat > glineage-auth.json <<EOF
{
  "mode": "development",
  "principals": {
    "admin": {"permissions": ["registry:write", "diagnostics:read", "graph:read", "operator:read"]},
    "billing-steward": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["billing-team"]},
    "crm-steward": {"permissions": ["agreement:write", "graph:read"], "partyIds": ["crm-team"]},
    "billing-airflow": {"permissions": ["ingest:write"], "sourceId": "billing-airflow"},
    "issuer": {"permissions": ["report:issue"]},
    "reader": {"permissions": ["graph:read"]}
  },
  "tokens": {
    "$(new_token)": "admin",
    "$(new_token)": "billing-steward",
    "$(new_token)": "crm-steward",
    "$(new_token)": "billing-airflow",
    "$(new_token)": "issuer",
    "$(new_token)": "reader"
  }
}
EOF
chmod 644 glineage-auth.json
```

`"mode": "development"` makes this a local trial: the command-line tool may pick a principal from the file, and the browser offers development sign-in. `chmod 644` lets the GLineage container read the file. Never use a development auth file on a service other machines can reach.

### 4 · Start GLineage and its database

This file tells Docker Compose to run PostgreSQL and the GLineage image you built in step 1 together:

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
    image: glineage:main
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

The last command prints `{"status":"ready"}`. GLineage creates its tables in the database the first time it starts. It only listens on your own machine, at `http://127.0.0.1:8000`.

GLineage reads the auth file when it starts. If you change the file later, run `docker compose restart glineage`.

### 5 · Make a shortcut

Every command in this part names the auth file and a principal. This shortcut saves typing. It lasts until you close the terminal:

```sh
glineage_as() { principal="$1"; shift; glineage --auth-file glineage-auth.json --principal "$principal" "$@"; }
```

`glineage_as admin discover endpoints` now means `glineage --auth-file glineage-auth.json --principal admin discover endpoints`. A shorter name such as `gl` can clash with your shell: in zsh with Oh My Zsh, `gl` already means `git pull`.

### 6 · Register the Airflow deployment as a source

A **source** is a system that reports runs, here the billing team's Airflow deployment. The `billing-airflow` principal from step 3 is tied to it, so its token can report runs only as this source. A source may only report the jobs in its **scopes**. You don't need to know them yet, so register it with none:

```sh
glineage_as admin source register --source-id billing-airflow --environment production
```

It prints a receipt, such as `Receipt 4199dafd-… at checkpoint 1`. Every change GLineage records gets a receipt and the next **checkpoint**, which later commands use to wait for GLineage to catch up.

### 7 · Send two pipeline runs

A pipeline sends each run event to GLineage's ingest address, `/api/v1/lineage`, with its token. Here you send them by hand with `curl`, as Airflow would. First, put the Airflow principal's token in a variable, and make a shortcut that sends a run of a job that reads one table:

```sh
AIRFLOW_TOKEN=$(python3 -c 'import json; d = json.load(open("glineage-auth.json")); print(next(t for t, p in d["tokens"].items() if p == "billing-airflow"))')
send_run() {
  curl -sS http://127.0.0.1:8000/api/v1/lineage \
    -H "Authorization: Bearer $AIRFLOW_TOKEN" -H "Content-Type: application/json" --data-binary @- <<EOF
{
  "eventType": "COMPLETE",
  "eventTime": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "producer": "https://example.com/billing-airflow",
  "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/\$defs/RunEvent",
  "run": {"runId": "$(python3 -c 'import uuid; print(uuid.uuid4())')"},
  "job": {"namespace": "billing-airflow", "name": "$1"},
  "inputs": [{"namespace": "postgresql://crm-db:5432", "name": "$2"}],
  "outputs": []
}
EOF
  echo
}
```

Each event gets the current time and a new run ID. Send one run of each of billing's two jobs. The first reads the customer table, and the second reads the orders table:

```sh
send_run load_customers crm.public.customers
send_run load_orders crm.public.orders
```

GLineage refuses both, because the source has no scopes yet. It keeps a record of each refusal:

```text
{"code":"job_out_of_scope","message":"The job is outside the producer's registered scope","receiptId":"ab95865a-…","checkpoint":2}
{"code":"job_out_of_scope","message":"The job is outside the producer's registered scope","receiptId":"d31a8cf0-…","checkpoint":3}
```

### 8 · Accept the jobs GLineage suggests

GLineage suggests scopes for a source from the runs it refused. `--min-checkpoint 3` makes the command wait until GLineage has processed the second refusal:

```sh
glineage_as admin discover scopes --source billing-airflow --min-checkpoint 3
```

```text
Scopes for source billing-airflow at checkpoint 3. Registered: none
6da1705a276f  billing-airflow / *
  load_customers  1 run refused, last at 2026-12-20T14:00:20.606257Z
  load_orders  1 run refused, last at 2026-12-20T14:00:20.659331Z
  Accept with: glineage discover accept 6da1705a276f --source billing-airflow
```

The suggestion covers every job in the `billing-airflow` namespace. Accept it with the command it prints, then send the runs again:

```sh
glineage_as admin discover accept 6da1705a276f --source billing-airflow
send_run load_customers crm.public.customers
send_run load_orders crm.public.orders
```

Accepting registers the source again, with the scope. This time each run prints a receipt, the second at checkpoint 6. Runs refused earlier stay refused. A refused pipeline's later runs arrive as normal, and [a backfill](#bring-in-history-from-marquez) can send the earlier ones.

### 9 · Register the systems GLineage found

Run events don't know about systems. They name datasets by a *namespace*, usually the database's address, and a *name*. They name jobs the same way. GLineage gives each name that belongs to no registered system an *unregistered endpoint* of its own, and discovery groups them by what they share:

```sh
glineage_as admin discover endpoints --min-checkpoint 6
```

```text
Endpoint groups at checkpoint 6
4b791897d326  suggested  dataset  postgresql://crm-db:5432 / crm.public.*  → store://crm-db/crm.public (data_store, production)
  crm.public.customers  production  1 edge, 1 observation, 2026-12-20T14:00:20Z to 2026-12-20T14:00:20Z
  crm.public.orders  production  1 edge, 1 observation, 2026-12-20T14:00:20Z to 2026-12-20T14:00:20Z
  Accept with: glineage discover accept 4b791897d326 --party PARTY
b49a372b2790  suggested  job  billing-airflow / *  → app://billing-airflow (application, production)
  load_customers  production  1 edge, 1 observation, 2026-12-20T14:00:20Z to 2026-12-20T14:00:20Z
  load_orders  production  1 edge, 1 observation, 2026-12-20T14:00:20Z to 2026-12-20T14:00:20Z
  Accept with: glineage discover accept b49a372b2790 --party PARTY
```

Each group suggests an **endpoint**, a system that holds or uses data, and a **mapping** that ties the group's names to it. A name ending in `*` covers every name that starts with what comes before it. Accept both groups, naming the team that owns each system. `--endpoint-id` replaces the suggested ID with one you choose. The prefix (`store://` or `app://`) is a convention that makes reports easier to read:

```sh
glineage_as admin discover accept 4b791897d326 --party crm-team --endpoint-id store://crm-warehouse
glineage_as admin discover accept b49a372b2790 --party billing-team --endpoint-id app://billing
```

Each prints what it registered:

```text
Registered store://crm-warehouse (data_store, production, party crm-team) · receipt 85df9dea-… at checkpoint 7
Mapped dataset names postgresql://crm-db:5432 / crm.public.* to store://crm-warehouse · receipt 907cd7d7-… at checkpoint 8
Linked crm.public.customers to store://crm-warehouse · receipt e57526ac-… at checkpoint 9
Linked crm.public.orders to store://crm-warehouse · receipt 26a7c59c-… at checkpoint 10
Registered app://billing (application, production, party billing-team) · receipt c3536fba-… at checkpoint 11
Mapped job names billing-airflow / * to app://billing · receipt bc57b966-… at checkpoint 12
Linked load_customers to app://billing · receipt c806bc18-… at checkpoint 13
Linked load_orders to app://billing · receipt 2a332b0c-… at checkpoint 14
```

Every table in `crm.public` now belongs to the CRM warehouse, and every job in the `billing-airflow` namespace belongs to the billing application. So when a billing job reads a CRM table, GLineage sees a flow from `store://crm-warehouse` to `app://billing`. The mapping covers later runs. The links, which GLineage calls *aliases*, move the runs it already received onto the new endpoints. `discover endpoints` now lists no groups.

### 10 · Issue the report and read it

`--min-checkpoint 14` makes the report wait until GLineage has processed the last link, so it includes both runs on the new endpoints. This puts the new report's ID in a variable, then shows the report:

```sh
REPORT_ID=$(glineage_as issuer --json report issue --min-checkpoint 14 | python3 -c 'import json, sys; print(json.load(sys.stdin)["reportId"])')
glineage_as reader report show "$REPORT_ID"
```

```text
Report through 2026-12-20T14:00:29.151963Z at checkpoint 14
Endpoints  0/2 instrumented · 0 silent · 2 unobserved
Edges  0/2 instrumented · 0 silent · 2 unobserved · low coverage
store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.customers  undeclared_flow · unclassified
  The observation has no covering agreement or applicable lapse
store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.orders  undeclared_flow · unclassified
  The observation has no covering agreement or applicable lapse
```

- **Both tables are undeclared flows.** Billing read them, and no agreement covers either. In practice, this is the finding to act on: either agree the flow, or stop it.
- **Coverage is low,** because nothing monitors these systems yet. Without monitoring, GLineage can report what it was told about, but it can't prove that nothing else moved. The guide `docs/m4-coverage.md` explains monitoring.

A report covers the 7 days before its end time, unless you set `--lookback-seconds`. Issued reports are stored and never change. To try a report without storing it, use `glineage_as reader report preview`.

### 11 · Look at it in the browser

Open `http://127.0.0.1:8000/ui/`, choose `reader` under **Development sign-in**, and open the report from **Reports**. Open a row to see its finding and the run behind it. **Show this report as a graph** draws the two systems and the flows between them.

The stewards can make the next two steps' changes in the browser instead. Sign in as `billing-steward` and open an undeclared row: **Draft an agreement** shows the same draft, and checks the proposal before sending it. `crm-steward` then finds it under **Awaiting**, and activates it from the agreement's page. Each write offers its command file, which the CLI can send again. The [M13 guide](m13-stewardship.md) describes every write the browser can make.

**Datasets** answers who reads a table, and on what terms. Open it for the namespace `postgresql://crm-db:5432` and the name `crm.public.customers`. Its page lists each reader with its agreement, movement and the attributes it reads, and **Check a change** says who a change to the table's attributes would affect. `glineage_as reader consumers --namespace postgresql://crm-db:5432 --name crm.public.customers` prints the same register. The [M14 guide](m14-registers-impact.md) describes the registers, impact analysis and the transfer register.

A policy turns a rule, such as "personal data leaves only under an active agreement", into a check that CI or a schedule can run. Each report's page shows the policies that apply to it, under **Policies**. The [M15 guide](m15-policy-checks.md) describes policies, schedules and the webhooks they send.

### 12 · Propose agreements from the evidence

An agreement names the provider, the consumer, the datasets it covers (its *selectors*), a purpose, and the date it's valid from. GLineage drafts one for each undeclared flow in a report, from the runs the report cites. The billing steward reads the drafts:

```sh
glineage_as billing-steward discover agreements --report "$REPORT_ID"
```

```text
Drafts for report ccb59430-… through 2026-12-20T14:00:29.151963Z, read at checkpoint 14
75bf0aea5ff7bb52  store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.customers  1 observation
  agreement-82d889013c775bc0 revision draft-0a5e101c444f1ad0, valid from 2026-12-20T14:00:20Z
  cadence left out: too few deliveries (1 of 5)
  volume left out: too few measurements (0 of 5)
  attributes left out: no column evidence
  contracts left out: no describing contract
  purpose left out: a person writes it
  Propose with: glineage agreement propose --report ccb59430-… --draft 75bf0aea5ff7bb52 --purpose TEXT
60cd86e63c3e301a  store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.orders  1 observation
  agreement-4bd66c737201e9d1 revision draft-011dd34547918686, valid from 2026-12-20T14:00:20Z
  …
```

Each draft takes its selectors from the dataset that was read, and its valid-from date from the first run. It leaves out what one run can't show. How often deliveries come, and how large they are, need five deliveries. Which columns billing reads needs column lineage, and the contract needs one the CRM team has registered. A draft never has a purpose, because GLineage can't observe why billing reads the data.

Propose both, with a purpose, and with agreement IDs that are easier to read than the drafted ones:

```sh
glineage_as billing-steward agreement propose --report "$REPORT_ID" --draft 75bf0aea5ff7bb52 --purpose Invoicing --agreement-id crm-billing-customers --revision-id v1
glineage_as billing-steward agreement propose --report "$REPORT_ID" --draft 60cd86e63c3e301a --purpose Invoicing --agreement-id crm-billing-orders --revision-id v1
```

```text
Proposed crm-billing-customers revision v1: store://crm-warehouse → app://billing. It awaits the provider's party · receipt 49c0ff48-… at checkpoint 15
Proposed crm-billing-orders revision v1: store://crm-warehouse → app://billing. It awaits the provider's party · receipt 52435783-… at checkpoint 16
```

Either team can propose. A proposal records the report and the draft it came from, and it changes no finding. Until the provider's team activates it, the flow stays undeclared.

### 13 · Activate one agreement

Only the provider's team, here through `crm-steward`, can activate an agreement. Suppose the CRM team confirms that billing may read the customer table, but wants to check the orders table first. The CRM steward lists the agreements, then activates the one for customers:

```sh
glineage_as crm-steward agreement list --min-checkpoint 16
glineage_as crm-steward agreement activate --agreement-id crm-billing-customers --revision-id v1 --effective-at 2026-01-01T00:00:00Z
```

```text
Agreements at 2026-12-20T14:00:41.11751Z (checkpoint 16)
crm-billing-customers  store://crm-warehouse → app://billing  proposed  revision v1 of 1
crm-billing-orders  store://crm-warehouse → app://billing  proposed  revision v1 of 1
Receipt facc1711-… revision v1 at checkpoint 17
```

`--effective-at` dates the activation. Without it, the agreement would take effect now, after the run it should cover. It may be in the past, so you can record an agreement that already existed on paper. The agreement still starts at its valid-from date, the time of the first run.

Issue a new report, and list both reports:

```sh
REPORT_ID=$(glineage_as issuer --json report issue --min-checkpoint 17 | python3 -c 'import json, sys; print(json.load(sys.stdin)["reportId"])')
glineage_as reader report show "$REPORT_ID"
glineage_as reader report list
```

```text
Report through 2026-12-20T14:00:40.871937Z at checkpoint 17
Endpoints  0/2 instrumented · 0 silent · 2 unobserved
Edges  0/2 instrumented · 0 silent · 2 unobserved · low coverage
store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.customers  governed_flow · unclassified
  Each observation has effective agreement authority
store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.orders  undeclared_flow · unclassified
  The observation has no covering agreement or applicable lapse
  Awaits its provider: crm-billing-orders revision v1, proposed by billing-team at 2026-12-20T14:00:39.623668Z, drafted from report ccb59430-…
Issued reports at checkpoint 17
3c63ad72-…  production through 2026-12-20T14:00:40.871937Z  phase2-draft-2  issued 2026-12-20T14:00:40.877553Z by issuer  1 undeclared_flow, 1 governed_flow
ccb59430-…  production through 2026-12-20T14:00:29.151963Z  phase2-draft-2  issued 2026-12-20T14:00:29.158373Z by issuer  2 undeclared_flow
```

- **The customer table is a governed flow.** Billing read it, and an active agreement covered the read.
- **The orders table is still undeclared,** and the report shows that its proposal awaits the CRM team.
- **The first report still says `2 undeclared_flow`,** exactly as it was issued. Reports are a record of what GLineage knew at the time, so a later change never rewrites them.

### Keep the registry in version control

Every command in steps 6 to 13 that changes the registry can also write what it sends to a folder: add `--save registry`, for example, and the folder fills with one command file for each change. The files sort in the order they were sent. Sending a file again, through the file form of its command, such as `glineage_as admin endpoint register FILE`, returns the original receipt. So a team can keep its registrations in version control and send them again from CI.

### Bring in history from Marquez

If your pipelines already send their runs to Marquez, `glineage backfill marquez` sends the runs Marquez holds for a period to GLineage. Discovery and the first report then have history from the start. It sends them to the ingest address under the source's token, so register the source and accept its scopes first. End the period where the pipeline started sending to GLineage, and give the namespace of the source's jobs. With Marquez at `http://localhost:5000`, for example:

```sh
glineage_as billing-airflow backfill marquez --url http://localhost:5000 --after 2026-11-01T00:00:00Z --before 2026-12-01T00:00:00Z --namespace billing-airflow
```

It prints how many events it read, and how many GLineage accepted or had already received. Backfilling a period twice, or one that overlaps what the pipeline sent GLineage directly, counts nothing twice. The guide `docs/m12-discovery-onboarding.md` explains the rest, including importing agreements that already exist as files.

### Connect a real pipeline

To have Airflow send its runs, install Airflow's OpenLineage provider and point its HTTP transport at GLineage, with the `billing-airflow` principal's token as the API key. Set these in the environment of Airflow's scheduler and workers:

```sh
AIRFLOW__OPENLINEAGE__NAMESPACE=billing-airflow
AIRFLOW__OPENLINEAGE__TRANSPORT='{"type": "http", "url": "http://127.0.0.1:8000", "endpoint": "api/v1/lineage", "auth": {"type": "api_key", "apiKey": "THE_BILLING_AIRFLOW_TOKEN"}}'
```

Use an address Airflow can reach. If Airflow runs in Docker Desktop on the same machine, that is `http://host.docker.internal:8000`. Any other OpenLineage producer works the same way: send its events to `/api/v1/lineage` with a source's token. The pilot runbook, `docs/m6-pilot-readiness.md`, covers this in detail. To send events from your own Python code, the `glineage` package includes a sender, which `docs/m5-release.md` and `examples/send_lineage.py` show.

You don't need to know your pipelines' namespaces and names in advance. Register the source with no scopes, let the pipeline run, and accept what `discover scopes` and `discover endpoints` suggest, as in steps 6 to 9.

Not every consumer sends events. A dashboard that queries a warehouse sends none, but the warehouse records the query. A harvester reads that record, such as Snowflake's access history, and sends GLineage what it shows. An application that reads a dataset thousands of times an hour can count its reads with the SDK's `ReadSummary` instead of sending each. `docs/m16-harvesters.md` covers both.

### Stop or remove your setup

| To | Run, from `my-glineage` |
| --- | --- |
| Stop it and keep its data | `docker compose down` |
| Start it again | `docker compose up -d --wait` |
| Remove it and its data | `docker compose down --volumes` |

## Troubleshooting

| What you see | What to do |
| --- | --- |
| `Cannot connect to the Docker daemon` | Start Docker Desktop, or the Docker service on Linux, and try again. |
| `port is already allocated` | Something else uses the port. For the sample, set other ports as part 1 shows. For your setup, change `127.0.0.1:8000:8000` in `compose.yaml` to, for example, `127.0.0.1:9000:8000`, and add `--url http://127.0.0.1:9000` to `glineage` commands. |
| `pip` says `Could not find a version that satisfies the requirement glineage`, after versions that `require a different python version` | The environment uses a Python older than 3.12. Run `deactivate` and `rm -r ~/glineage-cli`, then create it again with Python 3.12 or later, as part 2 shows. |
| `glineage: command not found` | Activate the environment: `source ~/glineage-cli/bin/activate`. |
| `{"code": "forbidden", "message": "The principal lacks …"}` | The principal doesn't have that grant. Check the table in step 3, and use the principal it names. |
| The service rejects a token you just added | GLineage reads the auth file at start. Run `docker compose restart glineage`. |
| A report doesn't include a run you just sent | Issue it again with `--min-checkpoint` set to the run's receipt checkpoint. |
| Sending a run fails with `403` and `job_out_of_scope` | The event's job isn't in the source's scopes. Run `glineage_as admin discover scopes --source billing-airflow` and accept what it suggests, as in step 8. |
| A report shows an endpoint called `urn:glineage:unregistered:…` | A run read or wrote a dataset that no mapping covers. GLineage still reports the flow, from an unregistered endpoint, rather than drop it. Run `glineage_as admin discover endpoints` and accept the dataset's group, as in step 9. |
| `discover accept` says `No endpoint group …` | The group was accepted already, or the ID is mistyped. List the groups again, and accept an ID the list shows. |
| `glineage discover --help` says `invalid choice: 'discover'` | The command-line tool is still 0.2.1. Run `pip install .` from the `glineage` folder, as in step 1. |
| You can't tell whether GLineage received your events | `glineage_as admin operator status` counts the events it accepted and rejected. |
| The browser shows no development sign-in | It only appears with `"mode": "development"`, `GLINEAGE_ENABLE_DEV_TOKENS=1`, and an address of `127.0.0.1` or `localhost`. |

## Before you use it for real

This guide's setup is a local trial. A deployment that other people or real pipelines use needs more:

- **Real sign-in.** Replace the development auth file with token issuers: an identity provider for people, and tokens for pipelines and monitors. Turn off `GLINEAGE_ENABLE_DEV_TOKENS`. The guide `docs/m10-browser-interface.md` explains signing people in.
- **TLS and a proper address.** Put GLineage behind your organisation's HTTPS endpoint.
- **A managed database and backups.** `docs/m5-release.md` shows how to check a backup and restore.
- **Monitoring,** so reports can prove inactivity: `docs/m4-coverage.md`.

The pilot runbook, `docs/m6-pilot-readiness.md`, walks through a full deployment, from agreeing targets to daily checks.

## Where to go next

These guides are in the `docs` folder of the repository:

| To learn about | Read |
| --- | --- |
| Monitoring, gaps and how GLineage proves inactivity | `docs/m4-coverage.md` |
| Data contracts, and checking schemas against them | `docs/m7-contracts.md`, then `docs/m8-contract-checks.md` |
| Discovery, agreement drafts and imports, and backfill from Marquez | `docs/m12-discovery-onboarding.md` |
| Classifying datasets and ranking flows by classification | `docs/m9-classification-adoption.md` |
| Everything the browser interface shows | `docs/m10-browser-interface.md` |
| Proposing, activating and registering in the browser | `docs/m13-stewardship.md` |
| Who reads a dataset, the impact of a change, and what crosses the boundary | `docs/m14-registers-impact.md` |
| Policies checked in CI and on a schedule, and the webhooks schedules send | `docs/m15-policy-checks.md` |
| Consumers found in a warehouse's access history, and application read summaries | `docs/m16-harvesters.md` |
| A guided demonstration for an audience | `docs/stakeholder-demo.md` |
| What's in this release, and its known limits | `docs/release-0.2.1.md` |
| The full design and rules | `GLineage Product Specification.md` |
