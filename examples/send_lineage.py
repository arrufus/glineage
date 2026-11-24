"""Send a sample OpenLineage event with the installed GLineage SDK."""

import argparse
from datetime import datetime, timezone
from os import environ
from pathlib import Path
import subprocess
from uuid import uuid4

from glineage.sdk import AsyncSender, run_event, share_facet


def quickstart_connection():
    root = Path(__file__).resolve().parents[1]
    project = environ.get("GLINEAGE_QUICKSTART_PROJECT", "glineage-quickstart")
    compose = ["docker", "compose", "-f", str(root / "compose.quickstart.yaml"), "-p", project]
    read_token = """
import json
from os import environ
from pathlib import Path

config = json.loads(Path(environ["GLINEAGE_AUTH_FILE"]).read_text())
if config["mode"] != "development":
    raise SystemExit(1)
token, = [value for value, principal in config["tokens"].items() if principal == "producer"]
print(token)
"""
    try:
        binding = subprocess.check_output([*compose, "port", "glineage", "8000"], text=True, timeout=10).strip()
        host, _, port = binding.rpartition(":")
        if host != "127.0.0.1" or not port.isdecimal() or not 0 < int(port) <= 65535:
            raise ValueError("Expected a loopback port for the sample service")
        token = subprocess.check_output(
            [*compose, "exec", "-T", "glineage", "python", "-c", read_token], text=True, timeout=10,
        ).strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        raise SystemExit("Start the local service with ./quickstart and use the same Compose project.") from None
    return f"http://{binding}", token


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quickstart", action="store_true", help="Use the local Compose service and its producer credential")
    args = parser.parse_args()
    if args.quickstart:
        url, token = quickstart_connection()
    else:
        url, token = environ.get("GLINEAGE_URL"), environ.get("GLINEAGE_TOKEN")
        if not url or not token:
            parser.error("Set GLINEAGE_URL and GLINEAGE_TOKEN, or use --quickstart for the local sample service.")

    producer = "https://example.org/customer-export"
    run_id = uuid4()
    event = run_event(
        producer,
        event_type="COMPLETE",
        event_time=datetime.now(timezone.utc).isoformat(),
        run_id=run_id,
        job={"namespace": "glineage-quickstart", "name": "billing"},
        inputs=[{
            "namespace": "warehouse://quickstart",
            "name": "crm.customers",
            "inputFacets": {"glineage_share": share_facet(producer, "input", purpose="billing", delivery_id=str(run_id))},
        }],
    )
    try:
        with AsyncSender(url, token, capacity=128) as sender:
            ticket = sender.submit(event)
            # A job can continue after submission. The example waits to display the receipt.
            result = ticket.result(timeout=10)
    except (ValueError, TimeoutError) as error:
        raise SystemExit(f"Could not send the sample event ({error}).") from None
    if not result.delivered:
        diagnostic = f", diagnostic receipt {result.diagnostic_receipt_id}" if result.diagnostic_receipt_id else ""
        raise SystemExit(f"Delivery failed ({result.failure_code}{diagnostic}).")
    print(f"Receipt {result.receipt.receipt_id} at checkpoint {result.receipt.checkpoint}")


if __name__ == "__main__":
    main()
