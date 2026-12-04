# Getting started with GLineage

This guide assumes you have never used GLineage. It explains what GLineage does, then takes you through three things in order:

1. **Try the sample.** One command starts GLineage on your computer with fictional data and shows you a finished report. It takes about five minutes.
2. **Install the command-line tool,** so you can work with GLineage from your own terminal.
3. **Set GLineage up for your own pipelines.** You register two systems and an agreement between them, send pipeline runs, and read the report GLineage gives back.

Every command in parts 1 to 3 was run as written on GLineage 0.2.1. The commands are for a macOS or Linux terminal. On Windows, run them in WSL, the Windows Subsystem for Linux.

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
| Part 3, your own setup | Docker with Compose, the command-line tool from part 2, and `curl` | `curl --version` |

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

You will:
1. Create the identities that may use GLineage.
2. Start GLineage and its database.
3. Register the two systems, the names that belong to them, and the Airflow deployment that reports runs.
4. Record an agreement for the customer table.
5. Send two runs: one reads the customer table, the other reads the orders table.
6. Issue a report, which should find one governed flow and one undeclared flow.
7. Record the missing agreement, and see the next report find two governed flows.

Each code block below either creates a file or runs a command. Paste it into your terminal as it is. Stop the sample from part 1 first if it's running, since both use Docker. Keep the `~/glineage-cli` environment from part 2 active.

### 1 · Make a folder

```sh
mkdir my-glineage
cd my-glineage
```

Run every later step from this folder.

### 2 · Create the identities

GLineage gives every person and program a **principal** with only the grants it needs. This setup has five:

| Principal | Grants | Used for |
| --- | --- | --- |
| `admin` | `registry:write`, `operator:read` | Registering systems, names and sources, and checking the service's health |
| `crm-steward` | `agreement:write`, for the party `crm-team` | Proposing and activating agreements for the CRM team's data |
| `billing-airflow` | `ingest:write`, for the source `billing-airflow` | The Airflow deployment, sending run events |
| `issuer` | `report:issue` | Issuing reports |
| `reader` | `graph:read` | Reading reports, agreements and the graph |

This command writes them to an **auth file**, with a new random token for each:

```sh
new_token() { python3 -c 'import secrets; print(secrets.token_urlsafe(32))'; }
cat > glineage-auth.json <<EOF
{
  "mode": "development",
  "principals": {
    "admin": {"permissions": ["registry:write", "operator:read"]},
    "crm-steward": {"permissions": ["agreement:write"], "partyIds": ["crm-team"]},
    "billing-airflow": {"permissions": ["ingest:write"], "sourceId": "billing-airflow"},
    "issuer": {"permissions": ["report:issue"]},
    "reader": {"permissions": ["graph:read"]}
  },
  "tokens": {
    "$(new_token)": "admin",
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

### 3 · Start GLineage and its database

This file tells Docker Compose to run PostgreSQL and the published GLineage image together:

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
    image: ghcr.io/arrufus/glineage:0.2.1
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

### 4 · Make a shortcut

Every command in this part names the auth file and a principal. This shortcut saves typing. It lasts until you close the terminal:

```sh
glineage_as() { principal="$1"; shift; glineage --auth-file glineage-auth.json --principal "$principal" "$@"; }
```

`glineage_as admin endpoint register FILE` now means `glineage --auth-file glineage-auth.json --principal admin endpoint register FILE`. A shorter name such as `gl` can clash with your shell: in zsh with Oh My Zsh, `gl` already means `git pull`.

### 5 · Register the two systems

An endpoint is a system that holds or uses data. Its `endpointId` is a name you choose. The prefix (`store://` or `app://`) is a convention that makes reports easier to read. `partyId` names the team that owns it.

