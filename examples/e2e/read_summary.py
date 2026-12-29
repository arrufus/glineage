"""Count the pricing API's reads of crm.public.customers with the SDK's ReadSummary, and send the summary to GLineage.

The API looks customers up 1,000 times, and doesn't say which columns it reads. ReadSummary sends one event for the
period, with the read count, rather than one for each read. close() sends the open period at once.
"""

import argparse
import json
from pathlib import Path

from glineage.sdk import AsyncSender, ReadSummary


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--auth-file", default="glineage-auth.json")
    parser.add_argument("--reads", type=int, default=1000)
    args = parser.parse_args()
    tokens = json.loads(Path(args.auth_file).read_text())["tokens"]
    token = next(token for token, name in tokens.items() if name == "pricing-api")
    sender = AsyncSender(args.url, token)
    reads = ReadSummary(sender, producer="https://example.com/pricing-api",
                        job={"namespace": "pricing", "name": "pricing-api"}, period_seconds=3600)
    for _ in range(args.reads):
        reads.read("postgresql://crm-db:5432", "crm.public.customers")
    reads.close()
    sender.close()
    if reads.dropped:
        raise SystemExit(f"Dropped {reads.dropped} summaries: {reads.failures}")
    print(f"Sent one summary of {args.reads} reads of crm.public.customers")


if __name__ == "__main__":
    main()
