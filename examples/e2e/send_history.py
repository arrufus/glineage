"""Send a week of the billing team's Airflow runs to GLineage, as the end-to-end walkthrough's pipeline.

Each day at 02:00 UTC, up to today's if it has happened, three jobs ran. Each input's schema facet lists the columns
the job read:
- load_customers read id, segment and email of crm.public.customers
- load_orders read order_id and total of crm.public.orders
- export_customers_to_vendor read id and email of crm.public.customers, and wrote a file to the Insight Analytics
  vendor's SFTP server

Run IDs derive from the job and the day, so sending the same days again returns the original receipts. --rows changes
the row counts, so sending a day again with it is a conflicting event, which GLineage refuses.
"""

import argparse
from datetime import datetime, time, timedelta, timezone
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import NAMESPACE_URL, uuid5

PRODUCER = "https://example.com/billing-airflow"
RUN_SCHEMA = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
SCHEMA_FACET = "https://openlineage.io/spec/facets/1-1-1/SchemaDatasetFacet.json#/$defs/SchemaDatasetFacet"
INPUT_STATISTICS = "https://openlineage.io/spec/facets/1-0-0/InputStatisticsInputDatasetFacet.json"
OUTPUT_STATISTICS = "https://openlineage.io/spec/facets/1-0-2/OutputStatisticsOutputDatasetFacet.json"
CRM = "postgresql://crm-db:5432"
VENDOR = "sftp://files.insight-vendor.example:22"


def token_for(auth_file, principal):
    tokens = json.loads(Path(auth_file).read_text())["tokens"]
    return next(token for token, name in tokens.items() if name == principal)


def read(name, columns=(), rows=None):
    item = {"namespace": CRM, "name": name}
    if columns:
        item["facets"] = {"schema": {"_producer": PRODUCER, "_schemaURL": SCHEMA_FACET,
                                     "fields": [{"name": column} for column in columns]}}
    if rows is not None:
        item["inputFacets"] = {"inputStatistics": {"_producer": PRODUCER, "_schemaURL": INPUT_STATISTICS,
                                                   "rowCount": rows}}
    return item


def event(job, at, inputs, outputs=()):
    return {
        "eventType": "COMPLETE",
        "eventTime": at.isoformat().replace("+00:00", "Z"),
        "producer": PRODUCER,
        "schemaURL": RUN_SCHEMA,
        "run": {"runId": str(uuid5(NAMESPACE_URL, f"{PRODUCER}/{job}/{at.date()}"))},
        "job": {"namespace": "billing-airflow", "name": job},
        "inputs": list(inputs),
        "outputs": list(outputs),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--auth-file", default="glineage-auth.json")
    parser.add_argument("--days", type=int, default=7, help="How many days to send, ending with the latest")
    parser.add_argument("--rows", type=int, default=0, help="Add this to every row count")
    args = parser.parse_args()
    token = token_for(args.auth_file, "billing-airflow")
    now = datetime.now(timezone.utc)
    latest = datetime.combine(now.date(), time(2), timezone.utc)
    if latest + timedelta(minutes=30) > now:
        latest -= timedelta(days=1)
    last = None
    for back in range(args.days - 1, -1, -1):
        at = latest - timedelta(days=back)
        exported = {"namespace": VENDOR, "name": "exports/customers.csv", "outputFacets": {"outputStatistics": {
            "_producer": PRODUCER, "_schemaURL": OUTPUT_STATISTICS, "rowCount": 1200 + args.rows}}}
        for body in (
            event("load_customers", at, [read("crm.public.customers", ("id", "segment", "email"), 1200 + args.rows)]),
            event("load_orders", at, [read("crm.public.orders", ("order_id", "total"), 5000 + 10 * back + args.rows)]),
            event("export_customers_to_vendor", at + timedelta(minutes=30), [read("crm.public.customers", ("id", "email"))],
                  [exported]),
        ):
            request = Request(f"{args.url}/api/v1/lineage", data=json.dumps(body).encode(), method="POST",
                              headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
            try:
                with urlopen(request, timeout=30) as response:
                    receipt = json.load(response)
            except HTTPError as error:
                problem = json.load(error)
                raise SystemExit(f"{body['job']['name']} at {body['eventTime']}: {error.code} {problem.get('code')}: "
                                 f"{problem.get('message')}") from None
            last = receipt["checkpoint"]
            print(f"{body['job']['name']} at {body['eventTime']}: receipt {receipt['receiptId']} "
                  f"at checkpoint {receipt['checkpoint']}")
    print(f"Sent {3 * args.days} events. The last is at checkpoint {last}.")


if __name__ == "__main__":
    main()