```sh
cat > 01-crm-warehouse.json <<'EOF'
{
  "version": 1,
  "commandId": "register-crm-warehouse",
  "kind": "register_endpoint",
  "data": {
    "endpointId": "store://crm-warehouse",
    "endpointType": "data_store",
    "environment": "production",
    "partyId": "crm-team"
  }
}
EOF
cat > 02-billing-app.json <<'EOF'
{
  "version": 1,
  "commandId": "register-billing-app",
  "kind": "register_endpoint",
  "data": {
    "endpointId": "app://billing",
    "endpointType": "application",
    "environment": "production",
    "partyId": "billing-team"
  }
}
EOF
glineage_as admin endpoint register 01-crm-warehouse.json
glineage_as admin endpoint register 02-billing-app.json
```

Each command prints a receipt, such as `Receipt e745d904-… at checkpoint 1`. The `commandId` makes a command safe to repeat: sending the same file again returns the same receipt instead of registering twice.

### 6 · Tie names in run events to the systems

Run events don't know about endpoints. They name datasets by a *namespace*, usually the database's address, and a *name*. They name jobs the same way. Mappings tell GLineage which endpoint each name belongs to. A name ending in `*` covers every name that starts with what comes before it.

```sh
cat > 03-map-tables.json <<'EOF'
{
  "version": 1,
  "commandId": "map-crm-tables",
  "kind": "register_mapping",
  "data": {
    "entityKind": "dataset",
    "namespace": "postgresql://crm-db:5432",
    "name": "crm.public.*",
    "endpointId": "store://crm-warehouse"
  }
}
EOF
cat > 04-map-jobs.json <<'EOF'
{
  "version": 1,
  "commandId": "map-billing-jobs",
  "kind": "register_mapping",
  "data": {
    "entityKind": "job",
    "namespace": "billing-airflow",
    "name": "*",
    "endpointId": "app://billing"
  }
}
EOF
glineage_as admin endpoint map 03-map-tables.json
glineage_as admin endpoint map 04-map-jobs.json
```

Every table in `crm.public` now belongs to the CRM warehouse, and every job in the `billing-airflow` namespace belongs to the billing application. So when a billing job reads a CRM table, GLineage sees a flow from `store://crm-warehouse` to `app://billing`.

### 7 · Register the Airflow deployment as a source

A source may only report the jobs it's registered for. The `billing-airflow` principal from step 2 is tied to this source, so its token can't report runs for anyone else's jobs.

```sh
cat > 05-source.json <<'EOF'
{
  "version": 1,
  "commandId": "register-billing-airflow",
  "kind": "register_source",
  "data": {
    "sourceId": "billing-airflow",
    "environment": "production",
    "jobScopes": [{"namespace": "billing-airflow", "name": "*"}]
  }
}
EOF
glineage_as admin source register 05-source.json
```

### 8 · Record the agreement for the customer table

An agreement names the provider, the consumer, the datasets it covers (its *selectors*), a purpose, and the date it's valid from. Either team can propose it. Only the provider's team, here through `crm-steward`, can activate it. `effectiveAt` dates the activation. It may be in the past, so you can record an agreement that already existed on paper.

```sh
cat > 06-propose-customers.json <<'EOF'
{
  "version": 1,
  "commandId": "crm-billing-customers-propose-v1",
  "kind": "propose_agreement",
  "data": {
    "agreementId": "crm-billing-customers",
    "revisionId": "v1",
    "providerId": "store://crm-warehouse",
    "consumerId": "app://billing",
    "purpose": "Invoicing",
    "selectors": [{"namespace": "postgresql://crm-db:5432", "name": "crm.public.customers"}],
    "validFrom": "2026-01-01T00:00:00Z"
  }
}
EOF
cat > 07-activate-customers.json <<'EOF'
{
  "version": 1,
  "commandId": "crm-billing-customers-activate-v1",
  "kind": "activate_agreement",
  "data": {"agreementId": "crm-billing-customers", "revisionId": "v1", "effectiveAt": "2026-01-01T00:00:00Z"}
}
EOF
glineage_as crm-steward agreement propose 06-propose-customers.json
glineage_as crm-steward agreement activate 07-activate-customers.json
glineage_as reader agreement list --min-checkpoint 7
```

Each command that changes something prints a receipt with a checkpoint, and the activation's is 7. GLineage applies changes in the background, so `--min-checkpoint 7` makes the list wait until the activation is applied. The last command shows the agreement as `active`:

