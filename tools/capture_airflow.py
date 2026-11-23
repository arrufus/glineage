"""Capture actual provider emissions over its configurable HTTP transport."""

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse


LINEAGE_PATH = "/api/v1/lineage"
TRANSPORT_TOKEN = "glineage-m0-local-fixture"
REQUIREMENTS = Path(__file__).with_name("airflow-requirements.txt")


def emit(base_url: str, token: str) -> None:
    target = urlparse(base_url)
    if target.scheme != "http" or target.hostname != "127.0.0.1" or target.path not in ("", "/"):
        raise ValueError("Airflow fixtures must use a local HTTP receiver")
    for requirement in REQUIREMENTS.read_text().splitlines():
        package, expected = requirement.split("==", 1)
        installed = importlib.metadata.version(package)
        if installed != expected:
            raise ValueError(f"{package} is {installed}, expected {expected}")

    with TemporaryDirectory(prefix="glineage-airflow-", dir="/tmp") as directory:
        dags = Path(directory) / "dags"
        shutil.copytree(Path(__file__).resolve().with_name("airflow_dags"), dags)
        transport = {
            "type": "http",
            "url": base_url.rstrip("/"),
            "endpoint": LINEAGE_PATH.lstrip("/"),
            "auth": {"type": "api_key", "apiKey": token},
        }
        env = {
            **{
                key: value
                for key, value in os.environ.items()
                if not key.startswith(("AIRFLOW", "OPENLINEAGE", "GLINEAGE"))
            },
            "NO_PROXY": "127.0.0.1,localhost",
            "AIRFLOW_HOME": directory,
            "AIRFLOW_CONFIG": str(Path(directory) / "airflow.cfg"),
            "AIRFLOW__DATABASE__SQL_ALCHEMY_CONN": f"sqlite:///{directory}/airflow.db",
            "AIRFLOW__CORE__DAGS_FOLDER": str(dags),
            "AIRFLOW__CORE__LOAD_EXAMPLES": "False",
            "AIRFLOW__OPENLINEAGE__DISABLED": "False",
            "AIRFLOW__OPENLINEAGE__NAMESPACE": "glineage-m0-airflow",
            "AIRFLOW__OPENLINEAGE__TRANSPORT": json.dumps(transport),
            "AIRFLOW__OPENLINEAGE__EXECUTION_TIMEOUT": "30",
            "AIRFLOW__OPENLINEAGE__EXECUTE_IN_THREAD": "True",
            "AIRFLOW__OPENLINEAGE__DISABLE_SOURCE_CODE": "True",
        }
        airflow = [sys.executable, "-m", "airflow"]
        subprocess.run(airflow + ["db", "migrate"], env=env, check=True, timeout=120)
        subprocess.run(
            airflow + ["dags", "test", "glineage_m0", "2026-11-23"],
            env=env, check=True, timeout=120,
        )


def capture() -> list[dict]:
    events = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != LINEAGE_PATH:
                self.send_error(404)
                return
            if self.headers.get("Authorization") != f"Bearer {TRANSPORT_TOKEN}":
                self.send_error(401)
                return
            events.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(201)
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), Receiver) as server:
        receiver = Thread(target=server.serve_forever, daemon=True)
        receiver.start()
        try:
            emit(f"http://127.0.0.1:{server.server_port}", TRANSPORT_TOKEN)
        finally:
            server.shutdown()
            receiver.join()

    task_events = [event for event in events if event["job"]["name"].endswith(".read_customers")]
    if [event["eventType"] for event in task_events] != ["START", "COMPLETE"]:
        received = [(event["job"]["name"], event["eventType"]) for event in events]
        raise ValueError(f"Expected a task START and COMPLETE, received {received!r}")
    if task_events[0]["run"]["runId"] != task_events[1]["run"]["runId"]:
        raise ValueError("Task updates must refer to the same logical run")
    inputs = task_events[0].get("inputs", [])
    if [(item["namespace"], item["name"]) for item in inputs] != [
        ("postgresql://warehouse", "crm.public.customer")
    ] or task_events[1].get("inputs"):
        raise ValueError("Expected customer dataset metadata on START only")
    return task_events


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("output", nargs="?", type=Path)
    destination.add_argument("--emit-to")
    args = parser.parse_args()
    if args.emit_to:
        emit(args.emit_to, os.environ["GLINEAGE_LIVE_PRODUCER_TOKEN"])
    else:
        args.output.write_text(json.dumps(capture(), indent=2) + "\n", encoding="utf-8")