```text
crm-billing-customers  store://crm-warehouse → app://billing  active  revision v1 of 1
```

### 9 · Send two pipeline runs

A pipeline sends each run event to GLineage's ingest address, `/api/v1/lineage`, with its token. Here you send two by hand with `curl`, as Airflow would. The first reads the customer table, which the agreement covers. The second reads the orders table, which no agreement covers.

First, put the Airflow principal's token in a variable:

```sh
AIRFLOW_TOKEN=$(python3 -c 'import json; d = json.load(open("glineage-auth.json")); print(next(t for t, p in d["tokens"].items() if p == "billing-airflow"))')
```

Then send the runs. Each event gets the current time and a new run ID:

```sh
curl -sS --fail-with-body http://127.0.0.1:8000/api/v1/lineage \
  -H "Authorization: Bearer $AIRFLOW_TOKEN" -H "Content-Type: application/json" --data-binary @- <<EOF
{
  "eventType": "COMPLETE",
  "eventTime": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "producer": "https://example.com/billing-airflow",
  "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/\$defs/RunEvent",
  "run": {"runId": "$(python3 -c 'import uuid; print(uuid.uuid4())')"},
  "job": {"namespace": "billing-airflow", "name": "load_customers"},
  "inputs": [{"namespace": "postgresql://crm-db:5432", "name": "crm.public.customers"}],
  "outputs": []
}
EOF

curl -sS --fail-with-body http://127.0.0.1:8000/api/v1/lineage \
  -H "Authorization: Bearer $AIRFLOW_TOKEN" -H "Content-Type: application/json" --data-binary @- <<EOF
{
  "eventType": "COMPLETE",
  "eventTime": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "producer": "https://example.com/billing-airflow",
  "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/\$defs/RunEvent",
  "run": {"runId": "$(python3 -c 'import uuid; print(uuid.uuid4())')"},
  "job": {"namespace": "billing-airflow", "name": "load_orders"},
  "inputs": [{"namespace": "postgresql://crm-db:5432", "name": "crm.public.orders"}],
  "outputs": []
}
EOF
```

Each prints a receipt. Note the `checkpoint` of the second, here 9:

```text
{"receiptId":"ec150b1a-…","checkpoint":8,"receivedAt":"2026-12-03T12:19:49.350742Z"}
{"receiptId":"9d5bb495-…","checkpoint":9,"receivedAt":"2026-12-03T12:19:49.393675Z"}
```

### 10 · Issue the report and read it

`--min-checkpoint` makes the report wait until GLineage has processed everything up to that receipt, so it includes both runs. Use the checkpoint your second run printed.

```sh
glineage_as issuer report issue --min-checkpoint 9
glineage_as reader report list
```

`report issue` prints the new report's ID. Show it in full with that ID:

```sh
glineage_as reader report show REPORT_ID
```

```text
Report through 2026-12-03T12:19:49.44614Z at checkpoint 9
Endpoints  0/2 instrumented · 0 silent · 2 unobserved
Edges  0/2 instrumented · 0 silent · 2 unobserved · low coverage
store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.customers  governed_flow · unclassified
  Each observation has effective agreement authority
store://crm-warehouse → app://billing  postgresql://crm-db:5432 / crm.public.orders  undeclared_flow · unclassified
  The observation has no covering agreement or applicable lapse
```

- **The customer table is a governed flow.** Billing read it, and an active agreement covered the read.
- **The orders table is an undeclared flow.** Billing read it, and no agreement covers it. In practice, this is the finding to act on: either agree the flow, or stop it.
- **Coverage is low,** because nothing monitors these systems yet. Without monitoring, GLineage can report what it was told about, but it can't prove that nothing else moved. The guide `docs/m4-coverage.md` explains monitoring.

A report covers the 7 days before its end time, unless you set `--lookback-seconds`. Issued reports are stored and never change. To try a report without storing it, use `glineage_as reader report preview`.

### 11 · Look at it in the browser

Open `http://127.0.0.1:8000/ui/`, choose `reader` under **Development sign-in**, and open the report from **Reports**. Open a row to see its finding, the run behind it, and the agreement. **Show this report as a graph** draws the two systems and the flows between them.

### 12 · Record the missing agreement

Suppose the CRM team confirms that billing may read the orders table. Record that agreement, dated from the start of the year, and issue a new report:

```sh
cat > 08-propose-orders.json <<'EOF'
{
  "version": 1,
  "commandId": "crm-billing-orders-propose-v1",
  "kind": "propose_agreement",
  "data": {
    "agreementId": "crm-billing-orders",
    "revisionId": "v1",
    "providerId": "store://crm-warehouse",
    "consumerId": "app://billing",
    "purpose": "Invoicing",
    "selectors": [{"namespace": "postgresql://crm-db:5432", "name": "crm.public.orders"}],
    "validFrom": "2026-01-01T00:00:00Z"
  }
}
EOF
cat > 09-activate-orders.json <<'EOF'
{
  "version": 1,
  "commandId": "crm-billing-orders-activate-v1",
  "kind": "activate_agreement",
  "data": {"agreementId": "crm-billing-orders", "revisionId": "v1", "effectiveAt": "2026-01-01T00:00:00Z"}
}
EOF
glineage_as crm-steward agreement propose 08-propose-orders.json
glineage_as crm-steward agreement activate 09-activate-orders.json
glineage_as issuer report issue --min-checkpoint 11
glineage_as reader report list
```

Use the checkpoint the activation printed. The list now holds two reports. The new one finds `2 governed_flow`, and the first still says `1 undeclared_flow, 1 governed_flow`, exactly as it was issued. Reports are a record of what GLineage knew at the time, so a later change never rewrites them.

### Connect a real pipeline

To have Airflow send its runs, install Airflow's OpenLineage provider and point its HTTP transport at GLineage, with the `billing-airflow` principal's token as the API key. Set these in the environment of Airflow's scheduler and workers:

```sh
AIRFLOW__OPENLINEAGE__NAMESPACE=billing-airflow
AIRFLOW__OPENLINEAGE__TRANSPORT='{"type": "http", "url": "http://127.0.0.1:8000", "endpoint": "api/v1/lineage", "auth": {"type": "api_key", "apiKey": "THE_BILLING_AIRFLOW_TOKEN"}}'
```

Use an address Airflow can reach. If Airflow runs in Docker Desktop on the same machine, that is `http://host.docker.internal:8000`. Any other OpenLineage producer works the same way: send its events to `/api/v1/lineage` with a source's token. The pilot runbook, `docs/m6-pilot-readiness.md`, covers this in detail. To send events from your own Python code, the `glineage` package includes a sender, which `docs/m5-release.md` and `examples/send_lineage.py` show.

The namespace and names your pipelines use must match your mappings. Look at one of your pipeline's events first, then write the mappings to fit.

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
| `{"code": "forbidden", "message": "The principal lacks …"}` | The principal doesn't have that grant. Check the table in step 2, and use the principal it names. |
| The service rejects a token you just added | GLineage reads the auth file at start. Run `docker compose restart glineage`. |
| A report doesn't include a run you just sent | Issue it again with `--min-checkpoint` set to the run's receipt checkpoint. |
| Sending a run fails with `403` and `job_out_of_scope` | The event's job isn't in the source's `jobScopes`. Check the job's namespace and name against `05-source.json`. |
| A report shows an endpoint called `urn:glineage:unregistered:…` | A run read or wrote a dataset that no mapping covers. GLineage still reports the flow, from an unregistered endpoint, rather than drop it. Add a mapping for the dataset's namespace and name, as in step 6. |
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
| Classifying datasets and ranking flows by classification | `docs/m9-classification-adoption.md` |
| Everything the browser interface shows | `docs/m10-browser-interface.md` |
| A guided demonstration for an audience | `docs/stakeholder-demo.md` |
| What's in this release, and its known limits | `docs/release-0.2.1.md` |
| The full design and rules | `GLineage Product Specification.md` |
